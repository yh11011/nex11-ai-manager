"""Isolate overlapping new Git jobs without moving existing AI threads."""
from pathlib import Path
import subprocess

import db


def git(cwd, *args):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-1500:] or "Git workspace unavailable")
    return result.stdout.strip()


def prepare(task_id):
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if task["machine"] != "vps" or task["execution_cwd"] or task["attempts"] or task["thread_codex"] or task["thread_agy"]:
        return
    conflicts = db.many("SELECT cwd FROM workspace_locks WHERE task_id!=? UNION SELECT COALESCE(execution_cwd,cwd) AS cwd FROM tasks WHERE machine='vps' AND status='running' AND id!=?", (task_id, task_id))
    if not any(db.overlap(db.workspace_path(task["cwd"]), db.workspace_path(other["cwd"])) for other in conflicts):
        return
    if db.workbench_for_task(task_id):
        # Sequential handoffs must inspect the exact files produced by the prior
        # stage, including uncommitted changes. Wait instead of branching from HEAD.
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET queue_reason=? WHERE id=?", ('等待工作目錄鎖；保留接力成果', task_id))
        return
    try:
        root = Path(git(task["cwd"], "rev-parse", "--show-toplevel")).resolve()
        relative = Path(task["cwd"]).resolve().relative_to(root)
    except (RuntimeError, ValueError):
        reason = "無法隔離非 Git 目錄；保留目錄鎖"
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET queue_reason=? WHERE id=?", (reason, task_id))
        return
    import hashlib
    import os
    tag = hashlib.sha256(str(db.DB_PATH.resolve()).encode()).hexdigest()[:10]
    target = Path(os.environ.get("AI_MANAGER_WORKTREE_ROOT", str(db.DATA_DIR.resolve().parent.parent / (".ai-worktrees-" + tag)))) / task_id
    target = target.resolve()
    if db.overlap(target, root):
        raise RuntimeError("Worktree root must be outside the source repository")
    branch = f"ai-task/{task_id}"
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if target.exists():
        # Recovery after creation but before the database commit; never overwrite residue.
        if git(target, "rev-parse", "--path-format=absolute", "--git-common-dir") != git(root, "rev-parse", "--path-format=absolute", "--git-common-dir") or git(target, "branch", "--show-current") != branch:
            raise RuntimeError("Unrecognized residual worktree; inspect manually")
    else:
        git(root, "worktree", "add", "-b", branch, str(target), "HEAD")
    execution = target / relative
    if not execution.is_dir():
        raise RuntimeError("Requested subdirectory is absent from committed HEAD")
    base = git(target, "rev-parse", "HEAD")
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET execution_cwd=?,workspace_branch=?,workspace_base=?,queue_reason=NULL WHERE id=?", (str(execution), branch, base, task_id))
    db.event(task_id, "workspace", f"隔離工作目錄：{execution}；分支：{branch}；基準：{base}。來源未提交檔案不會複製；成果保留於分支，須審查後整合。")


def instruction(task):
    if not task.get("workspace_branch"):
        return ""
    return (f"\nThis task uses an isolated Git worktree at {task['execution_cwd']}, "
            f"branch {task['workspace_branch']}, based on committed HEAD {task['workspace_base']}. "
            "Source uncommitted and ignored files were not copied. Keep all edits in this worktree; "
            "commit to this task branch only. Do not switch branches, merge, push, deploy, or edit "
            "the original workspace automatically. Report the branch and verification for review. "
            "This isolation instruction overrides general automatic push/deploy instructions.\n")
