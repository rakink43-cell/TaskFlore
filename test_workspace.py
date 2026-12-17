import http.cookiejar
import json
import tempfile
from datetime import datetime, timedelta, timezone
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

import app
import workspace


class WorkspaceApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_db = app.DB_PATH
        cls.temp = tempfile.TemporaryDirectory()
        app.DB_PATH = Path(cls.temp.name) / "workspace-test.sqlite3"
        app.init_db()
        salt, digest = app.password_record("workspace-test-passphrase")
        with app.connect() as db:
            db.execute("INSERT INTO auth_users(username,password_salt,password_hash,iterations,role,created_at) VALUES('admin',?,?,?,'admin',?)", (salt, digest, app.PASSWORD_ITERATIONS, app.now()))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.jar = http.cookiejar.CookieJar()
        cls.client = build_opener(HTTPCookieProcessor(cls.jar))
        body = json.dumps({"username": "admin", "password": "workspace-test-passphrase"}).encode()
        with cls.client.open(Request(cls.base + "/api/auth/login", data=body, method="POST", headers={"Content-Type": "application/json", "Origin": cls.base}), timeout=5):
            pass

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        app.DB_PATH = cls.original_db
        cls.temp.cleanup()

    def setUp(self):
        with app.connect() as db:
            db.execute("DELETE FROM workflow_runs")
            db.execute("DELETE FROM workflows")
            db.execute("DELETE FROM automation_runs")
            db.execute("DELETE FROM automations")
            db.execute("DELETE FROM memories")
            db.execute("DELETE FROM memory_audit")
            db.execute("DELETE FROM project_files")
            db.execute("DELETE FROM project_activity")
            db.execute("DELETE FROM project_members")
            db.execute("DELETE FROM projects")
            db.execute("DELETE FROM employee_events")
            db.execute("DELETE FROM tasks")
            db.execute("DELETE FROM employees WHERE builtin=0")
        with app._API_ERROR_LOCK:
            app._API_ERROR_EVENTS.clear()

    def call(self, path, method="GET", payload=None):
        raw = None if payload is None else json.dumps(payload).encode()
        req = Request(self.base + path, data=raw, method=method, headers={"Content-Type": "application/json", "Origin": self.base})
        with self.client.open(req, timeout=6) as response:
            return response.status, json.loads(response.read())

    def error(self, path, method, payload, expected):
        try:
            self.call(path, method, payload)
        except HTTPError as exc:
            self.assertEqual(exc.code, expected)
            return json.loads(exc.read())
        self.fail(f"Expected HTTP {expected} for {method} {path}")

    def create_employee(self, name="Knowledge Editor"):
        return self.call("/api/employees", "POST", {"name": name, "role": "editor", "specialty": "Editorial review", "description": "Careful text work", "responsibility": "Review writing", "skills": ["editing", "summaries"], "capabilities": ["text output"], "availability": "available", "active": True, "color": "#3366cc"})[1]

    def test_dynamic_employee_crud_workload_and_safeguards(self):
        created = self.create_employee()
        self.assertEqual(created["skills"], ["editing", "summaries"])
        listed = self.call("/api/employees?limit=2&offset=0")[1]
        self.assertEqual(listed["total"], 6)
        self.assertEqual(len(listed["items"]), 2)
        updated = {"name": created["name"], "role": "editor", "specialty": "Proofreading", "description": "Proofreads", "responsibility": "Check clarity", "skills": ["proofreading"], "capabilities": ["review notes"], "availability": "away", "active": True, "color": "#445566"}
        saved = self.call(f"/api/employees/{created['id']}", "PUT", updated)[1]
        self.assertEqual(saved["specialty"], "Proofreading")
        self.call(f"/api/employees/{created['id']}", "PUT", {**updated, "availability": "unavailable"})
        self.error("/api/tasks", "POST", {"prompt": "Prepare a neutral writing brief", "task_type": "general", "employee_id": created["id"]}, 400)
        self.call(f"/api/employees/{created['id']}", "PUT", {**updated, "availability": "available"})
        task = self.call("/api/tasks", "POST", {"prompt": "Prepare a neutral writing brief", "task_type": "general", "employee_id": created["id"]})[1]
        self.assertEqual(task["employee"], created["id"])
        captured = {}
        def fake_model(messages, json_mode=False):
            captured["system"] = messages[0]["content"]
            return "A bounded editorial work product."
        with patch.object(app, "model_chat", side_effect=fake_model):
            self.assertEqual(app.generate("Prepare a neutral writing brief", created["id"]), "A bounded editorial work product.")
        self.assertIn(created["name"], captured["system"])
        self.assertNotIn("Project Manager", captured["system"])
        self.error(f"/api/employees/{created['id']}", "DELETE", None, 409)
        self.error("/api/employees/pm", "DELETE", None, 409)
        self.assertIn("events", self.call(f"/api/employees/{created['id']}/activity")[1])

    def test_project_task_association_file_metadata_and_delete_guard(self):
        employee = self.create_employee()
        project = self.call("/api/projects", "POST", {"name": "Atlas", "description": "A local research project", "status": "active", "priority": "high", "repo_url": "https://github.com/example/atlas", "employee_ids": [employee["id"]]})[1]
        task = self.call("/api/projects/" + project["id"] + "/tasks", "POST", {"prompt": "Prepare a local project brief", "employee_id": employee["id"]})[1]
        self.assertEqual(task["project_id"], project["id"])
        summary = self.call("/api/projects/" + project["id"])[1]
        self.assertEqual(summary["task_count"], 1)
        self.assertEqual(summary["progress"], 0)
        self.call("/api/projects/" + project["id"] + "/files", "POST", {"name": "notes.md", "path": "docs/notes.md", "media_type": "text/markdown", "size_bytes": 123, "metadata": {"origin": "operator"}})
        self.assertEqual(len(self.call("/api/projects/" + project["id"] + "/files")[1]), 1)
        self.assertEqual(self.call("/api/projects/" + project["id"] + "/repository")[1]["pull_requests"], "not connected")
        self.error("/api/projects/" + project["id"], "DELETE", None, 409)
        self.call("/api/tasks/" + task["id"], "PATCH", {"action": "cancel"})
        deleted = self.call("/api/projects/" + project["id"], "DELETE", None)[1]
        self.assertEqual(deleted["detached_tasks"], 1)
        self.assertEqual(self.call("/api/tasks")[1][0]["project_id"], "")

    def test_private_memory_search_duplicate_update_and_delete_audit(self):
        payload = {"category": "decision", "title": "Naming", "content": "Use concise local-first language.", "context_type": "project", "context_id": "alpha", "tags": ["voice", "copy"]}
        first = self.call("/api/memory", "POST", payload)[1]
        duplicate = self.call("/api/memory", "POST", payload)[1]
        self.assertEqual(first["id"], duplicate["id"])
        self.assertEqual(self.call("/api/memory?q=local-first&category=decision")[1]["total"], 1)
        with app.connect() as db:
            other = {**payload, "id": "private-other-user", "owner_id": 999}
            db.execute("INSERT INTO memories(id,owner_id,category,title,content,context_type,context_id,tags_json,content_hash,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (other["id"], other["owner_id"], other["category"], "Other", "secret phrase", "", "", "[]", "other-hash", app.now(), app.now()))
        self.assertEqual(self.call("/api/memory?q=secret")[1]["total"], 0)
        updated = self.call("/api/memory/" + first["id"], "PUT", {**payload, "title": "Updated naming"})[1]
        self.assertEqual(updated["title"], "Updated naming")
        self.call("/api/memory/" + first["id"], "DELETE", None)
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT action FROM memory_audit WHERE memory_id=? ORDER BY id DESC LIMIT 1", (first["id"],)).fetchone()[0], "deleted")

    def test_timezone_aware_automation_claim_idempotency_and_bounded_retry(self):
        future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="seconds")
        automation = self.call("/api/automations", "POST", {"title": "Daily note", "prompt": "Prepare a neutral daily note", "task_type": "general", "schedule_type": "once", "timezone": "Asia/Dhaka", "run_at": future, "retry_limit": 1})[1]
        due = (datetime.fromisoformat(automation["next_run_at"]) + timedelta(seconds=1)).isoformat(timespec="seconds")
        self.assertEqual(workspace.dispatch_due(app.connect, lambda: due), 1)
        self.assertEqual(workspace.dispatch_due(app.connect, lambda: due), 0)
        with app.connect() as db:
            first = db.execute("SELECT * FROM automation_runs WHERE automation_id=?", (automation["id"],)).fetchone()
            db.execute("UPDATE tasks SET status='failed',error='provider failed' WHERE id=?", (first["task_id"],))
            workspace.sync_automation_runs(db, due)
            runs = db.execute("SELECT * FROM automation_runs WHERE automation_id=? ORDER BY attempt", (automation["id"],)).fetchall()
        self.assertEqual([row["attempt"] for row in runs], [1, 2])
        self.assertEqual(runs[1]["status"], "queued")
        self.assertTrue(runs[1]["task_id"])
        self.assertEqual(self.call("/api/automations/" + automation["id"] + "/runs")[1][0]["attempt"], 2)

    def test_scheduled_task_and_run_record_survive_worker_recovery(self):
        future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="seconds")
        automation = self.call("/api/automations", "POST", {"title": "Restart-safe note", "prompt": "Prepare a short status note", "task_type": "general", "schedule_type": "once", "timezone": "Asia/Dhaka", "run_at": future})[1]
        due = (datetime.fromisoformat(automation["next_run_at"]) + timedelta(seconds=1)).isoformat(timespec="seconds")
        self.assertEqual(workspace.dispatch_due(app.connect, lambda: due), 1)
        with app.connect() as db:
            run = db.execute("SELECT * FROM automation_runs WHERE automation_id=?", (automation["id"],)).fetchone()
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (run["task_id"],))
        self.assertEqual(app.recover_jobs(), 1)
        with app.connect() as db:
            recovered = db.execute("SELECT status,automation_run_id FROM tasks WHERE id=?", (run["task_id"],)).fetchone()
            run_after = db.execute("SELECT status,task_id,attempt FROM automation_runs WHERE id=?", (run["id"],)).fetchone()
        self.assertEqual(recovered["status"], "queued")
        self.assertEqual(recovered["automation_run_id"], run["id"])
        self.assertEqual((run_after["status"], run_after["task_id"], run_after["attempt"]), ("queued", run["task_id"], 1))
        self.assertEqual(workspace.dispatch_due(app.connect, lambda: due), 0)
        with app.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM automation_runs WHERE automation_id=?", (automation["id"],)).fetchone()[0], 1)

    def test_saved_workflow_executes_through_existing_worker_with_conditional_skip(self):
        custom = self.create_employee()
        workflow = self.call("/api/workflows", "POST", {"title": "Editorial gate", "description": "Run existing task pipeline", "steps": [
            {"id": "check", "title": "Review source notes", "prompt": "Review the supplied notes", "employee_id": "pm", "depends_on": []},
            {"id": "rewrite", "title": "Prepare a concise revision", "prompt": "Revise based on review", "employee_id": custom["id"], "depends_on": ["check"], "condition": {"run_if_dependency_status": "completed"}}
        ]})[1]
        run = self.call(f"/api/workflows/{workflow['id']}/run", "POST", {})[1]
        with app.connect() as db:
            parent = db.execute("SELECT * FROM tasks WHERE id=?", (run["task_id"],)).fetchone()
        app.create_workflow(parent)
        with app.connect() as db:
            children = db.execute("SELECT * FROM tasks WHERE parent_id=? ORDER BY sequence", (run["task_id"],)).fetchall()
            db.execute("UPDATE tasks SET status='failed',error='test branch' WHERE id=?", (children[0]["id"],))
        app.coordinate_workflows()
        with app.connect() as db:
            child = db.execute("SELECT status,result FROM tasks WHERE id=?", (children[1]["id"],)).fetchone()
        self.assertEqual(child["status"], "skipped")
        self.assertIn("condition", child["result"].lower())
        self.assertTrue(self.call(f"/api/workflows/{workflow['id']}")[1]["runs"])
        self.error("/api/workflows", "POST", {"title": "Cycle", "steps": [
            {"id": "a", "title": "A", "prompt": "A", "employee_id": "pm", "depends_on": ["b"]},
            {"id": "b", "title": "B", "prompt": "B", "employee_id": "pm", "depends_on": ["a"]}
        ]}, 400)

    def test_monitoring_reports_actual_state_and_meeting_media_boundary(self):
        self.error("/api/meetings/media", "POST", {"prompt": "This must not enqueue a task"}, 404)
        media = self.call("/api/meetings/media")[1]
        self.assertEqual(media["status"], "unconfigured")
        self.assertFalse(media["audio_video_available"])
        monitor = self.call("/api/system/monitor")[1]
        self.assertEqual(monitor["database"], "healthy")
        self.assertIn(monitor["worker"], {"healthy", "offline"})
        self.assertIn("api_errors", monitor)


if __name__ == "__main__":
    unittest.main()
