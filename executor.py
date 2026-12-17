"""Bounded repository and public-source operations for TaskFlore workers.

Approved project commands run only in a Linux user/mount/PID/network namespace, chroot,
read-only source mount, and disposable overlay. Setup is probed and fails closed; this is
defense-in-depth, not a formally audited container boundary. Other platforms only run
non-executing checks and do not execute project code.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from functools import lru_cache
import re
import tempfile
import time
try:
    import resource
except ImportError:  # Windows has no resource module; process timeout still applies.
    resource = None
import shutil
import signal
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

MAX_FILES = 20
MAX_FILE_BYTES = 24_000
MAX_CONTEXT_BYTES = 90_000
MAX_PATCH_FILES = 10
MAX_PATCH_BYTES = 240_000
MAX_OUTPUT = 160_000
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "vendor", "dist", "build", "coverage", "__pycache__", ".next"}
SENSITIVE_NAME = re.compile(r"(^|/)(\.env(?:\..*)?|.*\.(?:pem|key|p12|pfx)|id_rsa|credentials(?:\.json)?|secrets?\.ya?ml)$", re.I)


def validate_github_url(value: str) -> str:
    value = (value or "").strip()
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})(?:\.git)?/?", value, re.I)
    if not match or match.group(1) in {".", ".."} or match.group(2) in {".", ".."}:
        raise ValueError("Use a public HTTPS GitHub repository URL (https://github.com/owner/repo). Credentials and other hosts are not accepted.")
    repository = match.group(2)
    if repository.lower().endswith(".git"):
        repository = repository[:-4]
    return f"https://github.com/{match.group(1)}/{repository}.git"


def controlled_env(home: Path) -> dict[str, str]:
    """Drop inherited secrets and user Git configuration from child processes."""
    home.mkdir(parents=True, exist_ok=True)
    return {
        "PATH": os.defpath,
        "HOME": str(home),
        "TMPDIR": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "Never",
        "PYTHONNOUSERSITE": "1",
    }


class ProcessCancelled(RuntimeError):
    """Raised when a worker cancellation stops an owned child process."""


def run_process(argv: list[str], cwd: Path, home: Path, timeout: int = 90, output_limit: int = MAX_OUTPUT, cancel_event=None) -> subprocess.CompletedProcess:
    if cancel_event is not None and cancel_event.is_set():
        raise ProcessCancelled("Child process was not started because its task was cancelled.")
    if not argv or not all(isinstance(arg, str) and "\x00" not in arg for arg in argv):
        raise ValueError("Invalid process arguments")

    def limits():
        if resource is None:
            return
        resource.setrlimit(resource.RLIMIT_CPU, (max(10, timeout), max(10, timeout + 5)))
        resource.setrlimit(resource.RLIMIT_FSIZE, (20 * 1024 * 1024, 20 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
        try:
            resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
        except (AttributeError, OSError, ValueError):
            pass
        try:
            soft, hard = resource.getrlimit(resource.RLIMIT_AS)
            memory_cap = 2 * 1024 * 1024 * 1024
            hard = min(hard, memory_cap)
            soft = min(soft, hard)
            resource.setrlimit(resource.RLIMIT_AS, (soft, hard))
        except (AttributeError, OSError, ValueError):
            pass

    # Capture to a temporary file so noisy project output cannot exhaust service memory.
    with tempfile.TemporaryFile(mode="w+b") as capture:
        started = time.monotonic()
        process = subprocess.Popen(
            argv, cwd=cwd, env=controlled_env(home), stdin=subprocess.DEVNULL,
            stdout=capture, stderr=subprocess.STDOUT, shell=False,
            preexec_fn=limits if os.name == "posix" else None,
            start_new_session=(os.name == "posix"),
        )
        while process.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                if os.name == "posix":
                    try: os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError: pass
                    try: process.wait(timeout=0.25)
                    except subprocess.TimeoutExpired: pass
                    # Also stop descendants that ignore TERM or outlive their parent.
                    try: os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                    process.wait()
                else:
                    process.terminate()
                    try: process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                raise ProcessCancelled("Child process stopped because its task was cancelled.")
            if time.monotonic() - started >= timeout:
                if os.name == "posix":
                    try: os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                else:
                    process.kill()
                process.wait()
                raise subprocess.TimeoutExpired(argv, timeout)
            time.sleep(0.05)
        capture.seek(0)
        raw = capture.read(output_limit + 1)
        result = subprocess.CompletedProcess(argv, process.returncode, None)
    truncated = len(raw) > output_limit
    output = raw[:output_limit].decode("utf-8", "replace")
    if truncated:
        output += "\n[output truncated]"
    return subprocess.CompletedProcess(argv, result.returncode, output)


def clone_public_repo(url: str, workspace: Path, cancel_event=None) -> str:
    normalized = validate_github_url(url)
    workspace.parent.mkdir(parents=True, exist_ok=True)
    if workspace.exists():
        if (workspace / ".git").is_dir():
            return "Reusing the existing TaskFlore clone."
        raise ValueError("The task workspace already exists and is not a Git clone; refusing to overwrite it.")
    home = workspace.parent / (workspace.name + ".home")
    home.mkdir(parents=True, exist_ok=True)
    try:
        proc = run_process(["git", "clone", "--depth=1", "--no-recurse-submodules", normalized, str(workspace)], workspace.parent, home, timeout=120, cancel_event=cancel_event)
    except ProcessCancelled:
        shutil.rmtree(workspace, ignore_errors=True)
        raise
    except subprocess.TimeoutExpired as exc:
        shutil.rmtree(workspace, ignore_errors=True)
        raise RuntimeError("Public GitHub clone timed out.") from exc
    if proc.returncode:
        shutil.rmtree(workspace, ignore_errors=True)
        raise RuntimeError("Git clone failed: " + proc.stdout[-3000:])
    return "Cloned public GitHub repository (depth 1; no submodules)."


def safe_relative_path(root: Path, relative: str, allow_hidden: bool = False) -> Path:
    if not isinstance(relative, str) or not relative or "\x00" in relative or "\\" in relative:
        raise ValueError("File paths must be non-empty relative POSIX paths.")
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts) or path.parts[0] == ".git":
        raise ValueError("Path escapes the repository or targets Git metadata.")
    if not allow_hidden and any(part.startswith(".") for part in path.parts):
        raise ValueError("Hidden files are not included in model context.")
    if SENSITIVE_NAME.search(relative):
        raise ValueError("Secret/configuration files are not accessible to the worker.")
    target = root.joinpath(*path.parts)
    resolved_root = root.resolve()
    if not target.resolve(strict=False).is_relative_to(resolved_root):
        raise ValueError("Path escapes the task workspace.")
    # Do not follow symlinks, including a symlinked parent directory.
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlink paths are not accessible to the worker.")
    return target


def repository_context(root: Path) -> list[dict[str, str]]:
    candidates: list[Path] = []
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
        for name in files:
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            if SENSITIVE_NAME.search(rel) or path.is_symlink() or path.stat().st_size > MAX_FILE_BYTES:
                continue
            if path.suffix.lower() in {".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".css", ".json", ".toml", ".md", ".yml", ".yaml", ".sh", ".sql", ".go", ".rs", ".java", ".kt", ".swift", ".c", ".h", ".cpp", ".hpp", ".cs", ".php", ".rb", ".vue", ".svelte", ".graphql", ".proto"} or name in {"Makefile", "Dockerfile"} or name.lower().startswith("readme"):
                candidates.append(path)
    preferred = {"README.md": 0, "pyproject.toml": 1, "package.json": 1, "requirements.txt": 2, "index.html": 3}
    candidates.sort(key=lambda p: (preferred.get(p.name, 10), len(p.parts), p.as_posix()))
    result, total = [], 0
    for path in candidates:
        if len(result) >= MAX_FILES or total >= MAX_CONTEXT_BYTES:
            break
        rel = path.relative_to(root).as_posix()
        try:
            safe = safe_relative_path(root, rel, allow_hidden=True)
            data = safe.read_bytes()
            if b"\x00" in data:
                continue
            text = data.decode("utf-8", "replace")
        except (OSError, ValueError):
            continue
        room = MAX_CONTEXT_BYTES - total
        if len(text.encode("utf-8")) > room:
            text = text[:room]
        total += len(text.encode("utf-8"))
        result.append({"path": rel, "content": text})
    return result


def validate_proposal(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Permit common model wrappers but never infer or auto-repair malformed changes.
        fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S | re.I)
        if not fenced:
            raise ValueError("The model did not return valid JSON file changes. No files were modified.")
        data = json.loads(fenced.group(1))
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        raise ValueError("The proposed change must contain a files array.")
    if len(data["files"]) > MAX_PATCH_FILES:
        raise ValueError(f"A single proposal may change at most {MAX_PATCH_FILES} files.")
    seen, total, clean = set(), 0, []
    for item in data["files"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("content"), str):
            raise ValueError("Each proposed file requires a path and full text content.")
        name, content = item["path"], item["content"]
        path = PurePosixPath(name)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts) or path.parts[0] == ".git":
            raise ValueError("Proposed file path is outside the repository.")
        if any(part.startswith(".") for part in path.parts) or SENSITIVE_NAME.search(name):
            raise ValueError("Hidden or sensitive files cannot be changed by the worker.")
        if name in seen:
            raise ValueError("The proposal lists the same path more than once.")
        if "\x00" in content:
            raise ValueError("Binary file changes are not supported.")
        seen.add(name)
        total += len(content.encode("utf-8"))
        clean_entry = {"path": name, "content": content}
        base_hash = item.get("base_sha256")
        if base_hash is not None:
            if not isinstance(base_hash, str) or (base_hash and not re.fullmatch(r"[a-f0-9]{64}", base_hash)):
                raise ValueError("Invalid base file fingerprint.")
            clean_entry["base_sha256"] = base_hash
        clean.append(clean_entry)
    if total > MAX_PATCH_BYTES:
        raise ValueError("Proposed changes exceed the 240 KB patch limit.")
    if not clean:
        raise ValueError("The model proposed no file changes.")
    summary = str(data.get("summary", "Implementation proposal"))[:1500]
    return {"summary": summary, "files": clean}


def fingerprint_proposal(root: Path, proposal: dict) -> dict:
    """Record the version reviewed so application cannot clobber later workspace edits."""
    updated = {"summary": proposal["summary"], "files": []}
    for entry in proposal["files"]:
        target = safe_relative_path(root, entry["path"])
        if target.exists():
            if not target.is_file():
                raise ValueError("Refusing to edit a non-regular file: " + entry["path"])
            with target.open("rb") as source:
                fingerprint = hashlib.file_digest(source, "sha256").hexdigest()
        else:
            fingerprint = ""
        updated["files"].append({**entry, "base_sha256": fingerprint})
    return updated


def apply_proposal(root: Path, proposal: dict, cancel_event=None) -> list[str]:
    written = []
    for entry in proposal["files"]:
        if cancel_event is not None and cancel_event.is_set():
            raise ProcessCancelled("Patch application stopped because its task was cancelled.")
        target = safe_relative_path(root, entry["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check after creating parent directories to reject pre-existing symlink paths.
        target = safe_relative_path(root, entry["path"])
        if target.exists() and not target.is_file():
            raise ValueError("Refusing to replace a non-regular file: " + entry["path"])
        expected = entry.get("base_sha256")
        desired = hashlib.sha256(entry["content"].encode("utf-8")).hexdigest()
        if target.exists():
            with target.open("rb") as source:
                current = hashlib.file_digest(source, "sha256").hexdigest()
        else:
            current = ""
        # A retry after a crash can safely recognize an already-applied file.
        if expected is not None and current == desired:
            written.append(entry["path"])
            continue
        if expected is not None and current != expected:
            raise ValueError("File changed since proposal review; refusing to overwrite: " + entry["path"])
        temp = target.with_name(target.name + ".taskflore.tmp")
        if temp.exists() or temp.is_symlink():
            if temp.is_symlink() or not temp.is_file() or hashlib.sha256(temp.read_bytes()).hexdigest() != desired:
                raise ValueError("Unexpected temporary patch file; refusing to replace it: " + entry["path"])
            os.replace(temp, target)
            written.append(entry["path"])
            continue
        temp.write_text(entry["content"], encoding="utf-8")
        os.replace(temp, target)
        written.append(entry["path"])
    return written


@lru_cache(maxsize=1)
def isolation_available() -> bool:
    """Probe the actual namespace, mount, chroot, and overlay setup; fail closed otherwise."""
    unshare = shutil.which("unshare")
    if not sys.platform.startswith("linux") or not unshare:
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="taskflore-probe-") as temp:
            base = Path(temp)
            source = base / "source"
            source.mkdir()
            (source / "probe.txt").write_text("probe")
            root = base / "rootfs"
            command = sandbox_command([sys.executable, "-I", "-S", "-c", "import pathlib; assert pathlib.Path('/workspace/probe.txt').read_text() == 'probe'; pathlib.Path('/workspace/disposable.txt').write_text('ok')"], source, root)
            result = run_process(command, base, base, timeout=8, output_limit=1000)
            return result.returncode == 0 and not (source / "disposable.txt").exists()
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError):
        return False


_SANDBOX_BOOTSTRAP = r'''import ctypes, json, os, pathlib, sys
libc = ctypes.CDLL(None, use_errno=True)
MS_RDONLY, MS_NOSUID, MS_NODEV, MS_NOEXEC = 1, 2, 4, 8
MS_REMOUNT, MS_BIND, MS_REC, MS_PRIVATE = 32, 4096, 16384, 1 << 18
root = pathlib.Path(sys.argv[1]).resolve()
source = pathlib.Path(sys.argv[2]).resolve()
command = json.loads(sys.argv[3])
def mount(src, dst, fstype=None, flags=0, data=None):
    s = os.fsencode(str(src)) if src is not None else None
    d = os.fsencode(str(dst))
    t = os.fsencode(fstype) if fstype else None
    v = os.fsencode(data) if data else None
    if libc.mount(s, d, t, flags, v) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), str(dst))
def bind_ro(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
        dst.unlink()
    if pathlib.Path(src).is_dir(): dst.mkdir(exist_ok=True)
    elif not dst.exists(): dst.touch()
    mount(src, dst, flags=MS_BIND)
    mount(None, dst, flags=MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)
mount(None, '/', flags=MS_REC | MS_PRIVATE)
os.makedirs(root, mode=0o755, exist_ok=True)
mount('tmpfs', root, 'tmpfs', MS_NOSUID | MS_NODEV, 'size=512m,mode=755')
for name in ('usr', 'etc', 'proc', 'dev', 'tmp', 'src', 'workspace'):
    (root / name).mkdir(parents=True, exist_ok=True)
mount('/usr', root / 'usr', flags=MS_BIND)
mount(None, root / 'usr', flags=MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)
for name in ('bin', 'sbin', 'lib', 'lib64'):
    host = pathlib.Path('/') / name
    if not host.exists() and not host.is_symlink(): continue
    dest = root / name
    if host.is_symlink():
        target = host.resolve()
        if not target.is_relative_to(pathlib.Path('/usr')):
            raise RuntimeError('refusing an unexpected system symlink: /' + name)
        dest.symlink_to('/' + target.relative_to('/').as_posix())
    elif host.is_dir():
        bind_ro(host, dest)
if pathlib.Path('/etc/ld.so.cache').is_file():
    bind_ro('/etc/ld.so.cache', root / 'etc/ld.so.cache')
mount('/proc', root / 'proc', 'proc', MS_NOSUID | MS_NODEV | MS_NOEXEC)
for name in ('null', 'zero', 'random', 'urandom'):
    target = root / 'dev' / name
    target.touch()
    mount('/dev/' + name, target, flags=MS_BIND)
(root / 'dev' / 'shm').mkdir(exist_ok=True)
mount('tmpfs', root / 'dev' / 'shm', 'tmpfs', MS_NOSUID | MS_NODEV | MS_NOEXEC, 'size=16m')
(root / 'tmp' / 'home').mkdir(parents=True, exist_ok=True)
(root / 'tmp' / 'upper').mkdir()
(root / 'tmp' / 'work').mkdir()
(root / 'src').mkdir(exist_ok=True)
mount(source, root / 'src', flags=MS_BIND)
mount(None, root / 'src', flags=MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)
mount('overlay', root / 'workspace', 'overlay', 0, 'lowerdir=' + str(root / 'src') + ',upperdir=' + str(root / 'tmp' / 'upper') + ',workdir=' + str(root / 'tmp' / 'work'))
os.chroot(root)
os.chdir('/workspace')
env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/tmp/home', 'TMPDIR': '/tmp', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'PYTHONNOUSERSITE': '1', 'PYTHONDONTWRITEBYTECODE': '1', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_TERMINAL_PROMPT': '0'}
os.execvpe(command[0], command, env)
'''


def sandbox_command(argv: list[str], workspace: Path, root: Path) -> list[str]:
    """Build an unshare+chroot+overlay command; no fallback runs repository code on host."""
    unshare = shutil.which("unshare")
    if not sys.platform.startswith("linux") or not unshare:
        raise RuntimeError("Secure test execution is disabled: Linux unshare is unavailable.")
    root = root.resolve()
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Sandbox workspace must be an existing directory.")
    return [unshare, "--user", "--map-root-user", "--mount", "--net", "--ipc", "--uts", "--pid", "--fork", "--kill-child", sys.executable, "-I", "-S", "-c", _SANDBOX_BOOTSTRAP, str(root), str(workspace), json.dumps(argv)]


def run_isolated_process(argv: list[str], workspace: Path, timeout: int = 120, cancel_event=None) -> subprocess.CompletedProcess:
    if not isolation_available():
        raise RuntimeError("Secure test execution is disabled: install Linux unshare support; no unsandboxed fallback is permitted.")
    with tempfile.TemporaryDirectory(prefix="taskflore-sandbox-") as temp:
        root = Path(temp) / "rootfs"
        command = sandbox_command(argv, workspace, root)
        return run_process(command, Path(temp), Path(temp), timeout=timeout, cancel_event=cancel_event)


def _walk_project_files(root: Path):
    visited = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".")]
        visited += len(files)
        if visited > 5000:
            yield None, "Project validation stopped at a 5,000-file limit."
            return
        for name in files:
            path = Path(folder) / name
            if path.is_symlink() or path.stat().st_size > 2_000_000:
                continue
            yield path, None


def check_project_sources(root: Path) -> tuple[str, bool]:
    """Run non-executing parsers only; unsupported languages are explicitly skipped."""
    failures, checks, skipped = [], [], set()
    node = shutil.which("node")
    php = shutil.which("php")
    gofmt = shutil.which("gofmt")
    for path, error in _walk_project_files(root):
        if error:
            return error, False
        if path is None:
            continue
        suffix = path.suffix.lower()
        relative = path.relative_to(root).as_posix()
        try:
            if suffix == '.py':
                ast.parse(path.read_text(encoding='utf-8'), filename=relative)
                checks.append(f"Python syntax: {relative}")
            elif suffix == '.json':
                json.loads(path.read_text(encoding='utf-8'))
                checks.append(f"JSON parse: {relative}")
            elif suffix in {'.js', '.mjs', '.cjs'}:
                if not node:
                    skipped.add('JavaScript (Node.js runtime unavailable)')
                    continue
                result = run_process([node, '--check', str(path)], root, root, timeout=15, output_limit=10_000)
                if result.returncode:
                    failures.append(f"JavaScript syntax failed: {relative}\n{result.stdout[-2000:]}")
                else:
                    checks.append(f"JavaScript syntax: {relative}")
            elif suffix == '.php':
                if not php:
                    skipped.add('PHP (PHP CLI unavailable)')
                    continue
                result = run_process([php, '-n', '-l', str(path)], root, root, timeout=15, output_limit=10_000)
                if result.returncode:
                    failures.append(f"PHP parse failed: {relative}\n{result.stdout[-2000:]}")
                else:
                    checks.append(f"PHP parse: {relative}")
            elif suffix == '.go':
                if not gofmt:
                    skipped.add('Go (gofmt unavailable)')
                    continue
                result = run_process([gofmt, '-d', str(path)], root, root, timeout=15, output_limit=10_000)
                if result.returncode:
                    failures.append(f"Go parser failed: {relative}\n{result.stdout[-2000:]}")
                elif result.stdout.strip():
                    failures.append(f"Go formatting/parser reported differences: {relative}\n{result.stdout[-2000:]}")
                else:
                    checks.append(f"Go parse: {relative}")
            elif suffix in {'.ts', '.tsx', '.jsx', '.vue', '.svelte', '.css', '.html', '.htm', '.rs', '.java', '.kt', '.swift', '.c', '.h', '.cpp', '.hpp', '.cs', '.rb', '.graphql', '.proto'}:
                skipped.add(suffix.lstrip('.').upper())
        except (OSError, UnicodeDecodeError, SyntaxError, json.JSONDecodeError) as exc:
            failures.append(f"{relative}: {exc}")
    report = "Static checks: " + ("; ".join(checks) if checks else "no supported source files detected") + "."
    if skipped:
        report += " Not validated: " + ", ".join(sorted(skipped)) + "."
    if failures:
        report += "\n" + "\n".join(failures[:30])
        return report, False
    return report, True


def has_python_tests(root: Path) -> bool:
    for path, error in _walk_project_files(root):
        if error:
            return False
        if path is not None and ((path.name.startswith('test_') and path.name.endswith('.py')) or path.name.endswith('_test.py')):
            return True
    return False


def project_test_commands(root: Path) -> list[tuple[str, list[str]]]:
    commands = []
    if has_python_tests(root):
        commands.append(("python -I -S -m unittest discover -v", [sys.executable, '-I', '-S', '-m', 'unittest', 'discover', '-v']))
    package = root / 'package.json'
    npm = shutil.which('npm')
    if npm and (root / 'node_modules').is_dir() and package.is_file():
        try:
            scripts = json.loads(package.read_text(encoding='utf-8')).get('scripts', {})
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            scripts = {}
        if isinstance(scripts, dict):
            if isinstance(scripts.get('build'), str):
                commands.append(("npm run build", [npm, 'run', 'build']))
            if isinstance(scripts.get('test'), str):
                commands.append(("npm test", [npm, 'test']))
    return commands


def run_project_tests(root: Path, cancel_event=None) -> tuple[str, int | None]:
    """Static validation is safe everywhere; executing project scripts requires isolation."""
    if cancel_event is not None and cancel_event.is_set():
        raise ProcessCancelled("Validation was not started because its task was cancelled.")
    syntax_output, syntax_ok = check_project_sources(root)
    if not syntax_ok:
        return syntax_output, 1
    commands = project_test_commands(root)
    if not commands:
        return syntax_output + "\nNo supported test/build scripts were discovered; no project code was executed.", None
    if not isolation_available():
        labels = ', '.join(label for label, _ in commands)
        return syntax_output + f"\nExecution blocked: {labels} require a Linux user/mount/network namespace sandbox. No project code was executed.", 125
    outputs = [syntax_output]
    for label, command in commands:
        if cancel_event is not None and cancel_event.is_set():
            raise ProcessCancelled("Validation stopped because its task was cancelled.")
        try:
            result = run_isolated_process(command, root, timeout=120, cancel_event=cancel_event)
        except ProcessCancelled:
            raise
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
            return "\n".join(outputs) + f"\n{label} not run: secure sandbox failed closed: {exc}", 125
        outputs.append(label + "\n" + (result.stdout or "(no output)"))
        if result.returncode:
            return "\n".join(outputs), result.returncode
    return "\n".join(outputs), 0


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "Redirects are disabled for the fixed research provider", headers, fp)


def wikipedia_search(query: str, limit: int = 5) -> list[dict[str, str]]:
    query = query.strip()
    if not query or len(query) > 400:
        raise ValueError("Research query must be between 1 and 400 characters.")
    params = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "format": "json", "utf8": "1", "srlimit": str(max(1, min(5, limit)))})
    url = "https://en.wikipedia.org/w/api.php?" + params
    req = urllib.request.Request(url, headers={"User-Agent": "TaskFlore/0.2 (local research assistant)", "Accept": "application/json"})
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(req, timeout=15) as response:
        data = json.loads(response.read(2_000_000))
    hits = data.get("query", {}).get("search", [])
    if not hits:
        return []
    ids = "|".join(str(int(hit["pageid"])) for hit in hits[:5])
    params = urllib.parse.urlencode({"action": "query", "pageids": ids, "prop": "extracts|info", "exintro": "1", "explaintext": "1", "inprop": "url", "format": "json", "utf8": "1"})
    req = urllib.request.Request("https://en.wikipedia.org/w/api.php?" + params, headers={"User-Agent": "TaskFlore/0.2 (local research assistant)", "Accept": "application/json"})
    with opener.open(req, timeout=15) as response:
        pages = json.loads(response.read(4_000_000)).get("query", {}).get("pages", {})
    sources = []
    for hit in hits[:5]:
        page = pages.get(str(hit.get("pageid")), {})
        extract = re.sub(r"\s+", " ", str(page.get("extract", ""))).strip()
        if not page.get("fullurl") or not extract:
            continue
        sources.append({"title": str(page.get("title", hit.get("title", "")))[:250], "url": page["fullurl"], "extract": extract[:1800]})
    return sources


def arxiv_search(query: str, limit: int = 3) -> list[dict[str, str]]:
    """Search the public arXiv Atom API using its fixed HTTPS origin (no redirects)."""
    query = query.strip()
    if not query or len(query) > 400:
        raise ValueError("Research query must be between 1 and 400 characters.")
    params = urllib.parse.urlencode({"search_query": "all:" + query, "start": "0", "max_results": str(max(1, min(3, limit))), "sortBy": "relevance", "sortOrder": "descending"})
    url = "https://export.arxiv.org/api/query?" + params
    req = urllib.request.Request(url, headers={"User-Agent": "TaskFlore/0.3 (local research assistant)", "Accept": "application/atom+xml, application/xml"})
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(req, timeout=20) as response:
        body = response.read(2_000_000)
    feed = ET.fromstring(body)
    atom = "{http://www.w3.org/2005/Atom}"
    sources = []
    for entry in feed.findall(atom + "entry")[:3]:
        title = re.sub(r"\s+", " ", entry.findtext(atom + "title", "")).strip()
        abstract = re.sub(r"\s+", " ", entry.findtext(atom + "summary", "")).strip()
        entry_id = entry.findtext(atom + "id", "").strip()
        match = re.fullmatch(r"https?://arxiv\.org/abs/((?:[0-9]{4}\.[0-9]{4,5}|[A-Za-z-]+(?:\.[A-Za-z-]+)?/[0-9]{7}))(?:v[0-9]+)?", entry_id)
        if not title or not abstract or not match:
            continue
        paper_id = match.group(1)
        sources.append({"title": title[:250], "url": "https://arxiv.org/abs/" + paper_id, "extract": abstract[:2400]})
    return sources


def save_research(root: Path, task_id: str, title: str, result: str, sources: list[dict[str, str]]) -> Path:
    target = root / "research" / f"{task_id}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# " + title, "", result, "", "## Sources"]
    lines.extend(f"- [{s['title']}]({s['url']})" for s in sources)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target
