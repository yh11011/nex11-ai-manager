"""Claim VPS tasks and start each one in a separate user-systemd service."""
from __future__ import annotations

import os
import subprocess
import sys
import time

import db
import git_sync
import plans
import quota
import workflows
import conversations
import terminals
import workspaces


def sync_vps_workspaces(roots: list[str] | None = None):
    scan_roots = roots or [os.environ.get("AI_MANAGER_PROJECT_ROOT", "/home/ubuntu/nex11")]
    tools = git_sync.check_tools()
    repos = git_sync.scan_workspaces(scan_roots)
    running = db.one("SELECT id FROM tasks WHERE machine='vps' AND status='running' ORDER BY updated_at DESC LIMIT 1")
    db.upsert_machine_sync(
        "vps",
        platform_name=tools.get("platform", "linux"),
        tools=tools,
        workspace_roots=scan_roots,
        workspaces=repos,
        active_task_id=running["id"] if running else None,
    )


def unit_name(task_id, attempts):
    return f"ai-job-{task_id}-{attempts}.service"


def unit_active(task_id):
    row = db.one("SELECT attempts FROM tasks WHERE id=?", (task_id,))
    names = [f"ai-job-{task_id}.service"]  # Include workers launched before this change.
    if row:
        names.append(unit_name(task_id, row["attempts"]))
    result = subprocess.run(["systemctl", "--user", "is-active", *names],
                            capture_output=True, text=True, timeout=8)
    return any(state in {"active", "activating"} for state in result.stdout.splitlines())


def reconcile():
    for task in db.stale():
        if db.one("SELECT task_id FROM conversations WHERE task_id=?", (task["id"],)):
            continue
        if task["machine"] == "vps" and (unit_active(task["id"]) or terminals.running(task["id"])):
            continue
        try:
            if db.plan_step_for_task(task["id"]):
                db.update(task["id"], task["version"], status="paused", lease_owner=None,
                          lease_until=None, error="Antigravity 執行程序中斷；請確認工作區狀態後再重試步驟")
                db.expire_acp_requests(task["id"])
                db.event(task["id"], "recovery_required", "已停止自動重跑，等待確認後重試步驟")
                continue
            if db.workbench_for_task(task['id']):
                db.update(task['id'], task['version'], status='paused', lease_owner=None,
                          lease_until=None, error='工作程序中斷，結果可能不明；須核對原生對話與檔案後再決定是否重試')
                db.expire_workbench_requests(task['id'])
                db.event(task['id'], 'recovery_required', '已停止自動重跑，等待統籌核對')
                continue
            db.update(task["id"], task["version"], status="queued", lease_owner=None,
                      lease_until=None, error="執行程序中斷；恢復前將重新檢查工作狀態")
            conversations.release(task["id"])
            db.event(task["id"], "recovered", "偵測到執行程序中斷，已重新排隊")
        except ValueError:
            pass

    for lock in db.many("SELECT l.task_id FROM workspace_locks l JOIN tasks t ON t.id=l.task_id "
                        "WHERE t.status!='running' AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.task_id=t.id)"):
        membership = db.workbench_for_task(lock['task_id'])
        if membership and membership['terminal_task_id'] == lock['task_id']:
            continue
        if membership:
            task = db.one('SELECT ai_pid FROM tasks WHERE id=?', (lock['task_id'],))
            if task and task['ai_pid']:
                try:
                    os.kill(task['ai_pid'], 0)
                    continue  # An unverified survivor must not overlap a retry.
                except ProcessLookupError:
                    pass
        if not unit_active(lock["task_id"]) and not terminals.running(lock["task_id"]):
            conversations.release(lock["task_id"])


def launch(task):
    here = os.path.dirname(os.path.abspath(__file__))
    command = ["systemd-run", "--user", "--collect", "--unit=" + unit_name(task["id"], task["attempts"]),
               f"--setenv=AI_MANAGER_DATA={db.DATA_DIR}",
               "--setenv=PATH=" + os.environ.get("PATH", ""),
               "--property=Restart=no", sys.executable, os.path.join(here, "runner.py"), task["id"]]
    extra_env = [f"--setenv=AI_MANAGER_MAX_CONCURRENCY={db.max_concurrency()}"]
    for env_key in ("AI_MANAGER_HUB_BRIDGE", "AI_MANAGER_HUB_BRIDGE_SOCK", "AI_MANAGER_HUB_STRICT_SANDBOX"):
        if os.environ.get(env_key):
            extra_env.append(f"--setenv={env_key}={os.environ[env_key]}")
    command[3:3] = ["--property=KillMode=process", "--property=UMask=0077", *extra_env]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        db.event(task["id"], "launch_error", result.stderr[-3000:])
        try:
            db.finish(task["id"], f"runner:{task['id']}", "paused", error=result.stderr[-3000:])
        except ValueError:
            pass


def tick():
    reconcile()
    terminals.cleanup()
    conversations.sweep()
    plans.advance_plans()
    workflows.advance_projects()
    import workbench
    workbench.tick()
    workflows.tick_schedules()
    due = db.one("SELECT * FROM tasks WHERE machine='vps' AND status='waiting_quota' AND resume_at<=? ORDER BY created_at LIMIT 1", (db.now(),))
    if due:
        try:
            reset = quota.next_reset(quota.read())
            if reset:
                db.update(due["id"], due["version"], resume_at=reset)
        except Exception as exc:
            db.update(due["id"], due["version"], resume_at=db.now() + 300)
            db.event(due["id"], "quota_probe", f"額度查詢暫時失敗：{exc}")
    for _ in range(db.max_concurrency()):
        task = None
        if not db.available_slots():
            # Persist why due jobs are waiting without creating needless worktrees.
            with db.connect() as conn:
                conn.execute("UPDATE tasks SET queue_reason=? WHERE machine='vps' AND status='queued'", (f"並行上限 {db.max_concurrency()} 已滿",))
            break
        for candidate in db.many("SELECT id FROM tasks WHERE machine='vps' AND (status='queued' OR (status IN ('waiting_quota','upload_pending') AND resume_at<=?)) AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.task_id=tasks.id) ORDER BY created_at,id", (db.now(),)):
            try:
                workspaces.prepare(candidate["id"])
            except Exception as exc:
                with db.connect() as conn:
                    conn.execute("UPDATE tasks SET queue_reason=? WHERE id=?", (str(exc)[-1500:], candidate["id"]))
            task = db.claim("vps", "pending")
            if task:
                break
        if not task:
            break
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET lease_owner=? WHERE id=? AND lease_owner='pending'",
                         (f"runner:{task['id']}", task["id"]))
        launch(task)


def main():
    db.init()
    for current in db.many("SELECT task_id FROM conversations WHERE state!='closed'"):
        if terminals.pane(current["task_id"]):
            terminals.record(current["task_id"])
    import threading
    import tool_inventory
    def refresh_tools():
        while True:
            try:
                db.save_tool_inventory('vps', tool_inventory.generate(db.DATA_DIR / 'tools'))
            except Exception as exc:
                print(f'tool inventory error: {exc}', file=sys.stderr, flush=True)
            time.sleep(900)
    threading.Thread(target=refresh_tools, daemon=True).start()
    def refresh_vps_sync():
        while True:
            try:
                sync_vps_workspaces()
            except Exception as exc:
                print(f"vps workspace sync error: {exc}", file=sys.stderr, flush=True)
            time.sleep(20)
    threading.Thread(target=refresh_vps_sync, daemon=True).start()
    while True:
        try:
            tick()
        except Exception as exc:
            print(f"scheduler error: {exc}", file=sys.stderr, flush=True)
        time.sleep(3)


if __name__ == "__main__":
    main()
