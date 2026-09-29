import os
import tempfile
import unittest
from pathlib import Path

os.environ["AI_MANAGER_DATA"] = tempfile.mkdtemp(prefix="ai-manager-test-")
os.environ["JWT_SECRET_KEY"] = "test-only-secret"

import db
import scheduler
from jose import jwt
from fastapi.testclient import TestClient
from server import app


class TaskStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data = db.DATA_DIR
        self.old_db_path = db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / "tasks.sqlite3"
        db.init()
        self.client = TestClient(app)
        token = jwt.encode({"sub": "1", "username": "yh"}, os.environ["JWT_SECRET_KEY"], algorithm="HS256")
        self.client.cookies.set("ai_session", token)

    def tearDown(self):
        db.DATA_DIR = self.old_data
        db.DB_PATH = self.old_db_path
        self.temp.cleanup()

    def test_owner_only_and_cli_device_flow(self):
        outsider = jwt.encode({"sub": "3", "username": "yy"}, os.environ["JWT_SECRET_KEY"], algorithm="HS256")
        outsider_client = TestClient(app)
        outsider_client.cookies.set("ai_session", outsider)
        self.assertEqual(outsider_client.get("/ai/api/me").status_code, 401)
        started = self.client.post("/ai/api/device/start", json={}).json()
        code, token = started["code"], started["token"]
        self.assertFalse(self.client.post(f"/ai/api/device/{code}/status", json={"token": token}).json()["approved"])
        self.assertEqual(self.client.post(f"/ai/api/device/{code}/approve", json={}).status_code, 200)
        self.assertTrue(self.client.post(f"/ai/api/device/{code}/status", json={"token": token}).json()["approved"])
        other = TestClient(app)
        self.assertEqual(other.get("/ai/api/me", headers={"Authorization": f"Bearer {token}"}).status_code, 200)

    def test_claim_version_and_completion(self):
        with tempfile.TemporaryDirectory() as cwd:
            task = self.client.post("/ai/api/tasks", json={"title": "T", "prompt": "Do T", "machine": "vps",
                "provider": "codex", "cwd": cwd, "backup": False}).json()
            self.assertEqual(task["status"], "queued")
            claimed = db.claim("vps", f"runner:{task['id']}")
            self.assertEqual(claimed["status"], "running")
            self.assertIsNone(db.claim("vps", "second"))
            with self.assertRaises(ValueError):
                db.update(task["id"], task["version"], status="delivered")
            self.assertTrue(db.heartbeat(task["id"], f"runner:{task['id']}"))
            db.finish(task["id"], f"runner:{task['id']}", "delivered", "Result")
            self.assertEqual(self.client.get(f"/ai/api/tasks/{task['id']}").json()["output"], "Result")

    def test_waiting_quota_is_due_only_after_reset(self):
        t = db.create_task("Quota", "Wait", "vps", "codex", "/tmp", backup=False)
        claimed = db.claim("vps", f"runner:{t['id']}")
        db.finish(t["id"], f"runner:{t['id']}", "waiting_quota", resume_at=db.now() + 1000)
        self.assertIsNone(db.claim("vps", "other"))
        latest = db.one("SELECT * FROM tasks WHERE id=?", (t["id"],))
        db.update(t["id"], latest["version"], resume_at=db.now() - 1)
        self.assertEqual(db.claim("vps", "other")["id"], t["id"])

    def test_expired_runner_lease_requeues_without_duplicating_active_unit(self):
        from unittest.mock import patch
        t = db.create_task("Restart", "Continue", "vps", "codex", "/tmp", backup=False)
        db.claim("vps", f"runner:{t['id']}")
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET lease_until=? WHERE id=?", (db.now() - 1, t["id"]))
        with patch.object(scheduler, "unit_active", return_value=True):
            scheduler.reconcile()
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (t["id"],))["status"], "running")
        with patch.object(scheduler, "unit_active", return_value=False):
            scheduler.reconcile()
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (t["id"],))["status"], "queued")

    def test_failed_final_upload_retries_without_rerunning_work(self):
        t = db.create_task("Upload", "Work", "vps", "codex", "/tmp", backup=True)
        db.claim("vps", f"runner:{t['id']}")
        db.finish(t["id"], f"runner:{t['id']}", "upload_pending", "Completed work",
                  resume_at=db.now() + 1000, phase="backup_after")
        self.assertIsNone(db.claim("vps", "another"))
        latest = db.one("SELECT * FROM tasks WHERE id=?", (t["id"],))
        db.update(t["id"], latest["version"], resume_at=db.now() - 1)
        retry = db.claim("vps", f"runner:{t['id']}")
        self.assertEqual(retry["phase"], "backup_after")
        self.assertEqual(retry["output"], "Completed work")


if __name__ == "__main__":
    unittest.main()
