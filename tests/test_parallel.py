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


if __name__ == '__main__':
    unittest.main()
