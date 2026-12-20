"""End-to-end tests for multi-step plans, decoupled Antigravity ACP, universal MCP, Web Push, and PWA."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient


SAMPLE_AGY_MODELS_STDOUT = """Fetching available models...
gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)
gemini-4-neon-medium\tGemini 4 Neon (Medium)
gemini-4-carbon-low\tGemini 4 Carbon (Low)
gemini-pro-orchestrator-neon\tOrchestrator (Neon)
claude-opus-5-5-high\tClaude Opus 5.5 (High)
claude-sonnet-5-5-medium\tClaude Sonnet 5.5 (Medium)
"""


FAKE_ACP_SCRIPT = """#!/usr/bin/env python3
import json, sys

def send(obj):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **obj}) + "\\n")
    sys.stdout.flush()

session_id = "acp-sess-1"
config_options = [
    {"id": "mode", "currentValue": "default", "options": [{"value": "default"}, {"value": "plan"}]},
    {"id": "model", "currentValue": "gemini-4-neon-medium", "options": [
        {"value": "gemini-4-neon-medium"},
        {"value": "gemini-4-carbon-low"},
        {"value": "gemini-4-neon-xhigh"},
        {"value": "claude-opus-5-5-high"},
    ]},
    {"id": "thought_level", "currentValue": "medium", "options": [
        {"value": "low"}, {"value": "medium"}, {"value": "high"}, {"value": "xhigh"}
    ]},
]
for line in sys.stdin:
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        send({"id": mid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})
    elif method in ("session/new", "session/load"):
        sid = msg.get("params", {}).get("sessionId") or session_id
        send({"id": mid, "result": {"sessionId": sid, "configOptions": config_options}})
    elif method == "session/set_config_option":
        cid = msg["params"]["configId"]
        val = msg["params"]["value"]
        for opt in config_options:
            if opt["id"] == cid:
                opt["currentValue"] = val
        send({"id": mid, "result": {"configOptions": config_options}})
    elif method == "session/prompt":
        sid = msg["params"]["sessionId"]
        prompt_text = msg["params"]["prompt"][0]["text"]
        if "NEED_PERM" in prompt_text:
            send({"id": 9001, "method": "session/request_permission", "params": {
                "sessionId": sid,
                "toolCall": {"title": "Run shell command", "kind": "bash"},
                "options": [{"optionId": "allow_once", "name": "允許一次"}],
            }})
            ans = json.loads(sys.stdin.readline())
            assert ans["id"] == 9001 and ans["result"]["outcome"]["optionId"] == "allow_once"
        if "NEED_FORM" in prompt_text:
            send({"id": 9002, "method": "elicitation/create", "params": {
                "sessionId": sid,
                "mode": "form",
                "message": "Select target",
                "requestedSchema": {
                    "type": "object",
                    "properties": {"env": {"type": "string", "enum": ["staging", "prod"]}},
                    "required": ["env"],
                },
            }})
            ans = json.loads(sys.stdin.readline())
            assert ans["id"] == 9002 and ans["result"]["action"] == "accept"
            chosen = ans["result"]["content"]["env"]
            send({"method": "session/update", "params": {"sessionId": sid, "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": f"Chosen={chosen}; "}
            }}})
        send({"method": "session/update", "params": {"sessionId": sid, "update": {
            "sessionUpdate": "tool_call", "title": "Inspect workspace", "status": "completed"
        }}})
        send({"method": "session/update", "params": {"sessionId": sid, "update": {
            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "ACP step done."}
        }}})
        send({"id": mid, "result": {"stopReason": "end_turn"}})
"""


class PlansAcpMcpPwaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.work_dir = self.root / "workspace"
        self.work_dir.mkdir()
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()

        self._orig_env = {k: os.environ.get(k) for k in ("AI_MANAGER_DATA", "AI_MANAGER_PROJECT_ROOT", "JWT_SECRET_KEY")}
        os.environ["AI_MANAGER_DATA"] = str(self.data_dir)
        os.environ["AI_MANAGER_PROJECT_ROOT"] = str(self.root)
        os.environ["JWT_SECRET_KEY"] = "test-secret-key"

        import db
        import model_capabilities
        import plans
        import server
        import web_push

        self.db = db
        self.mc = model_capabilities
        self.plans = plans
        self.server = server
        self.web_push = web_push

        self._orig_data_dir = db.DATA_DIR
        self._orig_db_path = db.DB_PATH
        db.DATA_DIR = self.data_dir
        db.DB_PATH = self.data_dir / "tasks.sqlite3"
        db.init()

        # Seed verified Antigravity models into cache so tests never call real `agy models`.
        self.seeded_models = [
            {"id": "gemini-4-carbon-low", "name": "Gemini 4 Carbon (Low)", "efforts": ["low"], "default_effort": "low"},
            {"id": "gemini-4-neon-medium", "name": "Gemini 4 Neon (Medium)", "efforts": ["medium"], "default_effort": "medium"},
            {"id": "gemini-4-neon-xhigh", "name": "Gemini 4 Neon (XHigh)", "efforts": ["xhigh"], "default_effort": "xhigh"},
            {"id": "claude-opus-5-5-high", "name": "Claude Opus 5.5 (High)", "efforts": ["high"], "default_effort": "high"},
            {"id": "gemini-pro-orchestrator-neon", "name": "Orchestrator (Neon)", "efforts": ["low", "medium", "high", "xhigh"], "default_effort": "medium"},
        ]
        db.save_model_capabilities("vps", "agy", self.seeded_models)

        self.cli_token = "test-cli-token-value"
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO cli_tokens(token_hash,created_at,revoked) VALUES(?,?,0)",
                (server.digest(self.cli_token), db.now()),
            )
        self.headers = {"Authorization": f"Bearer {self.cli_token}"}
        self.client = TestClient(server.app)

    def tearDown(self):
        self.db.DATA_DIR = self._orig_data_dir
        self.db.DB_PATH = self._orig_db_path
        for key, value in self._orig_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_agy_model_catalog_parses_xhigh_claude_and_orchestrator(self):
        fake = mock.Mock(returncode=0, stdout=SAMPLE_AGY_MODELS_STDOUT)
        with mock.patch.object(self.mc.subprocess, "run", return_value=fake):
            parsed = self.mc.probe_models("agy")
        by_id = {m["id"]: m for m in parsed}
        self.assertEqual(by_id["gemini-4-neon-xhigh"]["efforts"], ["xhigh"])
        self.assertEqual(by_id["claude-opus-5-5-high"]["efforts"], ["high"])
        self.assertEqual(by_id["claude-sonnet-5-5-medium"]["efforts"], ["medium"])
        self.assertIn("xhigh", by_id["gemini-pro-orchestrator-neon"]["efforts"])

    def test_plan_without_cwd_gets_isolated_scratch_workspace(self):
        plan = self.plans.create_plan(
            title="無目錄計畫", goal="不指定工作目錄",
            cwd="",
            steps=[{"title": "步驟", "instruction": "做事", "model": "gemini-4-neon-medium"}],
        )
        self.assertTrue(plan["cwd"].startswith(str(self.db.DATA_DIR.resolve() / "plan-workspaces")))
        self.assertEqual(self.db.workspace_path(plan["cwd"]), plan["cwd"])
        self.assertEqual(plan["steps"][0]["status"], "running")
        with self.assertRaises(ValueError):
            self.plans.create_plan(title="x", goal="y", cwd="", default_machine="win",
                                   steps=[{"title": "s", "instruction": "i", "model": "gemini-4-neon-medium"}])

    def test_multi_step_plan_auto_handoff_append_retry_and_cancel(self):
        with mock.patch.object(self.web_push, "notify_all") as mock_push:
            plan = self.plans.create_plan(
                title="重構驗證模組",
                goal="先分析現況再實作修正",
                cwd=str(self.work_dir),
                steps=[
                    {"title": "盤點現況", "instruction": "檢查現有檔案", "model": "gemini-4-carbon-low", "mode": "plan", "difficulty": "simple"},
                    {"title": "實作修正", "instruction": "套用修正並測試", "model": "gemini-4-neon-xhigh", "mode": "execute", "difficulty": "complex"},
                ],
            )
            self.assertEqual(plan["status"], "running")
            step1, step2 = plan["steps"]
            self.assertEqual(step1["status"], "running")
            self.assertEqual(step2["status"], "queued")
            self.assertIsNotNone(step1["task_id"])

            # Complete step 1 backing task -> scheduler advance_plans hands off to step 2 automatically
            t1 = self.db.one("SELECT * FROM tasks WHERE id=?", (step1["task_id"],))
            self.db.update(t1["id"], t1["version"], status="delivered", output="步驟一結論：找到兩個設定檔", thread_agy="sess-step1")
            self.plans.advance_plans()

            updated = self.plans.get_plan(plan["id"])
            self.assertEqual(updated["steps"][0]["status"], "completed")
            self.assertIn("找到兩個設定檔", updated["steps"][0]["handoff_summary"])
            self.assertEqual(updated["steps"][1]["status"], "running")
            t2 = self.db.one("SELECT * FROM tasks WHERE id=?", (updated["steps"][1]["task_id"],))
            self.assertIn("找到兩個設定檔", t2["prompt"])
            self.assertEqual(t2["agy_model"], "gemini-4-neon-xhigh")

            # Simulate step 2 failure -> plan fails & notifies -> retry with different model -> succeeds
            self.db.update(t2["id"], t2["version"], status="failed", error="quota hiccup")
            self.plans.advance_plans()
            failed = self.plans.get_plan(plan["id"])
            self.assertEqual(failed["status"], "failed")
            self.assertTrue(mock_push.called)

            retried = self.plans.retry_step(plan["id"], updated["steps"][1]["id"], model="claude-opus-5-5-high", instruction_patch="改用保守策略")
            self.assertEqual(retried["status"], "running")
            self.assertEqual(retried["steps"][1]["model"], "claude-opus-5-5-high")
            t2_retry = self.db.one("SELECT * FROM tasks WHERE id=?", (retried["steps"][1]["task_id"],))
            self.assertIn("改用保守策略", t2_retry["prompt"])

            self.db.update(t2_retry["id"], t2_retry["version"], status="delivered", output="修正完成並通過測試", thread_agy="sess-step2")
            self.plans.advance_plans()
            done = self.plans.get_plan(plan["id"])
            self.assertEqual(done["status"], "completed")

            # Dynamically append step 3 after completion -> resumes automatically
            appended = self.plans.append_steps(plan["id"], [
                {"title": "補齊文件", "instruction": "更新 README", "model": "gemini-4-carbon-low", "difficulty": "simple"}
            ])
            self.assertEqual(appended["status"], "running")
            self.assertEqual(len(appended["steps"]), 3)
            self.assertEqual(appended["steps"][2]["status"], "running")

            # Cancel plan
            canceled = self.plans.cancel_plan(plan["id"])
            self.assertEqual(canceled["status"], "canceled")
            self.assertEqual(canceled["steps"][2]["status"], "canceled")

    def test_decoupled_antigravity_acp_permission_and_form_interaction(self):
        import antigravity

        fake_agy = self.bin_dir / "agy"
        fake_agy.write_text(FAKE_ACP_SCRIPT, encoding="utf-8")
        fake_agy.chmod(0o755)

        plan = self.plans.create_plan(
            title="ACP 互動實測",
            goal="驗證權限請求與提問表單",
            cwd=str(self.work_dir),
            steps=[{"title": "互動步驟", "instruction": "NEED_PERM NEED_FORM", "model": "gemini-4-neon-medium"}],
        )
        task_id = plan["steps"][0]["task_id"]
        task = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        self.db.update(task_id, task["version"], status="running", lease_owner=f"runner:{task_id}", lease_until=self.db.now() + 60)

        # Background thread answers both ACP requests via HTTP API as soon as they appear
        stop_event = threading.Event()
        def responder():
            answered = set()
            deadline = time.time() + 10
            while not stop_event.is_set() and time.time() < deadline and len(answered) < 2:
                for req in self.db.pending_acp_requests(task_id):
                    if req["id"] in answered:
                        continue
                    if req["method"] == "session/request_permission":
                        r = self.client.post(f"/ai/api/acp-requests/{req['id']}/answer", headers=self.headers,
                                             json={"result": {"outcome": {"outcome": "selected", "optionId": "allow_once"}}})
                        assert r.status_code == 200, r.text
                        answered.add(req["id"])
                    elif req["method"] == "elicitation/create":
                        r = self.client.post(f"/ai/api/acp-requests/{req['id']}/answer", headers=self.headers,
                                             json={"result": {"action": "accept", "content": {"env": "staging"}}})
                        assert r.status_code == 200, r.text
                        answered.add(req["id"])
                time.sleep(0.05)

        t = threading.Thread(target=responder, daemon=True)
        t.start()
        try:
            with mock.patch("cli_paths.resolve", side_effect=lambda cmd: [str(fake_agy), *cmd[1:]]):
                output, session_id = antigravity.run(task_id, "NEED_PERM NEED_FORM", str(self.work_dir), None, dict(task))
        finally:
            stop_event.set()
            t.join(timeout=5)

        self.assertEqual(session_id, "acp-sess-1")
        self.assertIn("Chosen=staging", output)
        self.assertIn("ACP step done.", output)
        reqs = self.db.acp_requests_for_task(task_id)
        self.assertEqual(len(reqs), 2)
        self.assertTrue(all(r["state"] == "resolved" for r in reqs))

    def test_web_push_vapid_subscription_and_410_cleanup(self):
        res = self.client.get("/ai/api/push/vapid-public-key", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        pub = res.json()["public_key"]
        self.assertTrue(len(pub) > 40)
        vapid_file = self.data_dir / "vapid.json"
        self.assertEqual(stat.S_IMODE(vapid_file.stat().st_mode), 0o600)

        sub = self.client.post("/ai/api/push/subscribe", headers=self.headers, json={
            "endpoint": "https://fcm.googleapis.com/fcm/send/test-sub-1",
            "keys": {"p256dh": "B" * 60, "auth": "A" * 20},
        })
        self.assertEqual(sub.status_code, 200)

        with mock.patch.object(self.web_push, "send_one", return_value=(False, "HTTP 410: Gone", True)):
            result = self.web_push.deliver_all("Title", "Body")
        self.assertEqual(result["removed"], 1)
        self.assertEqual(len(self.db.list_web_push_subscriptions()), 0)

    def test_pwa_assets_and_universal_mcp_origins(self):
        self.assertEqual(self.client.get("/ai/").status_code, 200)
        manifest = self.client.get("/ai/manifest.webmanifest")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest.json()["display"], "standalone")

        sw = self.client.get("/ai/sw.js")
        self.assertEqual(sw.status_code, 200)
        self.assertEqual(sw.headers.get("service-worker-allowed"), "/ai/")

        for asset in ("app.js", "app.css", "icon-192.png", "icon-512.png"):
            r = self.client.get(f"/ai/assets/{asset}")
            self.assertEqual(r.status_code, 200, asset)

        # Verify universal MCP tool count (12) and cross-vendor Origin acceptance
        import mcp_app
        self.assertIn("https://claude.ai", mcp_app.ALLOWED_ORIGINS)
        self.assertIn("https://gemini.google.com", mcp_app.ALLOWED_ORIGINS)
        self.assertIn("https://chatgpt.com", mcp_app.ALLOWED_ORIGINS)
        self.assertEqual(len(mcp_app.TOOLS) + 2, 12)


if __name__ == "__main__":
    unittest.main()
