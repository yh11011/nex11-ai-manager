"""Tests for Antigravity Hub Sidecar bridge, dynamic project resolution, and runner integration."""
from __future__ import annotations

import importlib.util
import json
import os
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient


class FakeHubLS:
    """In-process mock of Antigravity Hub's Connect HTTP+JSON ConversationService."""

    def __init__(self, app_data_dir: Path, csrf_token: str = "test-csrf"):
        self.app_data_dir = app_data_dir
        self.csrf_token = csrf_token
        self.conversations: dict[str, dict] = {}
        self.created_payloads: list[dict] = []
        self.seq = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                if self.headers.get("x-antigravity-csrf-token") != outer.csrf_token:
                    self.send_response(403)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                method = self.path.rsplit("/", 1)[-1]
                if method == "ListConversations":
                    items = list(outer.conversations.values())
                    if "parentConversationId" in body:
                        want_parent = body.get("parentConversationId") or ""
                        items = [c for c in items if (c.get("metadata") or {}).get("parentConversationId", "") == want_parent]
                    if body.get("projectId"):
                        items = [c for c in items if (c.get("metadata") or {}).get("projectId") == body["projectId"]]
                    res = {"conversations": items}
                    self._reply(200, res)
                elif method == "CreateConversation":
                    outer.seq += 1
                    cid = f"hub-conv-{outer.seq}"
                    outer.created_payloads.append(body)
                    conv = {
                        "id": cid,
                        "metadata": {
                            "projectId": body.get("projectId") or "outside-of-project",
                            "tags": body.get("tags") or [],
                        },
                        "annotations": {"title": body.get("title") or ""},
                        "state": {"runState": "RUN_STATE_RUNNING", "summary": "Running"},
                    }
                    outer.conversations[cid] = conv
                    self._reply(200, {"conversation": conv})
                elif method == "GetConversation":
                    cid = body.get("conversationId")
                    conv = outer.conversations.get(cid)
                    if not conv:
                        self._reply(404, {"code": "not_found", "message": "conversation not found"})
                    else:
                        self._reply(200, conv)
                elif method == "UpdateConversation":
                    cid = body.get("conversationId")
                    conv = outer.conversations.get(cid)
                    if not conv:
                        self._reply(404, {"code": "not_found"})
                    else:
                        conv["annotations"].update(body.get("annotations") or {})
                        self._reply(200, conv)
                else:
                    self._reply(404, {"error": f"unknown method {method}"})

            def _reply(self, code, payload):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def write_transcript(self, cid: str, compact_entries: list[dict], full_entries: list[dict] | None = None):
        logs_dir = self.app_data_dir / "brain" / cid / ".system_generated" / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / "transcript.jsonl").write_text(
            "\n".join(json.dumps(e, ensure_ascii=False) for e in compact_entries) + "\n",
            encoding="utf-8",
        )
        if full_entries is not None:
            (logs_dir / "transcript_full.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in full_entries) + "\n",
                encoding="utf-8",
            )

    def set_state(self, cid: str, run_state: str, summary: str = ""):
        self.conversations[cid]["state"]["runState"] = run_state
        if summary:
            self.conversations[cid]["state"]["summary"] = summary

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class HubBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.data_dir.mkdir()
        self.app_data_dir = self.root / "antigravity"
        self.app_data_dir.mkdir()
        self.projects_dir = self.root / "projects"
        self.projects_dir.mkdir()
        self.ws_existing = self.root / "existing-repo"
        self.ws_existing.mkdir()
        self.ws_sub = self.ws_existing / "subpkg"
        self.ws_sub.mkdir()
        self.ws_new_git = self.root / "brand-new-git"
        self.ws_new_git.mkdir()
        subprocess.run(["git", "-C", str(self.ws_new_git), "init", "-q", "-b", "main"], check=True)
        self.ws_new_plain = self.root / "brand-new-plain"
        self.ws_new_plain.mkdir()

        # Register existing project, default-cli-project (ignored), and sidecar project (ignored)
        (self.projects_dir / "proj-existing.json").write_text(json.dumps({
            "id": "proj-existing",
            "name": "existing-repo",
            "projectResources": {"resources": [{"gitFolder": {"folderUri": self.ws_existing.as_uri(), "defaultBranch": "main"}}]},
        }), encoding="utf-8")
        (self.projects_dir / "default-cli-project.json").write_text(json.dumps({
            "id": "default-cli-project",
            "name": "CLI Project",
            "projectResources": {"resources": [{"localFolder": {"folderUri": self.ws_new_plain.as_uri()}}]},
        }), encoding="utf-8")
        (self.projects_dir / "sidecar-proj.json").write_text(json.dumps({
            "id": "sidecar-proj",
            "name": "Sidecar",
            "sidecar": {"sidecarId": "swarm/board"},
            "projectResources": {"resources": [{"localFolder": {"folderUri": self.ws_new_plain.as_uri()}}]},
        }), encoding="utf-8")

        self._orig_env = {
            k: os.environ.get(k)
            for k in ("AI_MANAGER_DATA", "AI_MANAGER_PROJECT_ROOT", "JWT_SECRET_KEY", "AI_MANAGER_HUB_BRIDGE", "AI_MANAGER_HUB_BRIDGE_SOCK")
        }
        os.environ["AI_MANAGER_DATA"] = str(self.data_dir)
        os.environ["AI_MANAGER_PROJECT_ROOT"] = str(self.root)
        os.environ["JWT_SECRET_KEY"] = "test-secret-key"
        os.environ["AI_MANAGER_HUB_BRIDGE"] = "auto"

        import db
        import model_capabilities
        import plans
        import server

        self.db = db
        self.plans = plans
        self.server = server
        db.DATA_DIR = self.data_dir
        db.DB_PATH = self.data_dir / "manager.db"
        db.init()
        server.PROJECT_ROOT = self.root
        model_capabilities.db.save_model_capabilities("vps", "agy", [
            {"id": "gemini-4-neon-medium", "name": "Gemini Neon (Medium)", "default_effort": "medium", "efforts": ["medium"]},
            {"id": "gemini-4-hydrogen-low", "name": "Gemini Hydrogen (Low)", "default_effort": "low", "efforts": ["low"]},
        ])

        # Fake agentapi script that logs follow-up messages
        self.agentapi_log = self.root / "agentapi.jsonl"
        self.agentapi_bin = self.root / "fake-agentapi.py"
        self.agentapi_bin.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, sys\n"
            f"with open({str(self.agentapi_log)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')\n",
            encoding="utf-8",
        )
        os.chmod(self.agentapi_bin, 0o755)

        self.fake_ls = FakeHubLS(self.app_data_dir)
        import hub_bridge
        self.hub_bridge = hub_bridge
        self.sock_path = self.data_dir / "hub-bridge.sock"
        os.environ["AI_MANAGER_HUB_BRIDGE_SOCK"] = str(self.sock_path)
        self.svc = hub_bridge.ConversationServiceClient(
            ls_address=self.fake_ls.address,
            csrf_token="test-csrf",
            app_data_dir=self.app_data_dir,
            projects_dir=self.projects_dir,
            agentapi_bin=str(self.agentapi_bin),
        )
        self.bridge_server = hub_bridge._ThreadingUnixServer(str(self.sock_path), hub_bridge._make_handler(self.svc))
        os.chmod(self.sock_path, 0o600)
        self.bridge_thread = threading.Thread(target=self.bridge_server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.bridge_thread.start()

    def tearDown(self):
        self.bridge_server.shutdown()
        self.bridge_server.server_close()
        self.fake_ls.close()
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_project_resolution_modes(self):
        # Exact match and subdirectory match
        r1 = self.hub_bridge.resolve_or_create_project(self.projects_dir, str(self.ws_existing), "outside_of_project")
        self.assertEqual(r1["project_id"], "proj-existing")
        self.assertEqual(r1["resolution"], "matched")

        r2 = self.hub_bridge.resolve_or_create_project(self.projects_dir, str(self.ws_sub), "create_project")
        self.assertEqual(r2["project_id"], "proj-existing")
        self.assertEqual(r2["resolution"], "matched")

        # Unmatched -> outside_of_project
        r3 = self.hub_bridge.resolve_or_create_project(self.projects_dir, str(self.ws_new_plain), "outside_of_project")
        self.assertEqual(r3["project_id"], "outside-of-project")
        self.assertEqual(r3["resolution"], "outside_of_project")

        # Unmatched git dir -> create_project creates gitFolder JSON, and subsequent call matches it
        r4 = self.hub_bridge.resolve_or_create_project(self.projects_dir, str(self.ws_new_git), "create_project")
        self.assertEqual(r4["resolution"], "created")
        self.assertEqual(r4["project_name"], "brand-new-git")
        created_json = json.loads((self.projects_dir / f"{r4['project_id']}.json").read_text(encoding="utf-8"))
        self.assertIn("gitFolder", created_json["projectResources"]["resources"][0])
        self.assertEqual(created_json["projectResources"]["resources"][0]["gitFolder"]["defaultBranch"], "main")

        r5 = self.hub_bridge.resolve_or_create_project(self.projects_dir, str(self.ws_new_git), "create_project")
        self.assertEqual(r5["project_id"], r4["project_id"])
        self.assertEqual(r5["resolution"], "matched")

        # Unmatched non-git scratch dir nested INSIDE an existing project must NOT be hijacked by parent project!
        nested_scratch = self.ws_existing / "data" / "plan-workspaces" / "abc123"
        nested_scratch.mkdir(parents=True)
        r6_out = self.hub_bridge.resolve_or_create_project(
            self.projects_dir, str(nested_scratch), "outside_of_project", project_name_hint="My New Feature Plan"
        )
        self.assertEqual(r6_out["project_id"], "outside-of-project")
        self.assertEqual(r6_out["resolution"], "outside_of_project")

        r6 = self.hub_bridge.resolve_or_create_project(
            self.projects_dir, str(nested_scratch), "create_project", project_name_hint="My New Feature Plan"
        )
        self.assertEqual(r6["resolution"], "created")
        self.assertEqual(r6["project_name"], "My New Feature Plan")
        scratch_json = json.loads((self.projects_dir / f"{r6['project_id']}.json").read_text(encoding="utf-8"))
        self.assertIn("localFolder", scratch_json["projectResources"]["resources"][0])
        # Second step on the same scratch dir matches the newly created scratch project (exact match)
        r6_again = self.hub_bridge.resolve_or_create_project(
            self.projects_dir, str(nested_scratch), "create_project", project_name_hint="My New Feature Plan"
        )
        self.assertEqual(r6_again["project_id"], r6["project_id"])
        self.assertEqual(r6_again["resolution"], "matched")

    def test_non_dict_jsonl_and_unexpected_run_state_and_input_race(self):
        import antigravity_hub

        # Malformed non-dict JSONL lines must not crash transcript reader
        cid = "conv-weird"
        logs_dir = self.app_data_dir / "brain" / cid / ".system_generated" / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / "transcript.jsonl").write_text(
            "null\n[1,2,3]\n\"just-a-string\"\n"
            + json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "hi"}) + "\n",
            encoding="utf-8",
        )
        st = self.hub_bridge.read_transcript_state(self.app_data_dir, cid)
        self.assertEqual(st["planner_step_count"], 0)
        self.assertEqual(st["assistant_count"], 0)
        self.assertEqual(st["user_turn_count"], 1)

        # settle_acp_inputs('submitted') must NOT swallow newly queued rows
        task = self.db.create_task(
            title="Input race", prompt="p", machine="vps", provider="agy", cwd=str(self.ws_existing)
        )
        self.db.queue_acp_input(task["id"], "first msg")
        taken = self.db.take_acp_inputs(task["id"])
        self.assertEqual(len(taken), 1)
        self.db.queue_acp_input(task["id"], "second msg while sending first")
        self.db.settle_acp_inputs(task["id"], "submitted")
        rows = {r["text"]: r["state"] for r in self.db.list_acp_inputs(task["id"])}
        self.assertEqual(rows["first msg"], "submitted")
        self.assertEqual(rows["second msg while sending first"], "queued")

        # Unexpected Hub runState must raise instead of silently succeeding
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='running', lease_owner=?, lease_until=? WHERE id=?",
                ("runner:" + task["id"], self.db.now() + 300, task["id"]),
            )
        def fail_driver():
            while not self.fake_ls.conversations:
                time.sleep(0.01)
            c = next(iter(self.fake_ls.conversations))
            self.fake_ls.set_state(c, "RUN_STATE_FAILED", "Internal failure")

        t = threading.Thread(target=fail_driver, daemon=True)
        t.start()
        with self.assertRaises(RuntimeError) as ctx:
            antigravity_hub.run(
                task["id"], "run", str(self.ws_existing), None,
                {"agy_model": "gemini-4-hydrogen-low", "plan_only": 0},
                socket_path=self.sock_path, poll_interval=0.02, idle_grace=0.05,
            )
        t.join(timeout=3)
        self.assertIn("RUN_STATE_FAILED", str(ctx.exception))

        # has_conversation returns False specifically on 404
        self.assertFalse(antigravity_hub.has_conversation("nonexistent-id", socket_path=self.sock_path))

    def test_transcript_truncation_recovery_and_since_step(self):
        cid = "conv-trunc"
        self.fake_ls.write_transcript(
            cid,
            compact_entries=[
                {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "hi"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "thinking": "hmm", "tool_calls": [{"id": "t1", "name": "read_file"}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "short...", "truncated_fields": ["content"]},
                {"step_index": 3, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "next"},
                {"step_index": 4, "type": "PLANNER_RESPONSE", "content": "second turn reply"},
            ],
            full_entries=[
                {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "FULL UNTRUNCATED RESPONSE TEXT"},
            ],
        )
        all_state = self.hub_bridge.read_transcript_state(self.app_data_dir, cid, since_step=-1)
        self.assertIn("FULL UNTRUNCATED RESPONSE TEXT", all_state["output"])
        self.assertIn("second turn reply", all_state["output"])
        self.assertEqual(all_state["assistant_count"], 2)
        self.assertEqual(len(all_state["tool_events"]), 1)
        self.assertEqual(all_state["tool_events"][0]["name"], "read_file")

        later = self.hub_bridge.read_transcript_state(self.app_data_dir, cid, since_step=2)
        self.assertEqual(later["output"], "second turn reply")
        self.assertEqual(later["assistant_count"], 1)

    def test_hub_adapter_end_to_end_and_followup(self):
        import antigravity_hub

        plan = self.plans.create_plan(
            title="Native Hub Plan",
            goal="Verify native conversation creation",
            cwd=str(self.ws_existing),
            hub_project_mode="create_project",
            steps=[{
                "title": "Inspect repo",
                "instruction": "List files and report",
                "model": "gemini-4-hydrogen-low",
                "mode": "execute",
                "difficulty": "simple",
                "machine": "vps",
            }],
        )
        self.assertEqual(plan["hub_project_mode"], "create_project")
        step = plan["steps"][0]
        task_id = step["task_id"]
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE tasks SET status='running', lease_owner=?, lease_until=? WHERE id=?",
                ("runner:" + task_id, self.db.now() + 300, task_id),
            )

        # Simulate Hub finishing turn 1, receiving follow-up input, then finishing turn 2
        def driver():
            while not self.fake_ls.conversations:
                time.sleep(0.02)
            cid = next(iter(self.fake_ls.conversations))
            self.fake_ls.write_transcript(cid, [
                {"step_index": 0, "type": "USER_INPUT", "content": "start"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"id": "c1", "name": "run_command"}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "[進度:實作] 完成第一步\nTurn 1 complete."},
            ])
            # Queue a follow-up message before turn 1 settles
            self.db.queue_acp_input(task_id, "Please also verify tests.")
            self.fake_ls.set_state(cid, "RUN_STATE_IDLE", "Turn 1 done")
            # Wait for agentapi send-message to be invoked
            deadline = time.monotonic() + 5.0
            while not self.agentapi_log.is_file() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.fake_ls.set_state(cid, "RUN_STATE_RUNNING", "Running turn 2")
            time.sleep(0.05)
            self.fake_ls.write_transcript(cid, [
                {"step_index": 0, "type": "USER_INPUT", "content": "start"},
                {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"id": "c1", "name": "run_command"}]},
                {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "[進度:實作] 完成第一步\nTurn 1 complete."},
                {"step_index": 3, "type": "USER_INPUT", "content": "Please also verify tests."},
                {"step_index": 4, "type": "PLANNER_RESPONSE", "content": "Turn 2 verified."},
            ])
            self.fake_ls.set_state(cid, "RUN_STATE_IDLE", "Turn 2 done")

        t = threading.Thread(target=driver, daemon=True)
        t.start()

        settings = {"agy_model": "gemini-4-hydrogen-low", "agy_effort": "low", "plan_only": 0}
        output, sid = antigravity_hub.run(
            task_id,
            "List files",
            str(self.ws_existing),
            None,
            settings,
            plan=plan,
            step=step,
            socket_path=self.sock_path,
            poll_interval=0.02,
            idle_grace=0.05,
        )
        t.join(timeout=5)
        self.assertEqual(sid, "hub-conv-1")
        self.assertIn("Turn 1 complete.", output)
        self.assertIn("Turn 2 verified.", output)
        self.assertEqual(self.fake_ls.created_payloads[0]["projectId"], "proj-existing")
        self.assertEqual(self.fake_ls.created_payloads[0]["model"], "gemini-4-hydrogen-low")
        # Verify agentapi was invoked with --as-user
        sent_args = json.loads(self.agentapi_log.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(sent_args[:2], ["send-message", "--as-user"])
        self.assertIn("Please also verify tests.", sent_args)
        # Verify progress event recorded
        events = self.db.many("SELECT kind, message FROM events WHERE task_id=?", (task_id,))
        self.assertTrue(any(e["kind"] == "hub_conversation" for e in events))
        self.assertTrue(any(e["kind"] == "progress" and "完成第一步" in e["message"] for e in events))

    def test_runner_falls_back_to_acp_when_bridge_offline_or_legacy_thread(self):
        import runner

        plan = self.plans.create_plan(
            title="Fallback Plan",
            goal="Verify fallback",
            cwd=str(self.ws_existing),
            steps=[{
                "title": "Step 1",
                "instruction": "Do work",
                "model": "gemini-4-hydrogen-low",
                "machine": "vps",
            }],
        )
        task_id = plan["steps"][0]["task_id"]
        trow = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        self.db.update(task_id, trow["version"], status="running", lease_owner=f"runner:{task_id}", lease_until=self.db.now() + 60)

        # Case 1: Hub bridge socket unavailable -> falls back to antigravity.run
        os.environ["AI_MANAGER_HUB_BRIDGE_SOCK"] = str(self.data_dir / "missing.sock")
        with mock.patch("antigravity.run", return_value=("acp ok", "cli-sess-9")) as acp_mock:
            out, sid = runner.run_ai(task_id, "agy", "Do work", str(self.ws_existing), None)
        self.assertEqual((out, sid), ("acp ok", "cli-sess-9"))
        acp_mock.assert_called_once()
        kinds = [e["kind"] for e in self.db.many("SELECT kind FROM events WHERE task_id=?", (task_id,))]
        self.assertIn("hub_fallback", kinds)

        # Case 2: Hub bridge online, but resuming legacy CLI thread_id not in Hub -> falls back to antigravity.run
        os.environ["AI_MANAGER_HUB_BRIDGE_SOCK"] = str(self.sock_path)
        with mock.patch("antigravity.run", return_value=("acp resumed", "cli-sess-9")) as acp_mock:
            out, sid = runner.run_ai(task_id, "agy", "Follow up", str(self.ws_existing), "cli-sess-9")
        self.assertEqual((out, sid), ("acp resumed", "cli-sess-9"))
        acp_mock.assert_called_once()

    def test_runner_slash_command_routes_to_acp_and_fails_fast_on_hub_constraints(self):
        import runner

        plan = self.plans.create_plan(
            title="Slash Routing Plan",
            goal="Verify slash routing",
            cwd=str(self.ws_new_git),
            git_sync_mode="always",
            steps=[{
                "title": "Goal Step",
                "instruction": "/goal 完成驗證",
                "model": "gemini-4-hydrogen-low",
                "machine": "vps",
            }],
        )
        self.assertTrue(plan["sync_branch"])
        step = plan["steps"][0]
        task_id = step["task_id"]
        os.environ["AI_MANAGER_HUB_BRIDGE_SOCK"] = str(self.sock_path)

        # Case 1: mode=auto + new step with /goal -> bypasses Hub, calls antigravity.run with /goal at index 0
        os.environ["AI_MANAGER_HUB_BRIDGE"] = "auto"
        with mock.patch("antigravity_hub.run") as hub_mock, \
             mock.patch("antigravity.run", return_value=("goal ok", "acp-goal-1")) as acp_mock, \
             mock.patch("git_sync.prepare_sync_state", return_value={"status": "needs_ai_merge", "needs_ai_merge": True, "sync_branch": plan["sync_branch"], "current_branch": "main", "backup_ref": "refs/b", "status_short": "M a.py"}), \
             mock.patch("git_sync.commit_and_push_sync", return_value={"status": "synced_no_changes", "head_sha": "abc1234"}):
            out, sid = runner.run_ai(task_id, "agy", "/goal 完成驗證", str(self.ws_new_git), None)
        self.assertEqual((out, sid), ("goal ok", "acp-goal-1"))
        hub_mock.assert_not_called()
        sent_prompt = acp_mock.call_args.args[1]
        self.assertTrue(sent_prompt.startswith("/goal 完成驗證\n\n## 前置同步合併階段"))
        kinds = [e["kind"] for e in self.db.many("SELECT kind FROM events WHERE task_id=?", (task_id,))]
        self.assertIn("hub_fallback", kinds)

        # Case 2: mode=auto + control-only /usage skips git sync completely
        with mock.patch("antigravity.run", return_value=("usage ok", "acp-goal-1")) as acp_mock, \
             mock.patch("git_sync.prepare_sync_state") as pre_mock, \
             mock.patch("git_sync.commit_and_push_sync") as post_mock:
            runner.run_ai(task_id, "agy", "/usage", str(self.ws_existing), "acp-goal-1")
        pre_mock.assert_not_called()
        post_mock.assert_not_called()
        self.assertEqual(acp_mock.call_args.args[1], "/usage")

        # Case 3: mode=only + /goal -> fail-fast
        os.environ["AI_MANAGER_HUB_BRIDGE"] = "only"
        with self.assertRaises(RuntimeError) as ctx:
            runner.run_ai(task_id, "agy", "/goal 完成驗證", str(self.ws_existing), None)
        self.assertIn("AI_MANAGER_HUB_BRIDGE=only", str(ctx.exception))

        # Case 4: mode=auto + existing Hub conversation + /goal -> fail-fast
        os.environ["AI_MANAGER_HUB_BRIDGE"] = "auto"
        self.fake_ls.conversations["hub-existing-1"] = {
            "id": "hub-existing-1",
            "metadata": {"projectId": "proj-existing", "tags": []},
            "annotations": {"title": "existing"},
            "state": {"runState": "RUN_STATE_IDLE"},
        }
        with self.assertRaises(RuntimeError) as ctx:
            runner.run_ai(task_id, "agy", "/goal 繼續", str(self.ws_existing), "hub-existing-1")
        self.assertIn("Antigravity Hub", str(ctx.exception))

        # Case 5: send_step_message resuming completed agy step with /goal does not raise HTTP 409/400
        task_row = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        self.db.update(task_id, task_row["version"], status="delivered", output="done", thread_agy="acp-goal-1")
        self.plans.advance_plan(plan["id"])
        resumed = self.plans.send_step_message(plan["id"], step["id"], "/goal 補強邊界測試")
        self.assertEqual(resumed["mode"], "resumed_session")
        new_task_id = self.db.one("SELECT task_id FROM plan_steps WHERE id=?", (step["id"],))["task_id"]
        self.assertEqual(self.db.one("SELECT prompt FROM tasks WHERE id=?", (new_task_id,))["prompt"], "/goal 補強邊界測試")

    def test_plan_api_validates_hub_project_mode(self):
        client = TestClient(self.server.app)
        self.server.app.dependency_overrides[self.server.owner] = lambda: "user"
        try:
            resp = client.post("/ai/api/plans", json={
                "title": "Mode API Test",
                "goal": "Check hub_project_mode",
                "cwd": str(self.ws_new_plain),
                "hub_project_mode": "create_project",
                "steps": [{
                    "title": "Step 1",
                    "instruction": "Run check",
                    "model": "gemini-4-hydrogen-low",
                }],
            })
            self.assertEqual(resp.status_code, 200, resp.text)
            self.assertEqual(resp.json()["hub_project_mode"], "create_project")

            bad = client.post("/ai/api/plans", json={
                "title": "Bad Mode",
                "goal": "Reject invalid mode",
                "cwd": str(self.ws_new_plain),
                "hub_project_mode": "invalid_mode",
                "steps": [{
                    "title": "Step 1",
                    "instruction": "Run check",
                    "model": "gemini-4-hydrogen-low",
                }],
            })
            self.assertEqual(bad.status_code, 400)
        finally:
            self.server.app.dependency_overrides.clear()

    def test_installer_script_install_and_uninstall(self):
        installer_path = Path(__file__).resolve().parent.parent / "deploy" / "install-hub-bridge.py"
        spec = importlib.util.spec_from_file_location("install_hub_bridge", installer_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        cfg_dir = self.root / "gemini-cfg"
        cfg_dir.mkdir()
        (cfg_dir / "config.json").write_text(json.dumps({"plugins": {"ai-workflow": {"enabled": True}}}), encoding="utf-8")

        sidecar_file, config_file = mod.install(cfg_dir, Path(__file__).resolve().parent.parent, self.data_dir)
        self.assertTrue(sidecar_file.is_file())
        sc = json.loads(sidecar_file.read_text(encoding="utf-8"))
        self.assertEqual(sc["restart_policy"], "always")
        self.assertEqual(sc["env"]["AI_MANAGER_DATA"], str(self.data_dir.resolve()))
        cfg = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertTrue(cfg["plugins"]["ai-workflow"]["enabled"])
        self.assertTrue(cfg["sidecars"]["ai-manager-bridge"]["enabled"])

        mod.uninstall(cfg_dir)
        self.assertFalse(sidecar_file.exists())
        cfg2 = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertFalse(cfg2["sidecars"]["ai-manager-bridge"]["enabled"])

    def test_background_task_subagent_daemon_and_token_tracking(self):
        import antigravity_hub
        cid = "bg-conv-1"
        logs_dir = self.app_data_dir / "brain" / cid / ".system_generated" / "logs"
        tasks_dir = self.app_data_dir / "brain" / cid / ".system_generated" / "tasks"
        logs_dir.mkdir(parents=True)
        tasks_dir.mkdir(parents=True)
        bg_log = tasks_dir / "task-2.log"
        bg_log.write_text("running tests...\n", encoding="utf-8")

        def write_lines(entries):
            (logs_dir / "transcript.jsonl").write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n",
                encoding="utf-8",
            )

        # Phase 1: background task running + daemon started + update_steps -> RUN_STATE_IDLE must NOT finish early
        entries = [
            {"step_index": 0, "type": "USER_INPUT", "source": "USER_EXPLICIT", "content": "Run tests"},
            {
                "step_index": 1, "type": "PLANNER_RESPONSE", "model": "gemini-helium-medium",
                "input_tokens": 1000, "cache_read_tokens": 9000, "output_tokens": 120,
                "content": "開始執行測試",
                "tool_calls": [
                    {"name": "run_command", "id": "tc1", "args": {"CommandLine": "pytest -q"}},
                    {"name": "run_command", "id": "tc2", "args": {"CommandLine": "dev-server", "IsDaemon": "true"}},
                    {"name": "update_steps", "id": "tc3", "args": {"steps": json.dumps([{"title": "跑測試", "status": "in_progress"}], ensure_ascii=False)}},
                ],
            },
            {
                "step_index": 2, "type": "GENERIC", "status": "RUNNING",
                "content": f"Tool is running as a background task with task id: {cid}/task-2\nTask Description: pytest -q\nTask logs are available at: file://{bg_log}",
            },
            {
                "step_index": 3, "type": "GENERIC", "status": "RUNNING",
                "content": f"Tool is running as a background task with task id: {cid}/task-3\nTask Description: dev-server",
            },
            {
                "step_index": 4, "type": "PLANNER_RESPONSE", "model": "gemini-helium-medium",
                "input_tokens": 500, "cache_read_tokens": 9500, "output_tokens": 40,
                "content": "等待 pytest 背景任務完成。",
                "tool_calls": [],
            },
        ]
        write_lines(entries)
        st1 = self.hub_bridge.read_transcript_state(self.app_data_dir, cid, since_step=-1)
        # Daemon task-3 must be excluded; only task-2 is pending!
        self.assertEqual([t["task_id"] for t in st1["active_background_tasks"]], [f"{cid}/task-2"])
        self.assertEqual(st1["live_steps"], [{"title": "跑測試", "status": "in_progress"}])
        self.assertEqual(st1["token_usage"]["input_tokens"], 1500)
        self.assertEqual(st1["token_usage"]["cache_read_tokens"], 18500)
        self.assertEqual(st1["token_usage"]["output_tokens"], 160)

        # Heartbeat SYSTEM_MESSAGE ("Background command is still running") must NOT clear pending task
        entries.append({
            "step_index": 5, "type": "SYSTEM_MESSAGE", "status": "DONE",
            "content": f"[Message] sender={cid}/task-2 content=Background command is still running after 60s: pytest -q",
        })
        write_lines(entries)
        st2 = self.hub_bridge.read_transcript_state(self.app_data_dir, cid, since_step=-1)
        self.assertEqual(len(st2["active_background_tasks"]), 1)

        # Active child subagent also keeps has_pending_async_work=True
        self.fake_ls.conversations[cid] = {
            "id": cid,
            "metadata": {"projectId": "proj-existing", "tags": ["ai-manager"]},
            "annotations": {"title": "BG Test"},
            "state": {"runState": "RUN_STATE_IDLE", "summary": "BG Test"},
        }
        self.fake_ls.conversations["sub-1"] = {
            "id": "sub-1",
            "metadata": {"projectId": "proj-existing", "parentConversationId": cid, "tags": []},
            "annotations": {"title": "Codebase Researcher"},
            "state": {"runState": "RUN_STATE_RUNNING", "summary": "Researching"},
        }
        plan = self.plans.create_plan(
            title="BG Wait Plan",
            goal="Verify background wait",
            cwd=str(self.ws_existing),
            steps=[{"title": "Step 1", "instruction": "Run bg", "model": "gemini-4-hydrogen-low", "machine": "vps"}],
        )
        task_id = plan["steps"][0]["task_id"]
        trow = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        self.db.update(task_id, trow["version"], status="running", lease_owner=f"runner:{task_id}", lease_until=self.db.now() + 60)

        def finish_later():
            time.sleep(0.15)
            self.fake_ls.conversations["sub-1"]["state"]["runState"] = "RUN_STATE_IDLE"
            entries.extend([
                {
                    "step_index": 6, "type": "SYSTEM_MESSAGE", "status": "DONE",
                    "content": f'[Message] sender={cid}/task-2 content=Task id "{cid}/task-2" finished with result:\nCommand exited with code 0.',
                },
                {
                    "step_index": 7, "type": "PLANNER_RESPONSE", "model": "gemini-helium-medium",
                    "input_tokens": 400, "cache_read_tokens": 10000, "output_tokens": 80,
                    "content": "全部 186 項測試通過，任務正式完成。",
                    "tool_calls": [],
                },
            ])
            write_lines(entries)

        t = threading.Thread(target=finish_later, daemon=True)
        t.start()
        with mock.patch.object(self.hub_bridge, "request_bridge", wraps=self.hub_bridge.request_bridge) as req_spy:
            out, sid = antigravity_hub.run(
                task_id, "續接測試", str(self.ws_existing), cid,
                {"agy_model": "gemini-helium-medium", "plan_only": 0},
                plan=plan, step=plan["steps"][0],
                socket_path=self.sock_path, poll_interval=0.05, idle_grace=0.05,
            )
            self.assertGreaterEqual(req_spy.call_count, 3)
        t.join(timeout=2)
        self.assertEqual(sid, cid)
        self.assertIn("全部 186 項測試通過", out)

        # Cancelled via manage_task also settles pending background task cleanly
        cid2 = "bg-cancel-1"
        ld2 = self.app_data_dir / "brain" / cid2 / ".system_generated" / "logs"
        ld2.mkdir(parents=True)
        (ld2 / "transcript.jsonl").write_text("\n".join(json.dumps(x) for x in [
            {"step_index": 1, "type": "GENERIC", "status": "RUNNING", "content": f"Tool is running as a background task with task id: {cid2}/task-1"},
            {"step_index": 2, "type": "GENERIC", "status": "DONE", "content": f'Task "{cid2}/task-1" cancelled.'},
        ]) + "\n", encoding="utf-8")
        st_cancel = self.hub_bridge.read_transcript_state(self.app_data_dir, cid2, since_step=-1)
        self.assertEqual(st_cancel["active_background_tasks"], [])

    def test_hub_native_conversations_list_detail_and_send_message(self):
        import antigravity_hub
        cid = "native-app-conv-1"
        self.fake_ls.conversations[cid] = {
            "id": cid,
            "metadata": {"projectId": "proj-existing", "tags": []},
            "annotations": {"title": "我在 App 開的對話"},
            "state": {"runState": "RUN_STATE_IDLE", "summary": "原生摘要", "updateTime": "2026-12-25T10:00:00Z"},
        }
        brain_dir = self.app_data_dir / "brain" / cid
        (brain_dir / ".system_generated" / "logs").mkdir(parents=True)
        (brain_dir / ".system_generated" / "logs" / "transcript.jsonl").write_text(
            json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "content": "原生對話最新回覆", "input_tokens": 100, "cache_read_tokens": 900, "output_tokens": 50}) + "\n",
            encoding="utf-8",
        )
        (brain_dir / "walkthrough.md").write_text("# Walkthrough\nOK", encoding="utf-8")

        listed = antigravity_hub.list_conversations(limit=10, socket_path=self.sock_path)
        ids = [c["conversation_id"] for c in listed["conversations"]]
        self.assertIn(cid, ids)
        mine = next(c for c in listed["conversations"] if c["conversation_id"] == cid)
        self.assertFalse(mine["is_ai_manager"])
        self.assertEqual(mine["project_name"], "existing-repo")

        with mock.patch.dict(os.environ, {"AI_MANAGER_BRAIN_DIRS": str(self.app_data_dir / "brain")}):
            detail = antigravity_hub.get_conversation_detail(cid, socket_path=self.sock_path)
        self.assertIn("原生對話最新回覆", detail["output"])
        self.assertEqual([a["name"] for a in detail["artifacts"]], ["walkthrough.md"])

        # Leading slash commands must be rejected on native Hub conversations
        with self.assertRaises(ValueError):
            antigravity_hub.send_conversation_message(cid, "/goal 測試", socket_path=self.sock_path)
        sent = antigravity_hub.send_conversation_message(cid, "請繼續下一步", socket_path=self.sock_path)
        self.assertTrue(sent["ok"])


if __name__ == "__main__":
    unittest.main()
