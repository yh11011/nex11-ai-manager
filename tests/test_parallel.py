import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import db
import conversations
import scheduler
import terminals
import workspaces


class ParallelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_data, self.old_path = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = self.root / "data"
        db.DB_PATH = db.DATA_DIR / "tasks.sqlite3"
        self.env = mock.patch.dict(os.environ, {"AI_MANAGER_MAX_CONCURRENCY": "2", "AI_MANAGER_WORKTREE_ROOT": str(self.root / "isolated")})
        self.env.start()
        db.init()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        workspaces.git(self.repo, "init", "-b", "main")
        (self.repo / "file.txt").write_text("base")
        workspaces.git(self.repo, "add", "file.txt")
        workspaces.git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@localhost", "commit", "-m", "base")

    def tearDown(self):
        self.env.stop()
        db.DATA_DIR, db.DB_PATH = self.old_data, self.old_path
        self.temp.cleanup()

    def task(self, cwd=None, interactive=False):
        return db.create_task("Test", "No external writes", "vps", "codex", str(cwd or self.repo), backup=False, interactive=interactive)

    def test_same_git_cwd_isolated_persistent_and_source_untouched(self):
        first, second = self.task(), self.task()
        self.assertEqual(db.claim("vps", "one")["id"], first["id"])
        (self.repo / "file.txt").write_text("source dirty")
        workspaces.prepare(second["id"])
        isolated = db.claim("vps", "two")
        self.assertEqual(isolated["id"], second["id"])
        path = Path(isolated["execution_cwd"])
        self.assertEqual((path / "file.txt").read_text(), "base")
        (path / "file.txt").write_text("isolated edit")
        workspaces.prepare(second["id"])
        self.assertEqual((path / "file.txt").read_text(), "isolated edit")
        self.assertEqual((self.repo / "file.txt").read_text(), "source dirty")
        self.assertNotEqual(workspaces.git(path, "branch", "--show-current"), workspaces.git(self.repo, "branch", "--show-current"))
        db.finish(second["id"], "two", "paused")
        row = db.one("SELECT * FROM tasks WHERE id=?", (second["id"],))
        db.update(second["id"], row["version"], status="queued")
        self.assertEqual(db.claim("vps", "retry")["execution_cwd"], str(path))

    def test_atomic_limit_includes_conversation_and_concurrent_claims(self):
        chat = self.task(interactive=True)
        with db.connect() as conn:
            self.assertTrue(db.acquire_workspace(conn, chat["id"], str(self.repo)))
        tasks = []
        for index in range(3):
            cwd = self.root / str(index)
            cwd.mkdir()
            tasks.append(self.task(cwd))
        with ThreadPoolExecutor(max_workers=3) as pool:
            claimed = list(pool.map(lambda owner: db.claim("vps", owner), ["one", "two", "three"]))
        self.assertEqual(sum(row is not None for row in claimed), 1)
        self.assertEqual(len(db.many("SELECT * FROM workspace_locks")), 2)
        self.assertTrue(any('並行上限' in (row['queue_reason'] or '') for row in db.many("SELECT * FROM tasks")))

    def test_existing_thread_never_relocated_and_non_git_keeps_lock(self):
        first = self.task()
        db.claim("vps", "one")
        second = self.task()
        db.update(second["id"], second["version"], thread_codex="existing")
        workspaces.prepare(second["id"])
        self.assertIsNone(db.one("SELECT execution_cwd FROM tasks WHERE id=?", (second["id"],))["execution_cwd"])
        self.assertIsNone(db.claim("vps", "two"))
        non_git = self.root / "non-git"
        non_git.mkdir()
        a, b = self.task(non_git), self.task(non_git)
        db.finish(first["id"], "one", "delivered")
        with db.connect() as conn:
            db.acquire_workspace(conn, a["id"], str(non_git))
        workspaces.prepare(b["id"])
        self.assertIsNone(db.one("SELECT execution_cwd FROM tasks WHERE id=?", (b["id"],))["execution_cwd"])

    def test_git_sibling_directories_share_index_and_are_isolated(self):
        for name in ('a', 'b'):
            (self.repo / name).mkdir()
            (self.repo / name / 'file.txt').write_text('base')
        workspaces.git(self.repo, 'add', 'a', 'b')
        workspaces.git(self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@localhost', 'commit', '-m', 'subdirs')
        first = self.task(self.repo / 'a')
        second = self.task(self.repo / 'b')
        db.claim('vps', 'one')
        self.assertIsNone(db.claim('vps', 'two'))
        workspaces.prepare(second['id'])
        isolated = db.claim('vps', 'two')
        self.assertEqual(Path(isolated['execution_cwd']).name, 'b')
        self.assertNotEqual(db.workspace_path(isolated['execution_cwd']), str(self.repo))

    def test_stale_live_tmux_not_replayed_without_systemd(self):
        task = self.task()
        db.claim("vps", "one", lease_seconds=-1)
        with mock.patch('scheduler.unit_active', return_value=False), mock.patch('terminals.running', return_value=True):
            scheduler.reconcile()
        self.assertEqual(db.one("SELECT status FROM tasks")["status"], "running")

    def test_retention_never_kills_live_pane_or_conversation(self):
        dead, live, chat = self.task(), self.task(), self.task(interactive=True)
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='delivered',runtime_finished_at=1")
        with mock.patch('terminals.pane', side_effect=lambda task_id: {'pane_dead': task_id == dead['id']}), mock.patch('terminals.tmux') as command:
            terminals.cleanup()
        self.assertEqual(command.call_count, 1)
        self.assertEqual(command.call_args.args[0], dead['id'])

    def test_interactive_isolated_controller_and_hook_use_effective_cwd(self):
        first = self.task()
        db.claim("vps", "one")
        chat = self.task(interactive=True)
        workspaces.prepare(chat["id"])
        controller = conversations.Controller(chat["id"])
        row = db.one("SELECT * FROM tasks WHERE id=?", (chat["id"],))
        self.assertEqual(controller.task["cwd"], row["execution_cwd"])
        with db.connect() as conn:
            self.assertTrue(db.acquire_workspace(conn, chat["id"], controller.task["cwd"]))

    def test_ancestor_unborn_home_git_does_not_expand_lock_scope(self):
        import git_sync
        import hub_bridge
        fake_home = self.root / "fake-home"
        tools = fake_home / "nex11" / "tools"
        sibling = fake_home / "nex11" / "ai-manager"
        tools.mkdir(parents=True)
        sibling.mkdir(parents=True)
        workspaces.git(fake_home, "init", "-b", "master")
        # Simulate HOME containing an unborn .git (like /home/ubuntu/.git)
        with mock.patch.object(Path, "home", return_value=fake_home):
            self.assertEqual(db.workspace_root_and_state(str(tools)), (str(tools.resolve()), "none"))
            self.assertEqual(db.workspace_path(str(tools)), str(tools.resolve()))
            self.assertIsNone(git_sync.inspect_repo(tools))
            self.assertEqual(hub_bridge._is_git_repo(tools), (False, ""))
            first = self.task(sibling)
            second = self.task(tools)
            self.assertEqual(db.claim("vps", "one")["id"], first["id"])
            self.assertEqual(db.claim("vps", "two")["id"], second["id"])

    def test_managed_isolated_workspace_does_not_collide_with_parent_project(self):
        parent = db.DATA_DIR.parent
        parent.mkdir(parents=True, exist_ok=True)
        scratch = db.DATA_DIR / "plan-workspaces" / "abc12345"
        scratch.mkdir(parents=True)
        self.assertFalse(db.workspace_conflicts(str(parent), str(scratch)))
        self.assertTrue(db.workspace_conflicts(str(scratch), str(scratch)))
        self.assertTrue(db.workspace_conflicts(str(scratch), str(scratch / "sub")))
        first = self.task(parent)
        second = self.task(scratch)
        self.assertEqual(db.claim("vps", "one")["id"], first["id"])
        self.assertEqual(db.claim("vps", "two")["id"], second["id"])

    def test_read_only_tasks_run_in_parallel_and_respect_concurrency_limit(self):
        non_git = self.root / "readonly-dir"
        non_git.mkdir()
        r1 = db.create_task("R1", "Analyze", "vps", "agy", str(non_git), plan_only=True, backup=False)
        r2 = db.create_task("R2", "Analyze", "vps", "agy", str(non_git), plan_only=True, backup=False)
        r3 = db.create_task("R3", "Analyze", "vps", "agy", str(non_git), plan_only=True, backup=False)
        c1 = db.claim("vps", "one")
        c2 = db.claim("vps", "two")
        self.assertEqual({c1["id"], c2["id"]}, {r1["id"], r2["id"]})
        self.assertIsNone(c1["execution_cwd"])
        self.assertIsNone(c2["execution_cwd"])
        modes = {r["task_id"]: r["lock_mode"] for r in db.many("SELECT task_id, lock_mode FROM workspace_locks")}
        self.assertEqual(modes, {r1["id"]: "read", r2["id"]: "read"})
        # Concurrency limit (2) still throttles the third read-only task.
        self.assertIsNone(db.claim("vps", "three"))
        self.assertIn("並行上限", db.one("SELECT queue_reason FROM tasks WHERE id=?", (r3["id"],))["queue_reason"])

    def test_read_only_task_runs_alongside_write_task_same_dir(self):
        non_git = self.root / "shared-dir"
        non_git.mkdir()
        writer = db.create_task("W", "Write", "vps", "codex", str(non_git), plan_only=False, backup=False)
        reader = db.create_task("R", "Plan", "vps", "agy", str(non_git), plan_only=True, backup=False)
        c_writer = db.claim("vps", "w")
        workspaces.prepare(reader["id"])
        c_reader = db.claim("vps", "r")
        self.assertEqual(c_writer["id"], writer["id"])
        self.assertEqual(c_reader["id"], reader["id"])
        self.assertIsNone(c_reader["execution_cwd"])

    def test_different_projects_parallel_and_no_head_of_line_blocking(self):
        proj_a = self.root / "proj-a"
        proj_b = self.root / "proj-b"
        proj_a.mkdir()
        proj_b.mkdir()
        a1 = self.task(proj_a)
        a2 = self.task(proj_a)
        b1 = self.task(proj_b)
        self.assertEqual(db.claim("vps", "a1")["id"], a1["id"])
        # Order: a2 is ahead of b1 in queue; scheduler.tick() must start b1 without losing a2's explicit reason.
        launched = []
        with mock.patch("scheduler.unit_active", return_value=False), \
             mock.patch("terminals.running", return_value=False), \
             mock.patch("terminals.cleanup"), \
             mock.patch("conversations.sweep"), \
             mock.patch("plans.advance_plans"), \
             mock.patch("workflows.advance_projects"), \
             mock.patch("workflows.tick_schedules"), \
             mock.patch("workbench.tick"), \
             mock.patch("scheduler.launch", side_effect=lambda t: launched.append(t["id"])):
            scheduler.tick()
        self.assertEqual(launched, [b1["id"]])
        reason = db.one("SELECT queue_reason FROM tasks WHERE id=?", (a2["id"],))["queue_reason"]
        self.assertIn("無法隔離非 Git 目錄", reason)
        self.assertIn(a1["id"], reason)

    def test_unborn_git_repo_reports_clear_reason_without_exception(self):
        unborn = self.root / "unborn-repo"
        unborn.mkdir()
        workspaces.git(unborn, "init", "-b", "main")
        first = self.task(unborn)
        second = self.task(unborn)
        self.assertEqual(db.claim("vps", "one")["id"], first["id"])
        workspaces.prepare(second["id"])
        row = db.one("SELECT execution_cwd, queue_reason FROM tasks WHERE id=?", (second["id"],))
        self.assertIsNone(row["execution_cwd"])
        self.assertIn("尚無初始 commit", row["queue_reason"])
        self.assertIn(first["id"], row["queue_reason"])

    def test_reconcile_reclaims_orphan_and_zombie_locks_but_preserves_finalize_failed(self):
        import plans
        # 1. Orphan lock (no task row)
        with db.connect() as conn:
            conn.execute("INSERT INTO workspace_locks(task_id,cwd,acquired_at,lock_mode) VALUES ('dead000000000000',?,?, 'write')",
                         (str(self.repo), 1))
        # 2. Zombie interrupted conversation lock (paused, inactive, past grace period)
        zombie = self.task(interactive=True)
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='paused', updated_at=? WHERE id=?", (db.now() - 600, zombie["id"]))
            conn.execute("UPDATE conversations SET state='interrupted', runtime_state='running' WHERE task_id=?", (zombie["id"],))
            conn.execute("INSERT INTO workspace_locks(task_id,cwd,acquired_at,lock_mode) VALUES (?,?,?, 'write')",
                         (zombie["id"], str(self.repo), db.now() - 600))
        # 3. Recovery lock (runtime_state='finalize_failed') MUST be preserved
        recovery = self.task(interactive=True)
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='paused', updated_at=? WHERE id=?", (db.now() - 600, recovery["id"]))
            conn.execute("UPDATE conversations SET state='interrupted', runtime_state='finalize_failed' WHERE task_id=?", (recovery["id"],))
            conn.execute("INSERT INTO workspace_locks(task_id,cwd,acquired_at,lock_mode) VALUES (?,?,?, 'write')",
                         (recovery["id"], str(self.repo), db.now() - 600))
        # 4. Non-conversation delivered lock
        done = self.task()
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='delivered' WHERE id=?", (done["id"],))
            conn.execute("INSERT INTO workspace_locks(task_id,cwd,acquired_at,lock_mode) VALUES (?,?,?, 'write')",
                         (done["id"], str(self.repo), db.now() - 600))
        with mock.patch("scheduler.unit_active", return_value=False), \
             mock.patch("terminals.running", return_value=False), \
             mock.patch("conversations.active", return_value=False):
            scheduler.reconcile()
        remaining = {r["task_id"] for r in db.many("SELECT task_id FROM workspace_locks")}
        self.assertEqual(remaining, {recovery["id"]})
        zombie_events = db.many("SELECT kind FROM events WHERE task_id=?", (zombie["id"],))
        self.assertIn("lock_reclaimed", [e["kind"] for e in zombie_events])
        # 5. plans.cancel_plan clears backing task lock
        plan_dir = self.root / "plan-dir"
        plan_dir.mkdir()
        with mock.patch("plans._notify"):
            plan = plans.create_plan(
                title="Cancel Test", goal="Check lock cleanup", cwd=str(plan_dir),
                steps=[{"title": "Step 1", "instruction": "Run", "model": "gemini-4-neon-medium"}],
            )
            step_task_id = plan["steps"][0]["task_id"]
            with db.connect() as conn:
                conn.execute("INSERT INTO workspace_locks(task_id,cwd,acquired_at,lock_mode) VALUES (?,?,?, 'write')",
                             (step_task_id, str(plan_dir), db.now()))
            plans.cancel_plan(plan["id"])
        self.assertIsNone(db.one("SELECT * FROM workspace_locks WHERE task_id=?", (step_task_id,)))


if __name__ == '__main__':
    unittest.main()
