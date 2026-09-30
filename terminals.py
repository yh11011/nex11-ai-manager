"""Per-task tmux sessions, retained batch output and process diagnostics."""
import os
import shlex
import subprocess
import sys
import time

import db


def identity(task_id):
    from conversations import location
    return f"ai-task-{task_id}", str(location(task_id) / "tmux.sock")


def tmux(task_id, *args, check=True):
    _, socket = identity(task_id)
    return subprocess.run(["tmux", "-S", socket, *args], capture_output=True, text=True, timeout=5, check=check)


def pane(task_id):
    name, socket = identity(task_id)
    if not os.path.exists(socket):
        return None
    try:
        result = tmux(task_id, "display-message", "-p", "-t", "=" + name + ":0.0", "#{pane_pid} #{pane_dead} #{pane_dead_status}", check=False)
        if result.returncode:
            return None
        fields = result.stdout.split()
        if len(fields) < 2:
            return None
        return {"pane_pid": int(fields[0]), "pane_dead": fields[1] == "1",
                "exit_code": int(fields[2]) if len(fields) > 2 else None}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def running(task_id):
    state = pane(task_id)
    return bool(state and not state["pane_dead"])


def record(task_id):
    name, socket = identity(task_id)
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET tmux_session=?,tmux_socket=? WHERE id=?", (name, socket, task_id))


def detail(task):
    result = dict(task)
    if task["machine"] != "vps":
        return result
    name, socket = identity(task["id"])
    state = pane(task["id"])
    result.update(tmux_session=task.get("tmux_session") or (name if state else None),
                  tmux_socket=socket, terminal_alive=state is not None,
                  pane=state, max_concurrency=db.max_concurrency(),
                  attach_command=shlex.join(["tmux", "-S", socket, "attach", "-t", name]))
    if task.get("lease_owner"):
        from scheduler import unit_name
        result["worker_unit"] = unit_name(task["id"], task["attempts"])
    elif task.get("interactive"):
        result["worker_unit"] = f"ai-chat-controller-{task['id']}.service"
        result["controller_seen"] = db.one("SELECT controller_seen FROM conversations WHERE task_id=?", (task["id"],))["controller_seen"]
    return result


def batch(task_id):
    from pathlib import Path
    from conversations import location
    record(task_id)
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    name, _ = identity(task_id)
    path = location(task_id)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    current = pane(task_id)
    if current and not current["pane_dead"]:
        raise RuntimeError("Existing task pane is still running; refusing duplicate execution")
    config = path / "tmux.conf"
    config.write_text("set -g remain-on-exit on\nset -g history-limit 50000\n")
    argv = [sys.executable, "-u", str(Path(__file__).with_name("runner.py")), "--pane", task_id]
    cwd = task["execution_cwd"] or task["cwd"]
    if current:
        tmux(task_id, "respawn-pane", "-t", "=" + name + ":0.0", "-c", cwd, shlex.join(argv))
    else:
        _, socket = identity(task_id)
        subprocess.run(["tmux", "-f", str(config), "-S", socket, "new-session", "-d", "-s", name,
                        "-c", cwd, shlex.join(argv)], check=True, capture_output=True, timeout=10)
    db.event(task_id, "terminal", f"SSH 接手：{detail(task)['attach_command']}")
    while running(task_id):
        time.sleep(1)
    # Unexpected manual pane termination must not leave a live provider orphan.
    latest = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if latest["attempts"] == task["attempts"]:
        from runner import stop_ai
        stop_ai(latest["ai_pid"])
        if latest["status"] == "running":
            try:
                db.finish(task_id, f"runner:{task_id}", "paused", latest["output"], error="tmux 執行程序已結束；請診斷後恢復")
            except ValueError:
                pass
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET worker_pid=NULL,ai_pid=NULL,runtime_finished_at=COALESCE(runtime_finished_at,?) WHERE id=? AND attempts=?", (db.now(), task_id, task["attempts"]))
            conn.execute("DELETE FROM workspace_locks WHERE task_id=? AND EXISTS (SELECT 1 FROM tasks WHERE id=? AND attempts=? AND status!='running')", (task_id, task_id, task["attempts"]))


def cleanup():
    retention = max(60, int(os.environ.get("AI_MANAGER_TMUX_RETENTION_SECONDS", "86400")))
    for task in db.many("SELECT * FROM tasks WHERE runtime_finished_at<? AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.task_id=tasks.id)", (db.now() - retention,)):
        state = pane(task["id"])
        if state and state["pane_dead"] and task["status"] != "running":
            tmux(task["id"], "kill-session", "-t", "=" + identity(task["id"])[0], check=False)
