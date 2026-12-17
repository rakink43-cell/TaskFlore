import io
import json
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
import http.cookiejar
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.request import Request, urlopen

import app


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        app.DB_PATH = Path(cls.tmp.name) / "test.sqlite3"
        app.init_db()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.jar = http.cookiejar.CookieJar()
        cls.opener = __import__("urllib.request", fromlist=["build_opener"]).build_opener(__import__("urllib.request", fromlist=["HTTPCookieProcessor"]).HTTPCookieProcessor(cls.jar))
        data = json.dumps({"password": "test-passphrase-long-enough"}).encode()
        req = Request(cls.base + "/api/auth/setup", data=data, method="POST", headers={"Content-Type": "application/json", "Origin": cls.base})
        with cls.opener.open(req, timeout=5) as response:
            cls.auth_cookie = response.headers.get("Set-Cookie", "")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.tmp.cleanup()

    def setUp(self):
        with app.connect() as db:
            db.execute("DELETE FROM meetings")
            db.execute("DELETE FROM tasks")

    def call(self, path, method="GET", payload=None, headers=None, authenticated=True):
        data = None if payload is None else json.dumps(payload).encode()
        request_headers = {"Content-Type": "application/json", "Origin": self.base}
        request_headers.update(headers or {})
        req = Request(self.base + path, data=data, method=method, headers=request_headers)
        opener = self.opener if authenticated else __import__("urllib.request", fromlist=["build_opener"]).build_opener()
        with opener.open(req, timeout=5) as response:
            return response.status, json.loads(response.read())

    def test_tool_catalog_is_authenticated_and_model_execution_policy_is_explicit(self):
        status, payload = self.call("/api/tools")
        self.assertEqual(status, 200)
        self.assertIn("Application-controlled only", payload["execution_policy"])
        entry = next(item for item in payload["items"] if item["id"] == "task.status")
        self.assertEqual(entry["risk"], "read")
        self.assertFalse(entry["approval_required"])
        self.assertEqual(entry["employees"], ["pm"])
        _, task = self.call("/api/tasks", "POST", {"prompt":"Only expose this task status", "task_type":"general"})
        result = app.TOOLS.invoke("task.status", "pm", {"task_id":task["id"]}, context={"task_id":task["id"]})
        self.assertEqual(result["id"], task["id"])
        with self.assertRaises(app.tool_registry.ToolDenied):
            app.TOOLS.invoke("task.status", "pm", {"task_id":task["id"]}, context={"task_id":"different-task"})
        try:
            self.call("/api/tools", authenticated=False)
        except Exception as exc:
            self.assertIn("HTTP Error 401", str(exc))
        else:
            self.fail("tool catalog must require authentication")

    def test_brain_injects_authorized_manual_memory_and_logs_provenance(self):
        _, task = self.call("/api/tasks", "POST", {"prompt":"Recall task context", "task_type":"general"})
        status, memory = self.call("/api/memory", "POST", {
            "category":"task_context", "title":"Task note", "content":"Keep the summary concise.",
            "context_type":"task", "context_id":task["id"], "tags":[]})
        self.assertEqual(status, 201)
        row = app.brain_core.BrainRequest(task["id"], task["prompt"], "general", "pm")
        with patch.object(app, "model_chat", return_value="A concise answer.") as infer:
            result = app.generate(task["prompt"], "Project Manager", request=row)
        self.assertEqual(result, "A concise answer.")
        sent = infer.call_args.args[0]
        self.assertIn(memory["content"], sent[-1]["content"])
        with app.connect() as db:
            messages = [item["message"] for item in db.execute("SELECT message FROM task_logs WHERE task_id=?", (task["id"],))]
        self.assertTrue(any(memory["id"] in message and "manual-memory" in message for message in messages))

    def test_authentication_protects_api_and_logout_invalidates_session(self):
        self.assertIn("HttpOnly", self.auth_cookie)
        self.assertIn("SameSite=Strict", self.auth_cookie)
        with app.connect() as db:
            account = db.execute("SELECT password_hash,password_salt,iterations FROM auth_users WHERE username='admin'").fetchone()
            self.assertNotEqual(account["password_hash"], "test-passphrase-long-enough")
            self.assertTrue(app.verify_password("test-passphrase-long-enough", account["password_salt"], account["password_hash"], account["iterations"]))
        self.assertTrue(self.call("/api/auth/status")[1]["authenticated"])
        try:
            self.call("/api/tasks", authenticated=False)
        except Exception as exc:
            self.assertIn("HTTP Error 401", str(exc))
        else:
            self.fail("task API must reject anonymous access")
        try:
            self.call("/api/tasks", "POST", {"prompt": "blocked"}, headers={"Origin": "https://attacker.invalid"})
        except Exception as exc:
            self.assertIn("HTTP Error 403", str(exc))
        else:
            self.fail("state-changing API must reject cross-origin requests")
        self.call("/api/auth/logout", "POST", {})
        self.assertFalse(self.call("/api/auth/status")[1]["authenticated"])
        try:
            self.call("/api/auth/setup", "POST", {"password": "attacker-chosen-passphrase"})
        except Exception as exc:
            self.assertIn("HTTP Error 409", str(exc))
        else:
            self.fail("one-time setup must not allow account replacement")
        try:
            self.call("/api/auth/login", "POST", {"username": "admin", "password": "wrong-password"})
        except Exception as exc:
            self.assertIn("HTTP Error 401", str(exc))
        else:
            self.fail("invalid login must fail")
        try:
            self.call("/api/tasks")
        except Exception as exc:
            self.assertIn("HTTP Error 401", str(exc))
        else:
            self.fail("logged-out session must not access task data")
        self.call("/api/auth/login", "POST", {"username": "admin", "password": "test-passphrase-long-enough"})
        self.assertTrue(self.call("/api/auth/status")[1]["authenticated"])

    def test_origin_validation_requires_matching_scheme_host_and_port(self):
        handler = object.__new__(app.Handler)
        handler.server = SimpleNamespace(is_tls=False)
        handler.headers = {"Origin": "http://taskflore.example:8000", "Host": "taskflore.example:8000"}
        with patch.object(app, "TRUSTED_PROXY", False):
            self.assertTrue(app.auth_origin_ok(handler))
            handler.headers["Origin"] = "https://taskflore.example:8000"
            self.assertFalse(app.auth_origin_ok(handler))
            handler.headers["Origin"] = "http://taskflore.example:8001"
            self.assertFalse(app.auth_origin_ok(handler))
            handler.server.is_tls = True
            handler.headers["Origin"] = "https://taskflore.example:8000"
            self.assertTrue(app.auth_origin_ok(handler))
            handler.headers["Origin"] = "http://taskflore.example:8000"
            self.assertFalse(app.auth_origin_ok(handler))
        with patch.object(app, "TRUSTED_PROXY", True):
            handler.server.is_tls = False
            handler.headers["Origin"] = "https://taskflore.example:8000"
            self.assertTrue(app.auth_origin_ok(handler))

    def test_listener_refuses_plain_network_bind_and_accepts_loopback_or_tls_proxy(self):
        with patch.object(app, "HOST", "0.0.0.0"), patch.object(app, "TLS_CERT", ""), patch.object(app, "TLS_KEY", ""), patch.object(app, "TRUSTED_PROXY", False):
            with self.assertRaisesRegex(RuntimeError, "without HTTPS"):
                app.validate_listener_config()
        with patch.object(app, "HOST", "127.0.0.1"), patch.object(app, "TRUSTED_PROXY", True), patch.object(app, "TLS_CERT", ""), patch.object(app, "TLS_KEY", ""):
            app.validate_listener_config()
        with patch.object(app, "HOST", "0.0.0.0"), patch.object(app, "TRUSTED_PROXY", True):
            with self.assertRaisesRegex(RuntimeError, "requires HOST to be a loopback"):
                app.validate_listener_config()
        with patch.object(app, "HOST", "0.0.0.0"), patch.object(app, "TRUSTED_PROXY", False), patch.object(app, "TLS_CERT", "/tmp/cert.pem"), patch.object(app, "TLS_KEY", "/tmp/key.pem"):
            app.validate_listener_config()

    def test_sqlite_queue_is_persistent_wal_and_single_claim_is_atomic(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Persist and claim this task", "task_type": "general"})
        with app.connect() as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()["status"], "queued")
            self.assertIsNotNone(db.execute("SELECT 1 FROM worker_status WHERE id=1").fetchone())
        first, second = app.Worker(), app.Worker()
        self.assertEqual(first.claim()["id"], task["id"])
        self.assertIsNone(second.claim())
        first.started_at = app.now()
        first.current_task_id = task["id"]
        first.last_completed_at = app.now()
        first.persist_health()
        with app.connect() as reopened:
            self.assertEqual(reopened.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()["status"], "running")
            worker = reopened.execute("SELECT current_task_id,last_completed_at,heartbeat_at FROM worker_status WHERE id=1").fetchone()
            self.assertEqual(worker["current_task_id"], task["id"])
            self.assertTrue(worker["last_completed_at"])
            self.assertTrue(worker["heartbeat_at"])

    def test_process_lock_prevents_second_worker_against_same_database(self):
        self.assertTrue(app.acquire_instance_lock())
        env = dict(os.environ)
        env["TASKFLORE_DB"] = str(app.DB_PATH)
        child = subprocess.run([sys.executable, "-c", "import app; print(app.acquire_instance_lock())"], cwd=app.ROOT, env=env, capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(child.stdout.strip(), "False")
        app.release_instance_lock()

    def test_proxy_header_cannot_enable_secure_cookie_flag(self):
        handler = object.__new__(app.Handler)
        handler.headers = {"X-Forwarded-Proto": "https"}
        handler.server = SimpleNamespace(is_tls=False)
        with patch.object(app, "TRUSTED_PROXY", False):
            self.assertNotIn("; Secure", handler.session_cookie_header("token", 30))
        with patch.object(app, "TRUSTED_PROXY", True):
            self.assertIn("; Secure", handler.session_cookie_header("token", 30))

    def test_direct_tls_server_serves_https_and_sets_secure_session_cookie(self):
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("OpenSSL is needed only to generate a disposable local TLS test certificate")
        with tempfile.TemporaryDirectory() as directory:
            cert, key = Path(directory) / "cert.pem", Path(directory) / "key.pem"
            subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "1", "-subj", "/CN=localhost"], capture_output=True, timeout=20, check=True)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert, key)
            server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
            server.daemon_threads = True
            server.is_tls = True
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"https://127.0.0.1:{server.server_port}"
                client_tls = ssl.create_default_context()
                client_tls.check_hostname = False
                client_tls.verify_mode = ssl.CERT_NONE
                payload = json.dumps({"username": "admin", "password": "test-passphrase-long-enough"}).encode()
                request = Request(base + "/api/auth/login", data=payload, method="POST", headers={"Content-Type": "application/json", "Origin": base})
                with urlopen(request, context=client_tls, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn("; Secure", response.headers.get("Set-Cookie", ""))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_legacy_database_migrations_preserve_rows_and_are_idempotent(self):
        original_db = app.DB_PATH
        with tempfile.TemporaryDirectory() as directory:
            legacy_db = Path(directory) / "legacy.sqlite3"
            with sqlite3.connect(legacy_db) as db:
                db.execute("""CREATE TABLE tasks (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL, employee TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    result TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', requires_approval INTEGER NOT NULL DEFAULT 0
                )""")
                db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,result) VALUES(?,?,?,?,?,?,?,?)", ("legacy-task", "Keep me", "Legacy prompt", "pm", "queued", app.now(), app.now(), "existing result"))
                db.execute("""CREATE TABLE automation_runs (
                    id TEXT PRIMARY KEY, automation_id TEXT NOT NULL, owner_id INTEGER NOT NULL,
                    scheduled_for TEXT NOT NULL, task_id TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'queued',
                    error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                    UNIQUE(automation_id,scheduled_for)
                )""")
                db.execute("INSERT INTO automation_runs(id,automation_id,owner_id,scheduled_for,task_id,status,created_at) VALUES(?,?,?,?,?,?,?)", ("legacy-run", "legacy-automation", 1, app.now(), "legacy-task", "completed", app.now()))
            try:
                app.DB_PATH = legacy_db
                app.init_db()
                app.init_db()
                with app.connect() as db:
                    task = db.execute("SELECT * FROM tasks WHERE id='legacy-task'").fetchone()
                    task_columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
                    run_columns = {row[1] for row in db.execute("PRAGMA table_info(automation_runs)")}
                    legacy_run = db.execute("SELECT status,task_id,attempt FROM automation_runs WHERE id='legacy-run'").fetchone()
                    self.assertEqual(task["title"], "Keep me")
                    self.assertEqual(task["result"], "existing result")
                    self.assertEqual(task["task_type"], "general")
                    self.assertEqual(task["project_id"], "")
                    self.assertTrue({"workflow_id", "condition_json", "automation_run_id"}.issubset(task_columns))
                    self.assertIn("attempt", run_columns)
                    self.assertEqual(tuple(legacy_run), ("completed", "legacy-task", 1))
            finally:
                app.DB_PATH = original_db

    def test_health_and_static_shell(self):
        self.assertEqual(self.call("/api/health")[1], {"ok": True})
        with urlopen(self.base + "/", timeout=3) as response:
            self.assertIn("text/html", response.headers["Content-Type"])
            shell = response.read()
            self.assertIn(b"TaskFlore", shell)
            self.assertIn(b"/theme.css?", shell)
            self.assertIn(b"Skip to workspace content", shell)
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response.headers["Referrer-Policy"], "strict-origin-when-cross-origin")
            self.assertNotIn("frame-ancestors", response.headers["Content-Security-Policy"])
            policy = response.headers["Content-Security-Policy"]
            self.assertIn("https://cdn.jsdelivr.net", policy)
            self.assertIn("https://unpkg.com", policy)
            self.assertIn("style-src 'self' 'unsafe-inline'", policy)
            self.assertIn("img-src 'self' data: blob:", policy)
        with urlopen(self.base + "/preview.js?test=1", timeout=3) as response:
            preview_script = response.read()
            self.assertIn(b"window.TASKFLORE_PREVIEW = false;", preview_script)
        with urlopen(self.base + "/api/health", timeout=3) as response:
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_task_is_persisted_and_can_be_cancelled(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Build a small Python API"})
        self.assertEqual(task["employee"], "developer")
        self.assertEqual(task["status"], "queued")
        self.assertEqual(len(self.call("/api/tasks")[1]), 1)
        _, changed = self.call(f"/api/tasks/{task['id']}", "PATCH", {"action": "cancel"})
        self.assertEqual(changed["status"], "cancelled")

    def test_running_task_cancellation_discards_late_model_result(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Draft a short neutral reply", "task_type": "manager_chat"})
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (task["id"],))
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task["id"],)).fetchone()
        cancel_event = app.register_task_cancel_event(task["id"])
        model_started, release_model = threading.Event(), threading.Event()
        calls, errors = [], []

        def blocked_model(messages, json_mode=False):
            calls.append(messages)
            model_started.set()
            if not release_model.wait(5):
                raise TimeoutError("test did not release the model call")
            return "A late response that must be discarded."

        def process():
            try:
                app.Worker().process_row(row)
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=process)
        try:
            with patch.object(app, "model_chat", side_effect=blocked_model):
                thread.start()
                self.assertTrue(model_started.wait(3), "worker did not reach its model call")
                _, cancelled = self.call(f"/api/tasks/{task['id']}", "PATCH", {"action": "cancel"})
                self.assertEqual(cancelled["status"], "cancelled")
                self.assertTrue(cancel_event.is_set())
                release_model.set()
                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(calls), 1, "cancelled work must not proceed into its review call")
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], app.TaskCancelled)
            final = next(item for item in self.call("/api/tasks")[1] if item["id"] == task["id"])
            self.assertEqual(final["status"], "cancelled")
            self.assertEqual(final["result"], "")
            self.assertFalse(app.set_task(task["id"], "completed", result="late overwrite"))
        finally:
            release_model.set()
            if thread.is_alive():
                thread.join(timeout=3)
            app.clear_task_cancel_event(task["id"])

    def test_workflow_cancel_signals_running_child_and_cancels_all_active_children(self):
        _, parent = self.call("/api/tasks", "POST", {"prompt": "Coordinate a small team plan", "task_type": "workflow"})
        child_id = "cancel-running-child"
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (parent["id"],))
            db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,parent_id,sequence) VALUES(?,?,?,?,?,?,?,?,?,?)", (child_id, "Running child", "Draft a short note", "designer", "running", app.now(), app.now(), "general", parent["id"], 0))
            db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,parent_id,sequence) VALUES(?,?,?,?,?,?,?,?,?,?)", ("queued-cancel-child", "Queued child", "Prepare a short note", "research", "queued", app.now(), app.now(), "general", parent["id"], 1))
        event = app.register_task_cancel_event(child_id)
        try:
            _, cancelled = self.call(f"/api/tasks/{parent['id']}", "PATCH", {"action": "cancel"})
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertTrue(event.is_set())
            with app.connect() as db:
                states = {row["id"]: row["status"] for row in db.execute("SELECT id,status FROM tasks WHERE parent_id=?", (parent["id"],))}
            self.assertEqual(states, {child_id: "cancelled", "queued-cancel-child": "cancelled"})
        finally:
            app.clear_task_cancel_event(child_id)

    def test_manager_chat_is_persisted_and_always_routes_to_project_manager(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "What work is waiting for my review?", "task_type": "manager_chat"})
        self.assertEqual(task["task_type"], "manager_chat")
        self.assertEqual(task["employee"], "pm")
        self.assertEqual(task["status"], "queued")
        self.assertIn("durable work", task["logs"][-1]["message"])
        self.assertEqual(self.call("/api/tasks")[1][0]["id"], task["id"])

    def test_sensitive_request_waits_for_approval(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Send a launch email to the customer list"})
        self.assertTrue(task["requires_approval"])
        self.assertEqual(task["status"], "awaiting_approval")
        _, approved = self.call(f"/api/tasks/{task['id']}", "PATCH", {"action": "approve"})
        self.assertFalse(approved["requires_approval"])
        self.assertEqual(approved["status"], "queued")

    def test_invalid_task_is_rejected(self):
        try:
            self.call("/api/tasks", "POST", {"prompt": " "})
        except Exception as exc:
            self.assertIn("HTTP Error 400", str(exc))
        else:
            self.fail("blank task should be rejected")

    def test_duplicate_active_general_task_is_coalesced(self):
        status, first = self.call("/api/tasks", "POST", {"prompt": "Prepare a short task plan", "task_type": "general"})
        second_status, second = self.call("/api/tasks", "POST", {"prompt": "Prepare a short task plan", "task_type": "general"})
        self.assertEqual(status, 201)
        self.assertEqual(second_status, 200)
        self.assertEqual(first["id"], second["id"])

    def test_development_requires_public_repo_and_two_approvals(self):
        try:
            self.call("/api/tasks", "POST", {"prompt": "Update parser", "task_type": "development", "repo_url": "https://github.com.evil.invalid/org/repo"})
        except Exception as exc:
            self.assertIn("HTTP Error 400", str(exc))
        else:
            self.fail("non-GitHub repository should be rejected")
        _, task = self.call("/api/tasks", "POST", {"prompt": "Update parser", "task_type": "development", "repo_url": "https://github.com/example/parser"})
        self.assertEqual(task["status"], "awaiting_approval")
        self.assertTrue(task["logs"])
        _, approved = self.call(f"/api/tasks/{task['id']}", "PATCH", {"action": "approve"})
        self.assertEqual(approved["status"], "queued")
        self.assertTrue(approved["requires_approval"] is False)
        try:
            self.call(f"/api/tasks/{task['id']}", "PATCH", {"action": "apply"})
        except Exception as exc:
            self.assertIn("HTTP Error 409", str(exc))
        else:
            self.fail("changes cannot be applied before the review phase")

    def test_research_review_retry_uses_saved_summary_without_refetching(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Research a narrow topic", "task_type": "research"})
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (task["id"],))
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task["id"],)).fetchone()
        sources = [{"title": "Topic", "url": "https://en.wikipedia.org/wiki/Topic", "extract": "A source extract."}]
        with patch.object(app.executor, "wikipedia_search", return_value=sources), patch.object(app.executor, "arxiv_search", return_value=[]), patch.object(app, "model_chat", side_effect=["Supported summary [1].", app.ModelUnavailable("Ollama test outage")]):
            with self.assertRaises(app.ModelUnavailable):
                app.research_task(row)
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='waiting_model',error='Ollama test outage' WHERE id=?", (task["id"],))
        _, retried = self.call(f"/api/tasks/{task['id']}", "PATCH", {"action": "retry"})
        self.assertEqual(retried["phase"], "review")
        with app.connect() as db:
            retry_row = db.execute("SELECT * FROM tasks WHERE id=?", (task["id"],)).fetchone()
        with patch.object(app.executor, "wikipedia_search") as wikipedia, patch.object(app.executor, "arxiv_search") as arxiv, patch.object(app, "model_chat", return_value=json.dumps({"verdict": "complete", "report": "The summary is grounded in the stored source."})):
            app.Worker().process_row(retry_row)
            wikipedia.assert_not_called()
            arxiv.assert_not_called()
        final = next(item for item in self.call("/api/tasks")[1] if item["id"] == task["id"])
        self.assertEqual(final["status"], "completed")
        self.assertIn("Supported summary [1].", final["result"])

    def test_failed_specialist_can_be_reassigned_once_and_recovery_is_reviewed(self):
        _, parent = self.call("/api/tasks", "POST", {"prompt": "Coordinate a research and design project.", "task_type": "workflow"})
        parent_id = parent["id"]
        failed_id, good_id = "failed-research", "completed-design"
        timestamp = app.now()
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='queued',phase='review',context_json=? WHERE id=?", (json.dumps({"summary": "A sourced project"}), parent_id))
            db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,parent_id,sequence,result,error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (failed_id, "Find evidence", "Find reliable evidence", "research", "failed", timestamp, timestamp, "research", parent_id, 0, "Provider unavailable", "No source provider responded."))
            db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,parent_id,sequence,result) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (good_id, "Design flow", "Draft flows", "designer", "completed", timestamp, timestamp, "general", parent_id, 1, "The user flow is clear."))
            app.log_event(db, failed_id, "Research adapter failed.", "error")
            app.log_event(db, good_id, "Design Specialist returned a recorded work product.")
            parent_row = db.execute("SELECT * FROM tasks WHERE id=?", (parent_id,)).fetchone()
        failure_review = {"verdict": "incomplete", "report": "Research failed; the UX output is available.", "gaps": ["Evidence is missing."], "rework_employee": "research", "rework_task": "Retry source discovery and provide a cited evidence summary."}
        with patch.object(app, "model_chat", return_value=json.dumps(failure_review)):
            app.review_workflow(parent_row)
        app.coordinate_workflows()
        with app.connect() as db:
            correction = db.execute("SELECT * FROM tasks WHERE parent_id=? ORDER BY sequence DESC LIMIT 1", (parent_id,)).fetchone()
            parent_row = db.execute("SELECT * FROM tasks WHERE id=?", (parent_id,)).fetchone()
        self.assertEqual(correction["status"], "queued")
        self.assertEqual(correction["employee"], "research")
        self.assertEqual(parent_row["review_round"], 1)
        self.assertEqual(app.workflow_context(correction)["failed_work_for_recovery"][0]["status"], "failed")
        sources = [{"title": "Evidence", "url": "https://en.wikipedia.org/wiki/Evidence", "extract": "Evidence extract."}]
        with patch.object(app.executor, "wikipedia_search", return_value=sources), patch.object(app.executor, "arxiv_search", return_value=[]), patch.object(app, "model_chat", return_value="The source supports the revised summary [1]."):
            app.research_task(correction)
        app.coordinate_workflows()
        with app.connect() as db:
            review_row = db.execute("SELECT * FROM tasks WHERE id=?", (parent_id,)).fetchone()
        with patch.object(app, "model_chat", return_value=json.dumps({"verdict": "complete", "report": "Research was recovered and all remaining work was reviewed.", "gaps": [], "rework_employee": None, "rework_task": None})):
            app.review_workflow(review_row)
        final = next(task for task in self.call("/api/tasks")[1] if task["id"] == parent_id)
        self.assertEqual(final["status"], "completed")
        self.assertEqual(final["progress"]["failed"], 1)

    def test_recovery_keeps_workflow_coordinator_and_requeues_running_specialists(self):
        _, parent = self.call("/api/tasks", "POST", {"prompt": "Coordinate a multi-step project and report results.", "task_type": "workflow"})
        child_id = "recovery-child"
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='running',phase='coordinate' WHERE id=?", (parent["id"],))
            db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,parent_id,sequence) VALUES(?,?,?,?,?,?,?,?,?,?)", (child_id, "Child", "Do the child work", "designer", "running", app.now(), app.now(), "general", parent["id"], 0))
        self.assertEqual(app.recover_jobs(), 2)
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (parent["id"],)).fetchone()[0], "running")
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (child_id,)).fetchone()[0], "queued")
        self.assertEqual(app.coordinate_workflows(), None)

    def test_interrupted_jobs_are_requeued_with_a_persistent_event(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Prepare a short task plan", "task_type": "general"})
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (task["id"],))
        self.assertEqual(app.recover_jobs(), 1)
        recovered = self.call("/api/tasks")[1][0]
        self.assertEqual(recovered["status"], "queued")
        self.assertTrue(any("Recovered an interrupted job" in entry["message"] for entry in recovered["logs"]))

    def test_separate_process_restart_recovers_sqlite_running_job(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "restart.sqlite3"
            env = dict(os.environ)
            env.update({"TASKFLORE_DB": str(db_path), "TASKFLORE_WORKSPACES": str(Path(directory) / "workspaces"), "HOST": "127.0.0.1", "TASKFLORE_PASSWORD": "restart-test-passphrase", "OLLAMA_URL": "http://127.0.0.1:1", "TASKFLORE_RETRIES": "0", "TASKFLORE_TIMEOUT": "5"})
            processes = []

            def start_server():
                with socket.socket() as probe:
                    probe.bind(("127.0.0.1", 0))
                    port = probe.getsockname()[1]
                child_env = dict(env, PORT=str(port))
                process = subprocess.Popen([sys.executable, "app.py"], cwd=app.ROOT, env=child_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                processes.append(process)
                base = f"http://127.0.0.1:{port}"
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        self.fail("TaskFlore exited during its restart test")
                    try:
                        with urlopen(base + "/api/health", timeout=1) as response:
                            if response.status == 200:
                                return process, base
                    except OSError:
                        time.sleep(0.05)
                self.fail("TaskFlore did not become healthy in the restart test")

            try:
                first, _ = start_server()
                first.terminate()
                first.wait(timeout=5)
                seed_script = """import app
app.init_db()
with app.connect() as db:
    stamp = app.now()
    db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,phase) VALUES(?,?,?,?,?,?,?,?,?)", ("restart-task","Restart recovery","Return a short result","pm","running",stamp,stamp,"general","prepare"))
    db.execute("INSERT INTO automations(id,owner_id,title,prompt,task_type,project_id,schedule_type,timezone,local_time,weekday,next_run_at,active,retry_limit,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("restart-automation",1,"Scheduled recovery","Prepare a short note","general","","once","UTC",stamp,-1,"",0,0,stamp,stamp))
    db.execute("INSERT INTO tasks(id,title,prompt,employee,status,created_at,updated_at,task_type,phase,automation_run_id) VALUES(?,?,?,?,?,?,?,?,?,?)", ("scheduled-restart-task","Scheduled restart","Prepare a scheduled result","pm","running",stamp,stamp,"general","prepare","restart-run"))
    db.execute("INSERT INTO automation_runs(id,automation_id,owner_id,scheduled_for,task_id,status,created_at) VALUES(?,?,?,?,?,'queued',?)", ("restart-run","restart-automation",1,stamp,"scheduled-restart-task",stamp))
"""
                seeded = subprocess.run([sys.executable, "-c", seed_script], cwd=app.ROOT, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(seeded.returncode, 0, seeded.stderr)
                second, base = start_server()
                jar = http.cookiejar.CookieJar()
                opener = __import__("urllib.request", fromlist=["build_opener"]).build_opener(__import__("urllib.request", fromlist=["HTTPCookieProcessor"]).HTTPCookieProcessor(jar))
                login_data = json.dumps({"username": "admin", "password": "restart-test-passphrase"}).encode()
                login_req = Request(base + "/api/auth/login", data=login_data, method="POST", headers={"Content-Type": "application/json", "Origin": base})
                with opener.open(login_req, timeout=3) as response:
                    self.assertEqual(response.status, 200)
                deadline = time.monotonic() + 5
                recovered_task = scheduled_task = None
                while time.monotonic() < deadline:
                    with opener.open(base + "/api/tasks", timeout=3) as response:
                        tasks = json.loads(response.read())
                    recovered_task = next((task for task in tasks if task["id"] == "restart-task"), None)
                    scheduled_task = next((task for task in tasks if task["id"] == "scheduled-restart-task"), None)
                    recovery_message = "Recovered an interrupted job after server restart"
                    if all(item and any(recovery_message in entry["message"] for entry in item["logs"]) for item in (recovered_task, scheduled_task)):
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(recovered_task)
                self.assertIsNotNone(scheduled_task)
                self.assertTrue(any("Recovered an interrupted job after server restart" in entry["message"] for entry in recovered_task["logs"]))
                self.assertTrue(any("Recovered an interrupted job after server restart" in entry["message"] for entry in scheduled_task["logs"]))
                with sqlite3.connect(db_path) as db:
                    run = db.execute("SELECT status,task_id FROM automation_runs WHERE id='restart-run'").fetchone()
                self.assertEqual(run, ("queued", "scheduled-restart-task"))
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.terminate()
                        try: process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill(); process.wait(timeout=5)

    def test_ollama_chat_retries_transient_http_errors_and_returns_model_text(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b'{"message":{"content":"grounded response"}}'

        previous_retries = app.OLLAMA_RETRIES
        try:
            app.OLLAMA_RETRIES = 1
            transient = __import__("urllib.error", fromlist=["HTTPError"]).HTTPError("http://127.0.0.1/api/chat", 503, "busy", {}, io.BytesIO(b"temporarily busy"))
            with patch.object(app.urllib.request, "urlopen", side_effect=[transient, FakeResponse()]) as request, patch.object(app.time, "sleep"):
                self.assertEqual(app.model_chat([{"role": "user", "content": "hello"}]), "grounded response")
                self.assertEqual(request.call_count, 2)
        finally:
            app.OLLAMA_RETRIES = previous_retries

    def test_worker_records_specialist_output_then_requires_pm_review_before_completion(self):
        _, task = self.call("/api/tasks", "POST", {"prompt": "Prepare a short project specification", "task_type": "general"})
        with app.connect() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (task["id"],))
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task["id"],)).fetchone()
        calls = []
        def fake_model(messages, json_mode=False):
            calls.append(messages[0]["content"])
            with app.connect() as db:
                current = db.execute("SELECT status,phase,result FROM tasks WHERE id=?", (task["id"],)).fetchone()
            if len(calls) == 1:
                self.assertEqual(current["status"], "running")
                self.assertEqual(current["phase"], "prepare")
                return "A concise specification with acceptance criteria."
            self.assertEqual(current["status"], "running")
            self.assertEqual(current["phase"], "review")
            self.assertIn("acceptance criteria", current["result"])
            self.assertTrue(json_mode)
            return json.dumps({"verdict": "complete", "report": "The deliverable addresses the request and has clear acceptance criteria."})
        with patch.object(app, "model_chat", side_effect=fake_model):
            app.Worker().process_row(row)
        completed = next(item for item in self.call("/api/tasks")[1] if item["id"] == task["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(len(calls), 2)
        self.assertIn("Project Manager review", completed["result"])

    def test_workflow_plan_validation_rejects_cycles_duplicates_and_unknown_roles(self):
        valid = {"summary": "Site plan", "tasks": [
            {"employee": "research", "task": "Find source material", "depends_on": []},
            {"employee": "designer", "task": "Draft flows", "depends_on": [0]},
        ]}
        self.assertEqual(len(app.validate_workflow_plan(json.dumps(valid))["tasks"]), 2)
        invalid = [
            {"summary": "bad", "tasks": [{"employee": "pm", "task": "loop", "depends_on": []}, {"employee": "designer", "task": "x", "depends_on": [1]}]},
            {"summary": "bad", "tasks": [{"employee": "research", "task": "same", "depends_on": []}, {"employee": "designer", "task": "same", "depends_on": []}]},
        ]
        for plan in invalid:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                app.validate_workflow_plan(json.dumps(plan))

    def test_end_to_end_workflow_delegates_shares_context_requires_development_approval_and_reviews(self):
        original_workspaces = app.WORKSPACES_ROOT
        app.WORKSPACES_ROOT = Path(self.tmp.name) / "workflow-workspaces"
        app.WORKSPACES_ROOT.mkdir(parents=True, exist_ok=True)
        plan = {"summary": "Create a source-informed mini website.", "tasks": [
            {"employee": "research", "task": "Find reliable background information for the page.", "depends_on": []},
            {"employee": "designer", "task": "Specify the page flow using the research findings.", "depends_on": [0]},
            {"employee": "developer", "task": "Build the reviewed page as a small static website.", "depends_on": [1]},
        ]}
        try:
            _, parent = self.call("/api/tasks", "POST", {"prompt": "Coordinate an end-to-end, source-informed mini website about local-first tools.", "task_type": "workflow"})
            with app.connect() as db:
                db.execute("UPDATE tasks SET status='running' WHERE id=?", (parent["id"],))
                parent_row = db.execute("SELECT * FROM tasks WHERE id=?", (parent["id"],)).fetchone()
            with patch.object(app, "model_chat", return_value=json.dumps(plan)):
                app.create_workflow(parent_row)
            with app.connect() as db:
                children = db.execute("SELECT * FROM tasks WHERE parent_id=? ORDER BY sequence", (parent["id"],)).fetchall()
            self.assertEqual([child["employee"] for child in children], ["research", "designer", "developer"])
            self.assertEqual(children[0]["status"], "queued")
            self.assertEqual(children[1]["status"], "blocked")
            self.assertEqual(children[2]["status"], "awaiting_approval")
            self.assertTrue(children[2]["requires_approval"])

            sources = [{"title": "Local-first software", "url": "https://en.wikipedia.org/wiki/Local-first_software", "extract": "A verified source extract."}]
            with patch.object(app.executor, "wikipedia_search", return_value=sources), patch.object(app.executor, "arxiv_search", return_value=[]), patch.object(app, "model_chat", return_value="The sources describe local-first software [1]."):
                app.research_task(children[0])
            app.coordinate_workflows()
            with app.connect() as db:
                designer = db.execute("SELECT * FROM tasks WHERE parent_id=? AND employee='designer'", (parent["id"],)).fetchone()
            self.assertEqual(designer["status"], "queued")
            with patch.object(app, "model_chat", return_value="Use a clear landing page, evidence section, and accessible navigation.") as model:
                design_result = app.run_workflow_specialist(designer)
                shared = json.loads(model.call_args.args[0][1]["content"])["shared_project_context"]
                self.assertEqual(shared["prerequisite_results"][0]["employee"], "research")
            app.set_task(designer["id"], "completed", result=design_result)
            app.add_log(designer["id"], "Design Specialist employee returned a recorded work product.")
            app.coordinate_workflows()

            _, approved = self.call(f"/api/tasks/{children[2]['id']}", "PATCH", {"action": "approve"})
            self.assertEqual(approved["status"], "queued")
            proposal = {"summary": "Build accessible landing page", "files": [
                {"path": "index.html", "content": '<!doctype html><html><body><main><h1>Local first</h1><script src="app.js"></script></main></body></html>'},
                {"path": "app.js", "content": "document.querySelector('h1').textContent = 'Local first tools';\n"},
            ]}
            with app.connect() as db:
                developer = db.execute("SELECT * FROM tasks WHERE id=?", (children[2]["id"],)).fetchone()
            with patch.object(app, "model_chat", return_value=json.dumps(proposal)):
                app.prepare_workflow_development(developer)
            with app.connect() as db:
                reviewed = db.execute("SELECT * FROM tasks WHERE id=?", (children[2]["id"],)).fetchone()
            self.assertEqual(reviewed["status"], "awaiting_review")
            _, queued = self.call(f"/api/tasks/{children[2]['id']}", "PATCH", {"action": "apply"})
            self.assertEqual(queued["status"], "queued")
            with app.connect() as db:
                apply_row = db.execute("SELECT * FROM tasks WHERE id=?", (children[2]["id"],)).fetchone()
            app.apply_development(apply_row)
            app.coordinate_workflows()
            with app.connect() as db:
                review_row = db.execute("SELECT * FROM tasks WHERE id=?", (parent["id"],)).fetchone()
            self.assertEqual(review_row["status"], "queued")
            first_review = {"verdict": "incomplete", "report": "The implementation is ready, but it needs a final accessibility-focused UX pass.", "gaps": ["Document keyboard and screen-reader states."], "rework_employee": "designer", "rework_task": "Review the completed page for keyboard and screen-reader states and report any concrete gaps."}
            with patch.object(app, "model_chat", return_value=json.dumps(first_review)):
                app.review_workflow(review_row)
            app.coordinate_workflows()
            with app.connect() as db:
                correction = db.execute("SELECT * FROM tasks WHERE parent_id=? ORDER BY sequence DESC LIMIT 1", (parent["id"],)).fetchone()
            self.assertEqual(correction["employee"], "designer")
            self.assertEqual(correction["status"], "queued")
            with patch.object(app, "model_chat", return_value="Keyboard order is logical; provide a visible focus indicator and descriptive page title."):
                correction_result = app.run_workflow_specialist(correction)
            app.set_task(correction["id"], "completed", result=correction_result)
            app.add_log(correction["id"], "Bounded UX correction completed.")
            app.coordinate_workflows()
            with app.connect() as db:
                final_review_row = db.execute("SELECT * FROM tasks WHERE id=?", (parent["id"],)).fetchone()
            with patch.object(app, "model_chat", return_value=json.dumps({"verdict": "complete", "report": "Research, UX design, the generated website, and the bounded accessibility review were completed. JavaScript syntax passed; no project test suite was supplied.", "gaps": [], "rework_employee": None, "rework_task": None})):
                app.review_workflow(final_review_row)
            final = self.call("/api/tasks")[1]
            parent_final = next(task for task in final if task["id"] == parent["id"])
            self.assertEqual(parent_final["status"], "completed")
            self.assertEqual(parent_final["progress"]["completed"], 4)
            self.assertTrue(any("verified all child statuses" in event["message"] for event in parent_final["logs"]))
            roster = self.call("/api/employees")[1]
            self.assertEqual({employee["id"] for employee in roster}, {"pm", "research", "developer", "designer", "marketing"})
            self.assertGreaterEqual(next(employee for employee in roster if employee["id"] == "developer")["completed_count"], 1)
            self.assertTrue(all("tools" in employee and "responsibility" in employee for employee in roster))
        finally:
            app.WORKSPACES_ROOT = original_workspaces

    def test_model_selection_accepts_only_installed_models_and_persists(self):
        previous = app.MODEL
        try:
            with patch.object(app, "model_tags", return_value=[{"name": "llama3.2:latest"}, {"name": "qwen2.5:3b"}]):
                _, result = self.call("/api/settings/model", "POST", {"model": "llama3.2:latest"})
                self.assertEqual(result["model"], "llama3.2:latest")
                self.assertEqual(app.MODEL, "llama3.2:latest")
                with app.connect() as db:
                    self.assertEqual(db.execute("SELECT value FROM app_settings WHERE key='model'").fetchone()[0], "llama3.2:latest")
                try:
                    self.call("/api/settings/model", "POST", {"model": "missing:latest"})
                except Exception as exc:
                    self.assertIn("HTTP Error 400", str(exc))
                else:
                    self.fail("uninstalled model must not be selectable")
        finally:
            app.MODEL = previous
            with app.connect() as db:
                db.execute("UPDATE app_settings SET value=? WHERE key='model'", (previous,))

    def test_compatible_provider_requires_https_except_loopback(self):
        self.assertEqual(app.validate_compatible_url("https://api.groq.com/openai/v1"), "https://api.groq.com/openai/v1")
        self.assertEqual(app.validate_compatible_url("http://127.0.0.1:8080/v1"), "http://127.0.0.1:8080/v1")
        for endpoint in ("http://api.example.test/v1", "https://user:secret@example.test/v1", "https://api.example.test/v1?key=hidden"):
            with self.subTest(endpoint=endpoint), self.assertRaises(RuntimeError):
                app.validate_compatible_url(endpoint)

    def test_openai_compatible_adapter_sends_json_mode_and_bearer_key(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b'{"choices":[{"message":{"content":"verified adapter sample"}}]}'
        with patch.object(app, "AI_PROVIDER", "openai-compatible"), patch.object(app, "MODEL", "free-model"), patch.object(app, "OPENAI_COMPAT_URL", "https://api.example.test/v1"), patch.object(app, "openai_compatible_api_key", return_value="test-secret-key"):
            with patch.object(app.urllib.request, "urlopen", return_value=FakeResponse()) as request:
                self.assertEqual(app.model_chat([{"role": "user", "content": "reply in JSON"}], json_mode=True), "verified adapter sample")
            sent = request.call_args.args[0]
            self.assertEqual(sent.full_url, "https://api.example.test/v1/chat/completions")
            self.assertEqual(sent.get_header("Authorization"), "Bearer test-secret-key")
            self.assertEqual(json.loads(sent.data)["response_format"], {"type": "json_object"})

    def test_openai_compatible_model_discovery_uses_authenticated_models_endpoint(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b'{"data":[{"id":"openai/gpt-oss-20b"},{"id":"qwen/qwen3.8-27b"}]}'
        with patch.object(app, "AI_PROVIDER", "openai-compatible"), patch.object(app, "OPENAI_COMPAT_URL", "https://api.groq.com/openai/v1"), patch.object(app, "openai_compatible_api_key", return_value="secret-model-list-key"):
            with patch.object(app.urllib.request, "urlopen", return_value=FakeResponse()) as request:
                self.assertEqual(app.model_tags(), [{"name": "openai/gpt-oss-20b"}, {"name": "qwen/qwen3.8-27b"}])
            self.assertEqual(request.call_args.args[0].full_url, "https://api.groq.com/openai/v1/models")
            self.assertEqual(request.call_args.args[0].get_header("Authorization"), "Bearer secret-model-list-key")

    def test_provider_model_discovery_is_short_cached(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b'{"data":[{"id":"openai/gpt-oss-20b"}]}'
        app.clear_model_cache()
        try:
            with patch.object(app, "AI_PROVIDER", "openai-compatible"), patch.object(app, "OPENAI_COMPAT_URL", "https://api.example.test/v1"), patch.object(app, "openai_compatible_api_key", return_value="test-key"):
                with patch.object(app.urllib.request, "urlopen", return_value=FakeResponse()) as request:
                    self.assertEqual(app.model_tags(), [{"name": "openai/gpt-oss-20b"}])
                    self.assertEqual(app.model_tags(), [{"name": "openai/gpt-oss-20b"}])
                    self.assertEqual(request.call_count, 1)
        finally:
            app.clear_model_cache()

    def test_provider_error_and_status_never_return_api_key(self):
        secret = "gsk_test_secret_do_not_leak"
        with patch.object(app, "AI_PROVIDER", "openai-compatible"), patch.object(app, "MODEL", "openai/gpt-oss-20b"), patch.object(app, "OPENAI_COMPAT_URL", "https://api.groq.com/openai/v1"), patch.object(app, "openai_compatible_api_key", return_value=secret):
            error = __import__("urllib.error", fromlist=["HTTPError"]).HTTPError("https://api.groq.com/openai/v1/chat/completions", 401, "bad key", {}, io.BytesIO(("invalid " + secret).encode()))
            with patch.object(app.urllib.request, "urlopen", side_effect=error):
                with self.assertRaises(app.ModelUnavailable) as raised:
                    app.model_chat([{"role": "user", "content": "hi"}])
            self.assertNotIn(secret, str(raised.exception))
            with patch.object(app, "model_tags", return_value=[{"name": "openai/gpt-oss-20b"}]):
                payload = json.dumps(self.call("/api/status")[1])
            self.assertNotIn(secret, payload)
            self.assertNotIn("/openai/v1", payload)
            self.assertIn("openai-compatible", payload)
            self.assertIn("api_key_configured", payload)

    def test_provider_setting_switches_without_overwriting_ollama_model(self):
        previous_provider, previous_model = app.AI_PROVIDER, app.MODEL
        try:
            with patch.object(app, "OPENAI_COMPAT_URL", "https://generativelanguage.googleapis.com/v1beta/openai"), patch.object(app, "OPENAI_COMPAT_MODEL", "gemini-3.8-flash"):
                _, changed = self.call("/api/settings/provider", "POST", {"provider": "openai-compatible"})
                self.assertEqual(changed["provider"], "openai-compatible")
                self.assertEqual(app.MODEL, "gemini-3.8-flash")
                with app.connect() as db:
                    self.assertEqual(db.execute("SELECT value FROM app_settings WHERE key='model'").fetchone()[0], previous_model)
                _, restored = self.call("/api/settings/provider", "POST", {"provider": "ollama"})
                self.assertEqual(restored["provider"], "ollama")
                self.assertEqual(app.MODEL, previous_model)
        finally:
            app.AI_PROVIDER, app.MODEL = previous_provider, previous_model
            with app.connect() as db:
                db.execute("UPDATE app_settings SET value=? WHERE key='ai_provider'", (previous_provider,))
                if previous_provider == "ollama":
                    db.execute("UPDATE app_settings SET value=? WHERE key='model'", (previous_model,))
                else:
                    db.execute("UPDATE app_settings SET value=? WHERE key='openai_compatible_model'", (previous_model,))

    def test_endpoint_display_never_returns_url_credentials_or_query(self):
        previous = app.OLLAMA_URL
        try:
            app.OLLAMA_URL = "https://model-user:very-secret@example.invalid:8443/path?api_key=hidden"
            shown = app.display_model_endpoint()
            self.assertEqual(shown, "https://example.invalid:8443")
            self.assertNotIn("very-secret", shown)
            self.assertNotIn("hidden", shown)
        finally:
            app.OLLAMA_URL = previous

    def test_meeting_lifecycle_persists_presence_chat_and_explicit_summary(self):
        status, created = self.call("/api/meetings", "POST", {"title": "Weekly planning", "display_name": "Host"})
        self.assertEqual(status, 201)
        meeting = created["meeting"]
        meeting_id, host_id, code = meeting["id"], created["participant_id"], meeting["join_code"]
        self.assertFalse(meeting["audio"]["group_audio_available"])
        self.assertEqual(meeting["participants"][0]["display_name"], "Host")

        salt, digest = app.password_record("another-test-passphrase-long")
        with app.connect() as db:
            cursor = db.execute("INSERT INTO auth_users(username,password_salt,password_hash,iterations,role,created_at) VALUES('attendee',?,?,?,'admin',?)", (salt, digest, app.PASSWORD_ITERATIONS, app.now()))
            attendee_id = cursor.lastrowid
        token, _ = app.create_session(attendee_id)

        def attendee_call(path, method="GET", payload=None):
            data = None if payload is None else json.dumps(payload).encode()
            request = Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json", "Origin": self.base, "Cookie": f"{app.SESSION_COOKIE}={token}"})
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())

        status, joined = attendee_call("/api/meetings/join", "POST", {"join_code": code.lower(), "display_name": "Guest"})
        self.assertEqual(status, 200)
        guest_id = joined["participant_id"]
        self.assertEqual(len(joined["meeting"]["participants"]), 2)
        self.assertTrue(next(person for person in joined["meeting"]["participants"] if person["participant_id"] == host_id)["is_host"])
        status, _ = attendee_call(f"/api/meetings/{meeting_id}/messages", "POST", {"participant_id": guest_id, "kind": "chat", "body": "We should review the launch checklist."})
        self.assertEqual(status, 200)
        attendee_call(f"/api/meetings/{meeting_id}/messages", "POST", {"participant_id": guest_id, "kind": "decision", "body": "Launch review is Friday."})
        attendee_call(f"/api/meetings/{meeting_id}/messages", "POST", {"participant_id": guest_id, "kind": "action", "body": "Prepare checklist", "assigned_to": "Guest"})
        attendee_call(f"/api/meetings/{meeting_id}/controls", "POST", {"participant_id": guest_id, "mic_enabled": True, "speaking": True})
        guest_room = attendee_call(f"/api/meetings/{meeting_id}?participant_id={guest_id}")[1]
        guest = next(person for person in guest_room["participants"] if person["participant_id"] == guest_id)
        self.assertTrue(guest["mic_enabled"])
        self.assertTrue(guest["speaking"])
        self.assertEqual(len(guest_room["messages"]), 3)
        with self.assertRaises(Exception):
            attendee_call(f"/api/meetings/{meeting_id}/end", "POST", {"participant_id": guest_id})

        status, ended = self.call(f"/api/meetings/{meeting_id}/end", "POST", {"participant_id": host_id})
        self.assertEqual(status, 200)
        summary = ended["meeting"]["summary"]
        self.assertEqual(summary["duration_seconds"], ended["meeting"]["duration_seconds"])
        self.assertIn("Launch review is Friday.", summary["decisions"])
        self.assertEqual(summary["assigned_tasks"][0], {"task": "Prepare checklist", "assigned_to": "Guest"})
        self.assertIn("We should review the launch checklist.", summary["key_points"])
        self.assertIn("No audio was recorded or transcribed", summary["source_note"])
        self.assertFalse(ended["meeting"]["join_code"])

    def test_meeting_host_request_is_queued_as_existing_manager_chat_task(self):
        _, created = self.call("/api/meetings", "POST", {"title": "Design review"})
        meeting = created["meeting"]
        _, response = self.call(f"/api/meetings/{meeting['id']}/host", "POST", {"participant_id": created["participant_id"], "prompt": "Use the recorded design risks to suggest a follow-up."})
        request = response["meeting"]["host_requests"][0]
        with app.connect() as db:
            task = db.execute("SELECT task_type,employee,status,prompt FROM tasks WHERE id=?", (request["id"],)).fetchone()
        self.assertEqual((task["task_type"], task["employee"], task["status"]), ("manager_chat", "pm", "queued"))
        self.assertIn("recorded notes only", task["prompt"])
        self.assertNotIn("audio", task["prompt"].lower())


if __name__ == "__main__":
    unittest.main()
