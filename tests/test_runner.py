import os
import tempfile
import unittest
from pathlib import Path

os.environ["AI_MANAGER_DATA"] = tempfile.mkdtemp(prefix="ai-runner-test-")

import db
import runner


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name)
        self.old_data = db.DATA_DIR
        self.old_db_path = db.DB_PATH
        db.DATA_DIR = self.work / "data"
        db.DB_PATH = db.DATA_DIR / "tasks.sqlite3"
        db.init()
        self.bin = self.work / "bin"
        self.bin.mkdir()
        codex = self.bin / "codex"
        codex.write_text("#!/usr/bin/env python3\nimport json,sys\nsys.stdin.read()\n"
            "print(json.dumps({'type':'thread.started','thread_id':'thread-test'}))\n"
            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'Verified result'}}))\n"
            "print(json.dumps({'type':'turn.completed'}))\n")
        codex.chmod(0o755)
        agy = self.bin / "agy"
        agy.write_text("#!/usr/bin/env python3\nimport json,sys\nsys.stdin.read()\n"
            "print(json.dumps({'event':'init','conversation_id':'agy-test'}))\n"
            "print(json.dumps({'event':'result','result':{'conversation_id':'agy-test','status':'SUCCESS','response':'Agy evidence'}}))\n")
        agy.chmod(0o755)
        self.old_path = os.environ["PATH"]
        os.environ["PATH"] = str(self.bin) + os.pathsep + self.old_path

    def tearDown(self):
        os.environ["PATH"] = self.old_path
        db.DATA_DIR = self.old_data
        db.DB_PATH = self.old_db_path
        self.temp.cleanup()

    def test_codex_turn_persists_result_and_thread(self):
        task = db.create_task("Test", "Inspect", "vps", "codex", str(self.work), backup=False)
        db.claim("vps", f"runner:{task['id']}")
        runner.execute(task["id"])
        result = db.one("SELECT * FROM tasks WHERE id=?", (task["id"],))
        self.assertEqual(result["status"], "delivered")
        self.assertEqual(result["thread_codex"], "thread-test")
        self.assertIn("Verified result", result["output"])

    def test_dual_discussion_reaches_both_agents_and_persists_phases(self):
        task = db.create_task("Discuss", "Compare", "vps", "both", str(self.work), discussion=True, backup=False)
        db.claim("vps", f"runner:{task['id']}")
        runner.execute(task["id"])
        result = db.one("SELECT * FROM tasks WHERE id=?", (task["id"],))
        self.assertEqual(result["status"], "delivered")
        self.assertEqual(result["phase"], "done")
        self.assertEqual(result["thread_agy"], "agy-test")
        self.assertIn("Antigravity response", result["output"])
        self.assertIn("Codex response", result["output"])


if __name__ == "__main__":
    unittest.main()
