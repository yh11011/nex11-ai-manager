"""Real tmux + user-systemd execution with isolated data and a local mock CLI.

Run: .venv/bin/python tests/parallel_smoke.py --live
No AI calls, production data, GitHub writes, or production service restarts.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def wait_for(test, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = test()
        if value:
            return value
        time.sleep(.2)
    raise AssertionError("Timed out waiting for isolated workers")


def main():
    if "--live" not in sys.argv:
        raise SystemExit("Pass --live to test real tmux and user-systemd with a mock CLI")
    with tempfile.TemporaryDirectory(prefix="ai-parallel-smoke-") as tmp:
        root = Path(tmp)
        os.environ["AI_MANAGER_DATA"] = str(root / "data")
        os.environ["AI_MANAGER_MAX_CONCURRENCY"] = "2"
        os.environ["AI_MANAGER_WORKTREE_ROOT"] = str(root / "isolated")
        import db
        import scheduler
        import terminals
        import workspaces
        from conversations import location
        db.init()
        mock_bin = root / "bin"
        mock_bin.mkdir()
        mock_cli = mock_bin / "codex"
        mock_cli.write_text("#!/usr/bin/env python3\nimport json,sys,time\nfrom pathlib import Path\nsys.stdin.read()\n"
                            "print(json.dumps({'type':'thread.started','thread_id':'mock-'+Path.cwd().name}),flush=True)\n"
                            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'[進度:實作] Mock worker active'}}),flush=True)\n"
                            f"while not Path({str(root / 'release')!r}).exists(): time.sleep(.1)\n"
                            "Path('result.txt').write_text('isolated worker result')\n"
                            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'Mock result verified'}}),flush=True)\n"
                            "print(json.dumps({'type':'turn.completed'}),flush=True)\n")
        mock_cli.chmod(0o755)
        os.environ["PATH"] = str(mock_bin) + os.pathsep + os.environ["PATH"]
        repo = root / "repo"
        repo.mkdir()
        workspaces.git(repo, "init", "-b", "main")
        (repo / "base.txt").write_text("base")
        workspaces.git(repo, "add", "base.txt")
        workspaces.git(repo, "-c", "user.name=Smoke", "-c", "user.email=smoke@localhost", "commit", "-m", "base")
        tasks = [db.create_task("Smoke", "Mock execution only", "vps", "codex", str(repo), backup=False) for _ in range(3)]
        try:
            first = db.claim("vps", f"runner:{tasks[0]['id']}")
            scheduler.launch(first)
            workspaces.prepare(tasks[1]["id"])
            second = db.claim("vps", f"runner:{tasks[1]['id']}")
            assert second["id"] == tasks[1]["id"]
            scheduler.launch(second)
            assert db.claim("vps", "overflow") is None

            def both_running():
                rows = db.many("SELECT * FROM tasks WHERE status='running'")
                if len(rows) == 2 and all(r["ai_pid"] and terminals.running(r["id"]) for r in rows):
                    return rows
            rows = wait_for(both_running)
            proof = []
            for row in rows:
                task_id = row["id"]
                assert scheduler.unit_active(task_id)
                listed = terminals.tmux(task_id, "list-sessions", "-F", "#{session_name}").stdout.strip()
                assert listed == f"ai-task-{task_id}"
                # Attach a real client through a PTY, then detach without stopping the AI.
                import pty
                master, slave = pty.openpty()
                env = dict(os.environ, TERM="xterm-256color")
                client = subprocess.Popen(["tmux", "-S", str(location(task_id) / "tmux.sock"), "attach", "-t", listed], stdin=slave, stdout=slave, stderr=slave, env=env)
                os.close(slave)
                time.sleep(.3)
                assert client.poll() is None
                os.write(master, b"\x02d")
                client.wait(timeout=5)
                os.close(master)
                capture = terminals.tmux(task_id, "capture-pane", "-p", "-t", "=" + listed + ":0.0").stdout
                assert "Mock worker active" in capture
                proof.append({"task_id": task_id, "status": row["status"], "tmux_session": listed,
                              "worker_pid": row["worker_pid"], "ai_pid": row["ai_pid"],
                              "execution_cwd": row["execution_cwd"] or row["cwd"], "attach_verified": True})
            # Cancel one worker while the second remains alive; process tree must stop.
            canceled = db.one("SELECT * FROM tasks WHERE id=?", (tasks[0]["id"],))
            canceled_pid = canceled["ai_pid"]
            db.update(canceled["id"], canceled["version"], status="canceled")
            wait_for(lambda: not terminals.running(canceled["id"]))
            assert not Path(f"/proc/{canceled_pid}").exists()
            assert terminals.running(second["id"])
            assert not (repo / "result.txt").exists()
            (root / "release").touch()
            wait_for(lambda: db.one("SELECT status FROM tasks WHERE id=?", (second["id"],))["status"] == "delivered")
            wait_for(lambda: not terminals.running(second["id"]))
            assert terminals.pane(second["id"])["pane_dead"]
            assert (Path(second["execution_cwd"]) / "result.txt").exists()
            assert not (repo / "result.txt").exists()
            # Retry in the same retained pane, directory, branch and stable name.
            row = db.one("SELECT * FROM tasks WHERE id=?", (second["id"],))
            db.update(row["id"], row["version"], status="queued", phase="work")
            # Direct SQL is confined to this temporary test DB.
            with db.connect() as conn:
                conn.execute("UPDATE tasks SET created_at=0 WHERE id=?", (row["id"],))
            retry = db.claim("vps", f"runner:{row['id']}")
            assert retry["execution_cwd"] == second["execution_cwd"]
            wait_for(lambda: not scheduler.unit_active(retry["id"]))
            scheduler.launch(retry)
            wait_for(lambda: db.one("SELECT status FROM tasks WHERE id=?", (retry["id"],))["status"] == "delivered")
            assert db.one("SELECT tmux_session FROM tasks WHERE id=?", (retry["id"],))["tmux_session"] == f"ai-task-{retry['id']}"
            wait_for(lambda: not terminals.running(retry["id"]))
            (root / "release").unlink()
            third = db.claim("vps", f"runner:{tasks[2]['id']}")
            scheduler.launch(third)
            third_row = wait_for(lambda: (lambda row: row if row['ai_pid'] and terminals.running(row['id']) else None)(db.one('SELECT * FROM tasks WHERE id=?', (third['id'],))))
            terminals.tmux(third['id'], 'send-keys', '-t', '=' + terminals.identity(third['id'])[0] + ':0.0', 'C-c')
            wait_for(lambda: db.one('SELECT status FROM tasks WHERE id=?', (third['id'],))['status'] == 'paused')
            assert not Path(f"/proc/{third_row['ai_pid']}").exists()
            print(json.dumps({"parallel": proof, "third_task_queued_at_limit": True, "cancel_isolated": True,
                              "output_retained": True, "same_session_retry": True, "source_untouched": True,
                              "manual_ctrl_c_stops_ai": True}, indent=2))
        finally:
            (root / "release").touch()
            for task in tasks:
                from runner import stop_ai
                stop_ai(db.one("SELECT ai_pid FROM tasks WHERE id=?", (task["id"],))["ai_pid"])
                terminals.tmux(task["id"], "kill-server", check=False)
                for attempt in (1, 2):
                    subprocess.run(["systemctl", "--user", "stop", scheduler.unit_name(task['id'], attempt)], capture_output=True)
            for task in tasks:
                import shutil
                shutil.rmtree(location(task["id"]), ignore_errors=True)


if __name__ == "__main__":
    main()
