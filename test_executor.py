import hashlib
import json
import tempfile
import threading
import time
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import executor


class ExecutorTests(unittest.TestCase):
    def test_cancel_event_terminates_owned_child_process_promptly(self):
        cancel_event = threading.Event()
        timer = threading.Thread(target=lambda: (time.sleep(0.2), cancel_event.set()))
        timer.start()
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(executor.ProcessCancelled):
                executor.run_process([sys.executable, "-c", "import time; time.sleep(20)"], Path(directory), Path(directory), timeout=30, cancel_event=cancel_event)
        timer.join(timeout=2)
        self.assertFalse(timer.is_alive())
        self.assertLess(time.monotonic() - started, 4)

    def test_cancelled_clone_removes_partial_task_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "clone"

            def cancelled_clone(*args, **kwargs):
                workspace.mkdir()
                (workspace / "partial.txt").write_text("partial")
                raise executor.ProcessCancelled("cancelled")

            with patch.object(executor, "run_process", side_effect=cancelled_clone):
                with self.assertRaises(executor.ProcessCancelled):
                    executor.clone_public_repo("https://github.com/example/project", workspace)
            self.assertFalse(workspace.exists())

    def test_public_github_url_is_strictly_validated(self):
        self.assertEqual(executor.validate_github_url("https://github.com/org/project"), "https://github.com/org/project.git")
        self.assertEqual(executor.validate_github_url("https://github.com/org/project.git/"), "https://github.com/org/project.git")
        for value in (
            "http://github.com/org/project", "https://github.com.evil.test/org/project",
            "https://user:pass@github.com/org/project", "https://gitlab.com/org/project",
            "https://github.com/org/project/tree/main",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                executor.validate_github_url(value)

    def test_secret_traversal_and_symlink_files_are_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "safe.txt").write_text("ok")
            (root / "private.env").write_text("not for model")
            with self.assertRaises(ValueError):
                executor.safe_relative_path(root, "../outside")
            with self.assertRaises(ValueError):
                executor.safe_relative_path(root, ".env")
            (root / "link").symlink_to(root / "safe.txt")
            with self.assertRaises(ValueError):
                executor.safe_relative_path(root, "link")
            (root / "README.md").write_text("hello")
            (root / "README").write_text("extensionless overview")
            (root / ".github").mkdir()
            (root / ".github" / "config.yml").write_text("hidden")
            context = executor.repository_context(root)
            paths = {item["path"] for item in context}
            self.assertIn("README.md", paths)
            self.assertIn("README", paths)
            self.assertNotIn("private.env", paths)
            self.assertNotIn(".github/config.yml", paths)
            self.assertNotIn("link", paths)

    def test_reviewed_patch_applies_and_refuses_stale_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "app.py"
            target.write_text("old\n")
            proposal = executor.validate_proposal(json.dumps({"summary": "Update app", "files": [{"path": "app.py", "content": "new\n"}]}))
            reviewed = executor.fingerprint_proposal(root, proposal)
            self.assertEqual(reviewed["files"][0]["base_sha256"], hashlib.sha256(b"old\n").hexdigest())
            target.write_text("user edit\n")
            with self.assertRaisesRegex(ValueError, "File changed since proposal review"):
                executor.apply_proposal(root, reviewed)
            self.assertEqual(target.read_text(), "user edit\n")
            target.write_text("old\n")
            self.assertEqual(executor.apply_proposal(root, reviewed), ["app.py"])
            self.assertEqual(target.read_text(), "new\n")

    def test_invalid_patch_paths_and_duplicate_names_are_rejected(self):
        for files in (
            [{"path": "../outside", "content": "bad"}],
            [{"path": ".env", "content": "bad"}],
            [{"path": "same.py", "content": "a"}, {"path": "same.py", "content": "b"}],
        ):
            with self.subTest(files=files), self.assertRaises(ValueError):
                executor.validate_proposal(json.dumps({"files": files}))

    def test_python_tests_run_in_task_working_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_example.py").write_text("import unittest\nclass Example(unittest.TestCase):\n def test_math(self): self.assertEqual(2 + 2, 4)\n")
            output, code = executor.run_project_tests(root)
            self.assertEqual(code, 0, output)
            self.assertIn("Ran 1 test", output)

    def test_static_validation_reports_languages_without_claiming_unavailable_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "valid.py").write_text("answer = 6 * 7\n")
            (root / "valid.js").write_text("const answer = 42;\n")
            output, ok = executor.check_project_sources(root)
            self.assertTrue(ok, output)
            self.assertIn("Python syntax", output)
            if __import__("shutil").which("node"):
                self.assertIn("JavaScript syntax", output)
            output, code = executor.run_project_tests(root)
            self.assertIsNone(code)
            self.assertIn("no project code was executed", output)

    @unittest.skipUnless(__import__("shutil").which("node") and __import__("shutil").which("npm"), "Node.js/npm unavailable")
    def test_existing_npm_build_script_runs_in_disposable_workspace(self):
        if not executor.isolation_available():
            self.skipTest("Linux namespace/mount sandbox unavailable; execution must fail closed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "node_modules").mkdir()
            (root / "package.json").write_text('{"scripts":{"build":"node build.js"}}')
            (root / "build.js").write_text("require('fs').writeFileSync('build-output.txt', 'built')\n")
            output, code = executor.run_project_tests(root)
            self.assertEqual(code, 0, output)
            self.assertIn("npm run build", output)
            self.assertFalse((root / "build-output.txt").exists())

    @unittest.skipUnless(__import__("sys").platform.startswith("linux"), "Linux namespace sandbox required")
    def test_isolated_test_run_has_disposable_overlay_and_no_host_environment(self):
        if not executor.isolation_available():
            self.skipTest("Linux namespace/mount sandbox unavailable; execution must fail closed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            marker = Path(tmp) / "host-write.txt"
            script = (
                "import os, pathlib, socket\n"
                f"assert not pathlib.Path({str(marker)!r}).exists()\n"
                "assert not os.environ.get('OPENAI_API_KEY')\n"
                "pathlib.Path('sandbox-write.txt').write_text('ephemeral')\n"
                "try:\n socket.create_connection(('1.1.1.1', 443), timeout=1)\n"
                "except OSError:\n pass\n"
                "else:\n raise AssertionError('network unexpectedly available')\n"
                "print('sandbox-ok')\n"
            )
            result = executor.run_isolated_process([__import__("sys").executable, "-I", "-S", "-c", script], root)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("sandbox-ok", result.stdout)
            self.assertFalse(marker.exists())
            self.assertFalse((root / "sandbox-write.txt").exists())

    def test_research_output_saves_source_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = executor.save_research(Path(tmp), "abc123", "Topic", "Summary [1].", [{"title": "Article", "url": "https://en.wikipedia.org/wiki/Article", "extract": "Text"}])
            content = target.read_text()
            self.assertIn("Summary [1].", content)
            self.assertIn("https://en.wikipedia.org/wiki/Article", content)

    def test_arxiv_adapter_parses_abstract_and_emits_canonical_source_link(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1):
                return b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>https://arxiv.org/abs/2301.00001v2</id><title> Local Models </title><summary>Abstract text.</summary></entry><entry><id>https://evil.example/abs/ignore</id><title>Bad</title><summary>Ignore.</summary></entry></feed>'''

        class FakeOpener:
            def __init__(self): self.request = None
            def open(self, request, timeout): self.request = request; return FakeResponse()

        opener = FakeOpener()
        with patch.object(executor.urllib.request, "build_opener", return_value=opener):
            sources = executor.arxiv_search("local models")
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["title"], "Local Models")
        self.assertEqual(sources[0]["url"], "https://arxiv.org/abs/2301.00001")
        self.assertEqual(sources[0]["extract"], "Abstract text.")
        self.assertTrue(opener.request.full_url.startswith("https://export.arxiv.org/api/query?"))

    def test_wikipedia_adapter_parses_source_extracts_and_keeps_host_fixed(self):
        class FakeResponse:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return self.body

        class FakeOpener:
            def __init__(self): self.calls = []
            def open(self, request, timeout):
                self.calls.append(request.full_url)
                if len(self.calls) == 1:
                    body = {"query": {"search": [{"pageid": 42, "title": "Public topic"}]}}
                else:
                    body = {"query": {"pages": {"42": {"title": "Public topic", "fullurl": "https://en.wikipedia.org/wiki/Public_topic", "extract": "A source extract."}}}}
                return FakeResponse(json.dumps(body).encode())

        opener = FakeOpener()
        with patch.object(executor.urllib.request, "build_opener", return_value=opener):
            sources = executor.wikipedia_search("public topic")
        self.assertEqual(sources[0]["title"], "Public topic")
        self.assertEqual(sources[0]["extract"], "A source extract.")
        self.assertEqual(len(opener.calls), 2)
        self.assertTrue(all(url.startswith("https://en.wikipedia.org/w/api.php?") for url in opener.calls))
        self.assertIn("srsearch=public+topic", opener.calls[0])


if __name__ == "__main__":
    unittest.main()
