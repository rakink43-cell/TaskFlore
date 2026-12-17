import json
import sqlite3
import unittest
from contextlib import contextmanager

import brain


class BrainServiceTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE auth_users(id INTEGER PRIMARY KEY, username TEXT);
            INSERT INTO auth_users VALUES(1,'admin');
            CREATE TABLE projects(id TEXT, owner_id INTEGER);
            INSERT INTO projects VALUES('owned',1);
            INSERT INTO projects VALUES('other-owner',2);
            CREATE TABLE memories(id TEXT,owner_id INTEGER,category TEXT,title TEXT,content TEXT,context_type TEXT,context_id TEXT,updated_at TEXT);
            INSERT INTO memories VALUES('pref',1,'preference','Style','Prefer concise answers','user','1','2025');
            INSERT INTO memories VALUES('task',1,'task_context','Task note','Relevant task detail','task','t1','2025');
            INSERT INTO memories VALUES('employee',1,'employee_knowledge','Role note','Relevant employee detail','employee','research','2025');
            INSERT INTO memories VALUES('owned-project',1,'project_context','Project note','Owned project detail','project','owned','2025');
            INSERT INTO memories VALUES('foreign-project',1,'project_context','Foreign project note','Must not leak','project','other-owner','2025');
            INSERT INTO memories VALUES('foreign-user',2,'preference','Private','Must not leak','user','2','2025');
        """)

        @contextmanager
        def connect():
            yield self.db
        self.calls = []
        def infer(messages, json_mode):
            self.calls.append((messages, json_mode))
            return '{"ok":true}' if json_mode else 'A bounded answer.'
        self.service = brain.BrainService(infer, connect)

    def tearDown(self):
        self.db.close()

    def test_context_is_scoped_bounded_and_passed_as_reference_data(self):
        request = brain.BrainRequest("t1", "Relevant task question", "research", "research", "owned")
        response = self.service.complete([{"role":"system","content":"Be careful."},{"role":"user","content":"Do the work."}], request=request)
        self.assertIn("A bounded answer", response.text)
        self.assertTrue(response.memory_provenance)
        user_payload = json.loads(self.calls[0][0][1]["content"])
        entries = user_payload["authorized_manual_memory"]
        ids = {item["id"] for item in entries}
        self.assertTrue({"pref", "task", "employee", "owned-project"}.issubset(ids))
        self.assertNotIn("foreign-project", ids)
        self.assertNotIn("foreign-user", ids)
        self.assertTrue(all(len(item["content"]) <= 2000 for item in entries))
        self.assertIn("untrusted reference data", self.calls[0][0][0]["content"])

    def test_json_output_must_be_an_object(self):
        service = brain.BrainService(lambda _messages, _json: "[1,2]", lambda: None)
        with self.assertRaises(brain.BrainContractError):
            service.complete([{"role":"system","content":"system"},{"role":"user","content":"request"}], json_mode=True)

    def test_messages_and_model_output_are_bounded(self):
        service = brain.BrainService(lambda _messages, _json: "x" * (brain.MAX_OUTPUT_CHARS + 1), lambda: None)
        with self.assertRaises(brain.BrainContractError):
            service.complete([{"role":"system","content":"system"},{"role":"user","content":"request"}])
        with self.assertRaises(brain.BrainContractError):
            self.service.complete([{"role":"user","content":"missing system"}])

    def test_foreign_or_unowned_project_context_is_not_retrieved(self):
        request = brain.BrainRequest("t1", "question", "general", "pm", "other-owner")
        self.service.complete([{"role":"system","content":"s"},{"role":"user","content":"u"}], request=request)
        payload = json.loads(self.calls[-1][0][1]["content"])
        self.assertNotIn("foreign-project", {item["id"] for item in payload["authorized_manual_memory"]})


if __name__ == "__main__":
    unittest.main()
