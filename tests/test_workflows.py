import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db
import workflows
import server
from fastapi.testclient import TestClient


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data, self.old_path = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / "tasks.sqlite3"
        db.init()
        self.simple = db.save_ai_preset("Simple", "codex", "vps",
                                        codex_model="gpt-6-sol", backup=False)
        self.difficult = db.save_ai_preset("Difficult", "agy", "vps",
                                           agy_model="gemini-test", backup=False)

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old_data, self.old_path
        self.temp.cleanup()

    def deliver(self, task, output):
        claimed = db.claim("vps", "test")
        self.assertEqual(claimed["id"], task["id"])
        db.finish(task["id"], "test", "delivered", output)

    def test_project_stops_for_direction_then_routes_and_reviews(self):
        p = workflows.create_project("Stock", "Study a stock workflow")
        self.assertEqual(p["status"], "draft")
        self.assertIsNone(db.claim("vps", "test"))
        p = workflows.publish_project(p["id"], "vps", self.temp.name,
                                      self.simple["id"], self.difficult["id"])
        research = p["jobs"][-1]
        self.assertEqual((research["role"], research["plan_only"]), ("research", 1))
        self.deliver(research, "Research with sources")
        workflows.advance_projects()
        p = workflows.project(p["id"])
        planning = p["jobs"][-1]
        self.assertEqual((planning["provider"], planning["plan_only"]), ("both", 1))
        self.deliver(planning, "Agreed plan")
        workflows.advance_projects()
        p = workflows.project(p["id"])
        self.assertEqual(p["status"], "awaiting_direction")
        self.assertIsNone(db.claim("vps", "test"))
        workflows.approve_direction(p["id"])
        breakdown = workflows.project(p["id"])["jobs"][-1]
        self.deliver(breakdown, '{"steps":[{"description":"Small fix","difficulty":"simple"},'
                    '{"description":"Hard work","difficulty":"difficult"}]}')
        workflows.advance_projects()
        p = workflows.project(p["id"])
        first = p["jobs"][-1]
        self.assertEqual((first["role"], first["provider"], first["codex_model"]),
                         ("work", "codex", "gpt-6-sol"))
        self.deliver(first, "Small done")
        workflows.advance_projects()
        second = workflows.project(p["id"])["jobs"][-1]
        self.assertEqual((second["role"], second["provider"], second["agy_model"]),
                         ("work", "agy", "gemini-test"))
        self.deliver(second, "Hard done")
        workflows.advance_projects()
        review = workflows.project(p["id"])["jobs"][-1]
        self.assertEqual((review["role"], review["provider"], review["plan_only"]),
                         ("review", "codex", 1))
        self.deliver(review, '{"pass":false,"issues":["Fix tests"]}')
        workflows.advance_projects()
        fix = workflows.project(p["id"])["jobs"][-1]
        self.assertEqual(fix["role"], "fix")
        self.deliver(fix, "Fixed")
        workflows.advance_projects()
        review = workflows.project(p["id"])["jobs"][-1]
        self.deliver(review, '{"pass":true,"issues":[]}')
        workflows.advance_projects()
        self.assertEqual(workflows.project(p["id"])["status"], "complete")

    def test_schedule_skips_missed_tick_and_avoids_overlap(self):
        with mock.patch.object(db, "now", return_value=1000000):
            s = workflows.create_schedule("Daily", "Do work", "* * * * *", "UTC", self.simple["id"], self.temp.name)
        with db.connect() as conn:
            conn.execute("UPDATE schedules SET next_at=? WHERE id=?", (1000000 - 120, s["id"]))
        with mock.patch.object(db, "now", return_value=1000000):
            workflows.tick_schedules()
        self.assertEqual(db.many("SELECT * FROM schedule_runs"), [])
        with db.connect() as conn:
            conn.execute("UPDATE schedules SET next_at=? WHERE id=?", (1000000, s["id"]))
        with mock.patch.object(db, "now", return_value=1000000):
            workflows.tick_schedules()
        self.assertEqual(len(db.many("SELECT * FROM schedule_runs")), 1)
        self.assertEqual(db.one("SELECT cwd FROM tasks WHERE id=(SELECT task_id FROM schedule_runs LIMIT 1)")["cwd"],
                         self.temp.name)
        with db.connect() as conn:
            conn.execute("UPDATE schedules SET next_at=? WHERE id=?", (1000000 + 60, s["id"]))
        with mock.patch.object(db, "now", return_value=1000000 + 60):
            workflows.tick_schedules()
        self.assertEqual(len(db.many("SELECT * FROM schedule_runs")), 1)

    def test_review_cap_requires_owner_resolution(self):
        p = workflows.create_project("Review", "idea")
        p = workflows.publish_project(p["id"], "vps", self.temp.name,
                                      self.simple["id"], self.difficult["id"])
        research = p["jobs"][-1]
        db.update(research["id"], research["version"], status="canceled")
        with db.connect() as conn:
            conn.execute("UPDATE projects SET status='reviewing',review_round=2 WHERE id=?", (p["id"],))
        p = workflows.project(p["id"])
        review = workflows._job(p, "review", "Review", self.difficult["id"], plan_only=True)
        self.deliver(review, '{"pass":false,"issues":["Still broken"]}')
        workflows.advance_projects()
        self.assertEqual(workflows.project(p["id"])["status"], "needs_attention")
        workflows.resolve_project(p["id"], "fix", "Fix the remaining problem")
        self.assertEqual(workflows.project(p["id"])["jobs"][-1]["role"], "fix")

    def test_project_and_schedule_api_require_owner(self):
        client = TestClient(server.app)
        self.assertEqual(client.get("/ai/api/projects").status_code, 401)
        with db.connect() as conn:
            conn.execute("INSERT INTO cli_tokens(token_hash,created_at) VALUES(?,?)",
                         (server.digest("test-token"), db.now()))
        client.headers["Authorization"] = "Bearer test-token"
        draft = client.post("/ai/api/projects", json={"title": "Idea", "idea": "Investigate"})
        self.assertEqual(draft.status_code, 200)
        self.assertEqual(draft.json()["status"], "draft")
        project_id = draft.json()["id"]
        published = client.post(f"/ai/api/projects/{project_id}/publish", json={
            "machine": "vps", "cwd": self.temp.name,
            "simple_preset_id": self.simple["id"], "difficult_preset_id": self.difficult["id"]})
        self.assertEqual(published.status_code, 200)
        self.assertEqual(client.post(f"/ai/api/projects/{project_id}/approve-direction").status_code, 409)
        schedule = client.post("/ai/api/schedules", json={
            "title": "Daily", "prompt": "Report", "cron": "0 9 * * *", "timezone": "Asia/Taipei",
            "preset_id": self.simple["id"], "cwd": self.temp.name})
        self.assertEqual(schedule.status_code, 200)
        self.assertEqual(client.delete(f"/ai/api/presets/{self.simple['id']}").status_code, 409)
        self.assertEqual(client.get(f"/ai/api/schedules/{schedule.json()['id']}/runs").json(), [])


if __name__ == "__main__":
    unittest.main()
