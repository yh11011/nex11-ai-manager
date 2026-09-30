import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["AI_MANAGER_DATA"] = tempfile.mkdtemp(prefix="ai-runner-test-")

import db
import runner
import agent


class RunnerTests(unittest.TestCase):
    def test_plan_only_cli_never_bypasses_sandbox_new_or_resumed(self):
        for thread in (None, 'existing-thread'):
            command = runner.cli_command('codex', str(self.work), thread, plan_only=True)
            self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', command)
            self.assertIn('sandbox_mode="read-only"', command)
            self.assertIn('approval_policy="never"', command)

    def test_progress_ignores_tools_and_deduplicates_milestones(self):
        messages = []
        reporter = runner.TaskProgress(messages.append)
        reporter.consume({"type": "item.started", "item": {
            "type": "command_execution", "command": "secret"}}, "codex")
        text = "[進度:計畫] 確認範圍\n[進度:實作] 完成設定頁\n[進度:驗證] 測試失敗，修正中"
        item = {"type": "item.completed", "item": {"type": "agent_message", "text": text}}
        reporter.consume(item, "codex")
        reporter.consume(item, "codex")
        self.assertEqual(messages, ["計畫：確認範圍", "實作：完成設定頁", "驗證：測試失敗，修正中"])
        reporter.report("[進度:實作] 修復驗證問題")
        self.assertEqual(messages[-1], "實作：修復驗證問題")
        self.assertEqual(runner.clean_output(text + "\n\n最終成果"), "最終成果")

    def test_agy_progress_from_assistant_and_result(self):
        messages = []
        reporter = runner.TaskProgress(messages.append)
        text = "[進度:驗證] 回歸測試通過"
        reporter.consume({"event": "assistant", "message": {"content": [
            {"type": "text", "text": text}]}}, "agy")
        reporter.consume({"event": "result", "result": {"response": text}}, "agy")
        reporter.consume({"event": "tool", "message": {"content": "[進度:部署] 不應顯示"}}, "agy")
        self.assertEqual(messages, ["驗證：回歸測試通過"])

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
            "print(json.dumps({'type':'item.started','item':{'type':'command_execution','command':'echo secret'}}))\n"
            "print(json.dumps({'type':'item.completed','item':{'type':'command_execution','status':'completed'}}))\n"
            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'[進度:計畫] Inspect scope\\n[進度:驗證] Tests passed\\nVerified result'}}))\n"
            "print(json.dumps({'type':'turn.completed'}))\n")
        codex.chmod(0o755)
        agy = self.bin / "agy"
        agy.write_text("#!/usr/bin/env python3\nimport json,sys\nsys.stdin.read()\n"
            "print(json.dumps({'event':'init','conversation_id':'agy-test'}))\n"
            "print(json.dumps({'event':'result','result':{'conversation_id':'agy-test','status':'SUCCESS','response':'[進度:計畫] Inspect scope\\nAgy evidence'}}))\n")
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
        progress = db.many("SELECT message FROM events WHERE task_id=? AND kind='progress'", (task["id"],))
        self.assertEqual([item["message"] for item in progress], ["計畫：Inspect scope", "驗證：Tests passed"])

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

    def test_project_planning_discussion_never_requests_execution(self):
        task = db.create_task("Plan", "Investigate", "vps", "both", str(self.work),
                              discussion=True, backup=False, plan_only=True)
        db.claim("vps", f"runner:{task['id']}")
        prompts = []

        def fake_ai(task_id, provider, prompt, cwd, thread_id=None):
            prompts.append(prompt)
            return "Plan result", f"{provider}-thread"

        with mock.patch.object(runner, "run_ai", side_effect=fake_ai):
            runner.execute(task["id"])
        self.assertEqual(len(prompts), 5)
        self.assertTrue(all("Do not modify files or perform external write operations" in prompt for prompt in prompts))
        self.assertIn("Produce the final feasible plan only", prompts[-1])
        self.assertNotIn("Then execute the task", prompts[-1])
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (task["id"],))["status"], "delivered")

    def test_selected_settings_reach_cli_for_new_and_resumed_turns(self):
        task = db.create_task("Configured", "Inspect", "vps", "codex", str(self.work),
                              backup=False, codex_model="gpt-6-sol", codex_effort="high")
        db.claim("vps", f"runner:{task['id']}")
        with mock.patch.object(runner, "cli_command", wraps=runner.cli_command) as command:
            runner.execute(task["id"])
        command.assert_called_with("codex", str(self.work), None, "gpt-6-sol", "high", plan_only=False)
        new_command = runner.cli_command("codex", str(self.work), None, "gpt-6-sol", "high")
        resumed = runner.cli_command("codex", str(self.work), "thread-test", "gpt-6-sol", "high")
        for args in (new_command, resumed):
            self.assertEqual(args[args.index("--model") + 1], "gpt-6-sol")
            self.assertEqual(args[args.index("--config") + 1], 'model_reasoning_effort="high"')
        self.assertIn("thread-test", resumed)
        agy = runner.cli_command("agy", str(self.work), "agy-test", "gemini-3.8-flash-high", "low")
        self.assertEqual(agy[agy.index("--model") + 1], "gemini-3.8-flash-high")
        self.assertEqual(agy[agy.index("--effort") + 1], "low")
        self.assertEqual(agy[agy.index("--conversation") + 1], "agy-test")

    def test_windows_agent_passes_selected_antigravity_settings(self):
        task = db.create_task("Windows", "Inspect", "windows", "agy", str(self.work),
                              backup=False, agy_model="gemini-3.8-flash-high", agy_effort="low")
        with mock.patch.object(agent, "api", return_value={"status": "running"}), \
             mock.patch.object(agent, "event") as events, mock.patch.object(agent, "progress"), \
             mock.patch.object(agent, "cli_command", wraps=runner.cli_command) as command:
            result, thread = agent.run_one(task, "agy", "Inspect")
        command.assert_called_with("agy", str(self.work), None, "gemini-3.8-flash-high", "low", plan_only=False)
        self.assertEqual((result, thread), ("Agy evidence", "agy-test"))
        events.assert_any_call(task["id"], "progress", "計畫：Inspect scope")


if __name__ == "__main__":
    unittest.main()
