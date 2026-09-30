"""Claim VPS tasks and start each one in a separate user-systemd service."""
from __future__ import annotations

import os
import subprocess
import sys
import time

import db
import quota
import workflows


def unit_active(task_id):
    result = subprocess.run(["systemctl", "--user", "is-active", f"ai-job-{task_id}.service"],
                            capture_output=True, text=True, timeout=8)
    return result.stdout.strip() in {"active", "activating"}


def reconcile():
    for task in db.stale():
        if task["machine"] == "vps" and unit_active(task["id"]):
            continue
        try:
            db.update(task["id"], task["version"], status="queued", lease_owner=None,
                      lease_until=None, error="執行程序中斷；恢復前將重新檢查工作狀態")
            db.event(task["id"], "recovered", "偵測到執行程序中斷，已重新排隊")
        except ValueError:
            pass


def launch(task):
    here = os.path.dirname(os.path.abspath(__file__))
    command = ["systemd-run", "--user", "--collect", f"--unit=ai-job-{task['id']}",
               f"--setenv=AI_MANAGER_DATA={db.DATA_DIR}",
               "--setenv=PATH=/home/ubuntu/.npm-global/bin:/home/ubuntu/.local/bin:/usr/local/bin:/usr/bin:/bin",
               "--property=Restart=no", sys.executable, os.path.join(here, "runner.py"), task["id"]]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        db.event(task["id"], "launch_error", result.stderr[-3000:])
        db.finish(task["id"], f"runner:{task['id']}", "paused", error=result.stderr[-3000:])


def tick():
    reconcile()
    workflows.advance_projects()
    workflows.tick_schedules()
    running = db.one("SELECT id FROM tasks WHERE machine='vps' AND status='running' LIMIT 1")
    if running:
        return
    due = db.one("SELECT * FROM tasks WHERE machine='vps' AND status='waiting_quota' AND resume_at<=? ORDER BY created_at LIMIT 1", (db.now(),))
    if due:
        try:
            reset = quota.next_reset(quota.read())
            if reset:
                db.update(due["id"], due["version"], resume_at=reset)
                return
        except Exception as exc:
            db.update(due["id"], due["version"], resume_at=db.now() + 300)
            db.event(due["id"], "quota_probe", f"額度查詢暫時失敗：{exc}")
            return
    task = db.claim("vps", "pending")
    if not task:
        return
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET lease_owner=? WHERE id=? AND lease_owner='pending'",
                     (f"runner:{task['id']}", task["id"]))
    launch(task)


def main():
    db.init()
    while True:
        try:
            tick()
        except Exception as exc:
            print(f"scheduler error: {exc}", file=sys.stderr, flush=True)
        time.sleep(3)


if __name__ == "__main__":
    main()
