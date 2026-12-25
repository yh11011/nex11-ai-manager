"""Regression tests for cross-device progress sync, Git sync-branch handoff, and Remote ACP."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo_pair(base: Path) -> tuple[Path, Path, Path]:
    bare = base / "remote.git"
    bare.mkdir()
    _git(bare, "init", "--bare")

    vps_repo = base / "vps_root" / "demo-app"
    win_repo = base / "win_root" / "demo-app"
    vps_repo.parent.mkdir(parents=True, exist_ok=True)
    win_repo.parent.mkdir(parents=True, exist_ok=True)

    _git(base, "clone", str(bare), str(vps_repo))
    _git(vps_repo, "config", "user.email", "test@example.com")
    _git(vps_repo, "config", "user.name", "Tester")
    (vps_repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(vps_repo, "add", "README.md")
    _git(vps_repo, "commit", "-m", "initial")
    branch = _git(vps_repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(vps_repo, "push", "-u", "origin", branch)

    _git(base, "clone", str(bare), str(win_repo))
    _git(win_repo, "config", "user.email", "test@example.com")
    _git(win_repo, "config", "user.name", "Tester")
    return bare, vps_repo, win_repo


class MultiDeviceSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.data_dir = self.base / "data"
        self.data_dir.mkdir()
        self.env_patch = mock.patch.dict(os.environ, {
            "AI_MANAGER_DATA": str(self.data_dir),
            "AI_MANAGER_PROJECT_ROOT": str(self.base / "vps_root"),
            "AI_MANAGER_USER": "tester",
            "AI_MANAGER_PASSWORD": "secret-password",
            "AI_MANAGER_COOKIE_SECURE": "0",
        })
        self.env_patch.start()
        import db
        import git_sync
        import plans
        import server
        import antigravity
        self.db = importlib.reload(db)
        self.git_sync = importlib.reload(git_sync)
        self.plans = importlib.reload(plans)
        self.server = importlib.reload(server)
        self.antigravity = importlib.reload(antigravity)
        self.db.DATA_DIR = self.data_dir
        self.db.DB_PATH = self.data_dir / "tasks.sqlite3"
        self.db.init()
        self.cli_token = "test-owner-cli-token"
        self.win_token = "test-windows-machine-token"
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO cli_tokens(token_hash,created_at,revoked) VALUES(?,?,0)",
                (self.server.digest(self.cli_token), self.db.now()),
            )
            conn.execute(
                "INSERT INTO machines(name,token_hash,disabled) VALUES(?,?,0)",
                ("windows", self.server.digest(self.win_token)),
            )
        self.owner_headers = {"Authorization": f"Bearer {self.cli_token}"}
        self.win_headers = {"Authorization": f"Bearer {self.win_token}"}
        self.client = TestClient(self.server.app)

    def tearDown(self):
        self.client.close()
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_normalize_repo_key_variants(self):
        self.assertEqual(
            self.git_sync.normalize_repo_key("git@github.com:Nex11/AI-Manager.git"),
            "github.com/nex11/ai-manager",
        )
        self.assertEqual(
            self.git_sync.normalize_repo_key("https://github.com/Nex11/AI-Manager.git"),
            "github.com/nex11/ai-manager",
        )
        self.assertEqual(
            self.git_sync.normalize_repo_key("https://github.com/Nex11/AI-Manager"),
            "github.com/nex11/ai-manager",
        )

    def test_git_sync_clean_handoff_and_dirty_safety_merge(self):
        _, vps_repo, win_repo = _init_repo_pair(self.base)
        sync_branch = "ai-sync/plan123"

        # Step 1 on VPS: clean checkout, make edit + create sensitive .env that must NOT be committed
        pre = self.git_sync.prepare_sync_state(vps_repo, sync_branch, "plan123")
        self.assertEqual(pre["status"], "clean_ready")
        self.assertFalse(pre["needs_ai_merge"])

        (vps_repo / "feature.txt").write_text("from vps\n", encoding="utf-8")
        (vps_repo / ".env").write_text("SECRET=do-not-push\n", encoding="utf-8")
        post = self.git_sync.commit_and_push_sync(vps_repo, sync_branch, "step 1 from vps")
        self.assertTrue(post["pushed"])
        self.assertIn(".env", post["skipped_sensitive"])
        self.assertEqual(post["status"], "pushed")

        # Verify .env was not committed
        committed_files = _git(vps_repo, "show", "--name-only", "--pretty=format:", "HEAD").splitlines()
        self.assertIn("feature.txt", committed_files)
        self.assertNotIn(".env", committed_files)

        # Step 2 on Windows: dirty working tree triggers safety backup ref + Antigravity pre-merge prompt
        (win_repo / "README.md").write_text("# Local WIP edit on Windows\n", encoding="utf-8")
        win_pre = self.git_sync.prepare_sync_state(win_repo, sync_branch, "plan123")
        self.assertEqual(win_pre["status"], "needs_ai_merge")
        self.assertTrue(win_pre["needs_ai_merge"])
        self.assertEqual(win_pre["reason"], "dirty_working_tree")
        self.assertTrue(win_pre["backup_ref"].startswith("refs/ai-sync-backup/plan123-"))
        prompt_block = self.git_sync.build_pre_merge_prompt(win_pre)
        self.assertIn("前置同步合併階段", prompt_block)
        self.assertIn(win_pre["backup_ref"], prompt_block)
        # Ensure local WIP edit was not destroyed
        self.assertEqual((win_repo / "README.md").read_text(encoding="utf-8"), "# Local WIP edit on Windows\n")

    def test_waiting_device_auto_wakeup_and_reassign(self):
        _, vps_repo, win_repo = _init_repo_pair(self.base)
        vps_repos = self.git_sync.scan_workspaces([self.base / "vps_root"])
        win_repos = self.git_sync.scan_workspaces([self.base / "win_root"])
        self.assertEqual(len(vps_repos), 1)
        self.assertEqual(len(win_repos), 1)
        self.assertEqual(vps_repos[0]["repo_key"], win_repos[0]["repo_key"])

        # Seed VPS sync state only (Windows is offline)
        self.db.upsert_machine_sync(
            "vps",
            platform_name="linux",
            tools={"tools": {"git": {"available": True}, "agy": {"available": True}}},
            workspace_roots=[str(self.base / "vps_root")],
            workspaces=vps_repos,
        )

        # Create a 2-step plan: step 1 explicitly on Windows (currently offline), step 2 auto (prefers VPS)
        with mock.patch("model_capabilities.resolve_agy_selection", return_value=("gemini-4-neon-medium", "medium")):
            res = self.client.post("/ai/api/plans", headers=self.owner_headers, json={
                "title": "跨裝置接力測試",
                "goal": "先在 Windows 跑第一步，再自動切回 VPS 跑第二步",
                "cwd": str(vps_repo),
                "default_machine": "auto",
                "steps": [
                    {
                        "title": "Windows 本機步驟",
                        "instruction": "執行 Windows 檢查",
                        "model": "gemini-4-neon-medium",
                        "machine": "windows",
                    },
                    {
                        "title": "VPS 自動步驟",
                        "instruction": "接續部署",
                        "model": "gemini-4-neon-medium",
                        "machine": "auto",
                    },
                ],
            })
        self.assertEqual(res.status_code, 200, res.text)
        plan = res.json()
        self.assertEqual(plan["status"], "waiting_device")
        self.assertEqual(plan["steps"][0]["status"], "waiting_device")
        self.assertTrue(plan["sync_branch"].startswith("ai-sync/"))

        # Now Windows comes online via heartbeat -> automatically wakes up step 1 and pairs win_repo cwd!
        hb = self.client.post("/ai/api/agent/heartbeat", headers=self.win_headers, json={
            "platform": "windows",
            "tools": {"tools": {"git": {"available": True}, "gh": {"available": True}, "agy": {"available": True}}},
            "workspace_roots": [str(self.base / "win_root")],
            "workspaces": win_repos,
        })
        self.assertEqual(hb.status_code, 200)

        plan_after = self.client.get(f"/ai/api/plans/{plan['id']}", headers=self.owner_headers).json()
        self.assertEqual(plan_after["status"], "running")
        self.assertEqual(plan_after["steps"][0]["status"], "running")
        self.assertEqual(plan_after["steps"][0]["assigned_machine"], "windows")
        self.assertEqual(plan_after["steps"][0]["assigned_cwd"], str(win_repo.resolve()))

        # Check devices overview pairs both devices for the same repo_key
        overview = self.client.get("/ai/api/devices/overview", headers=self.owner_headers).json()
        self.assertEqual(len(overview["projects"]), 1)
        self.assertEqual(overview["projects"][0]["sync_state"], "synced")
        self.assertIn("vps", overview["projects"][0]["machines"])
        self.assertIn("windows", overview["projects"][0]["machines"])

        # Windows claims task, reports remote ACP request, user answers, Windows finishes -> step 2 auto-launches on VPS!
        claimed = self.client.post("/ai/api/agent/claim", headers=self.win_headers).json()
        self.assertEqual(claimed["id"], plan_after["steps"][0]["task_id"])
        self.assertEqual(claimed["sync_branch"], plan["sync_branch"])

        # Test RemoteACPBackend HTTP endpoints end-to-end
        def api_fn(method, path, body=None):
            if method == "GET":
                r = self.client.get(path, headers=self.win_headers)
            else:
                r = self.client.post(path, headers=self.win_headers, json=body or {})
            r.raise_for_status()
            return r.json()

        backend = self.antigravity.RemoteACPBackend(claimed["id"], api_fn)
        self.assertTrue(backend.heartbeat())
        req_key = backend.save_request("conn-1", "session/request_permission", {
            "sessionId": "sess-1",
            "toolCall": {"title": "Merge sync branch"},
            "options": [{"optionId": "allow", "name": "Allow"}],
        })
        self.assertIsNone(backend.take_answer(req_key, "conn-1"))
        ans = self.client.post(f"/ai/api/acp-requests/{req_key}/answer", headers=self.owner_headers, json={
            "result": {"outcome": {"outcome": "selected", "optionId": "allow"}}
        })
        self.assertEqual(ans.status_code, 200)
        taken = backend.take_answer(req_key, "conn-1")
        self.assertEqual(taken["outcome"]["optionId"], "allow")
        backend.finish_request(req_key, "sent")
        backend.resolve_requests("conn-1")

        # Finish step 1 on Windows -> step 2 should automatically dispatch to VPS ('auto' prefers VPS)
        fin = self.client.post(f"/ai/api/agent/tasks/{claimed['id']}/finish", headers=self.win_headers, json={
            "status": "delivered",
            "output": "Windows step completed cleanly",
            "phase": "done",
        })
        self.assertEqual(fin.status_code, 200)

        plan_step2 = self.client.get(f"/ai/api/plans/{plan['id']}", headers=self.owner_headers).json()
        self.assertEqual(plan_step2["steps"][0]["status"], "completed")
        self.assertEqual(plan_step2["steps"][1]["status"], "running")
        self.assertEqual(plan_step2["steps"][1]["assigned_machine"], "vps")
        self.assertEqual(plan_step2["steps"][1]["assigned_cwd"], str(vps_repo.resolve()))

        # Append a 3rd step and reassign its machine dynamically
        with mock.patch("model_capabilities.resolve_agy_selection", return_value=("gemini-4-neon-medium", "medium")):
            appended = self.client.post(f"/ai/api/plans/{plan['id']}/steps", headers=self.owner_headers, json={
                "steps": [{
                    "title": "動態改派步驟",
                    "instruction": "測試改派裝置",
                    "model": "gemini-4-neon-medium",
                    "machine": "vps",
                }]
            }).json()
        step3_id = appended["steps"][2]["id"]
        reassigned = self.client.post(
            f"/ai/api/plans/{plan['id']}/steps/{step3_id}/machine",
            headers=self.owner_headers,
            json={"machine": "windows"},
        )
        self.assertEqual(reassigned.status_code, 200)
        self.assertEqual(reassigned.json()["steps"][2]["target_machine"], "windows")

    def test_explicit_cwd_overrides_repo_key_and_excludes_release_snapshots(self):
        shared_base = self.base / "shared_base"
        shared_base.mkdir()
        bare, primary, _ = _init_repo_pair(shared_base)
        vps_root = primary.parent
        old_copy = vps_root / "nex11-study"
        _git(self.base, "clone", str(bare), str(old_copy))
        releases_dir = vps_root / "study-releases"
        releases_dir.mkdir()
        release_snap = releases_dir / "04ff47e"
        _git(self.base, "clone", str(bare), str(release_snap))

        # scan_workspaces must exclude *-releases/* snapshots
        scanned = self.git_sync.scan_workspaces([vps_root], max_depth=3)
        scanned_cwds = {r["cwd"] for r in scanned}
        self.assertIn(str(primary.resolve()), scanned_cwds)
        self.assertNotIn(str(release_snap.resolve()), scanned_cwds)

        # Even if stale DB rows exist for old_copy and release_snap with newer timestamps,
        # an explicit plan cwd MUST ALWAYS win over repo_key lookup!
        rk = self.git_sync.inspect_repo(primary)["repo_key"]
        self.db.upsert_machine_sync(
            "vps",
            platform_name="linux",
            tools={"tools": {"git": {"available": True}, "agy": {"available": True}}},
            workspace_roots=[str(vps_root)],
            workspaces=[
                {"cwd": str(release_snap.resolve()), "repo_key": rk, "name": "04ff47e", "branch": "HEAD", "head_sha": "aaa"},
                {"cwd": str(old_copy.resolve()), "repo_key": rk, "name": "nex11-study", "branch": "ai-sync/old", "head_sha": "bbb"},
                {"cwd": str(primary.resolve()), "repo_key": rk, "name": "study", "branch": "main", "head_sha": "ccc"},
            ],
        )
        # Deterministic find_workspace_for_repo also prefers primary main repo over release/old branch
        best = self.db.find_workspace_for_repo("vps", rk)
        self.assertEqual(best["cwd"], str(primary.resolve()))

        with mock.patch("model_capabilities.resolve_agy_selection", return_value=("gemini-4-neon-medium", "medium")):
            res = self.client.post("/ai/api/plans", headers=self.owner_headers, json={
                "title": "明確路徑測試",
                "goal": "必須精準跑在 primary 而不是舊副本",
                "cwd": str(primary),
                "default_machine": "vps",
                "steps": [{
                    "title": "單機 VPS 步驟",
                    "instruction": "檢查正式目錄",
                    "model": "gemini-4-neon-medium",
                    "machine": "vps",
                }],
            })
        self.assertEqual(res.status_code, 200, res.text)
        plan = res.json()
        self.assertEqual(plan["steps"][0]["assigned_cwd"], str(primary.resolve()))
        # Default git_sync_mode=auto on single-VPS plan must NOT create sync_branch!
        self.assertIsNone(plan["sync_branch"])
        self.assertEqual(plan["git_sync_mode"], "auto")

        # Explicit git_sync_mode=always creates sync_branch; plan_only step still skips pre/post git_sync!
        import runner
        with mock.patch("model_capabilities.resolve_agy_selection", return_value=("gemini-4-neon-medium", "medium")):
            res2 = self.client.post("/ai/api/plans", headers=self.owner_headers, json={
                "title": "唯讀跳過同步測試",
                "goal": "驗證 plan_only 絕不注入前置合併",
                "cwd": str(primary),
                "default_machine": "vps",
                "git_sync_mode": "always",
                "steps": [{
                    "title": "唯讀步驟",
                    "instruction": "只讀取不修改",
                    "model": "gemini-4-neon-medium",
                    "mode": "plan",
                    "machine": "vps",
                }],
            })
        self.assertEqual(res2.status_code, 200, res2.text)
        plan2 = res2.json()
        self.assertTrue(plan2["sync_branch"].startswith("ai-sync/"))
        task_id = plan2["steps"][0]["task_id"]
        with mock.patch("git_sync.prepare_sync_state") as pre_mock, \
             mock.patch("git_sync.commit_and_push_sync") as post_mock, \
             mock.patch("antigravity_hub.is_available", return_value=False), \
             mock.patch("antigravity.run", return_value=("plan ok", "sess-ro-1")):
            out, sid = runner.run_ai(task_id, "agy", "只讀取不修改", str(primary), None)
        self.assertEqual((out, sid), ("plan ok", "sess-ro-1"))
        pre_mock.assert_not_called()
        post_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
