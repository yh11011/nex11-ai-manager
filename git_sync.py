"""Cross-device Git workspace discovery, sync-branch handoff, and safe merge preparation."""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from cli_paths import resolve as resolve_cli

SENSITIVE_BASENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "token.json",
}
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db")
SKIP_SCAN_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".next",
    ".cache",
    "data",
    "releases",
    "backups",
    "snapshots",
    "plan-workspaces",
}


def _should_skip_scan_dir(name: str) -> bool:
    if not name or name.startswith("."):
        return True
    if name in SKIP_SCAN_DIRS:
        return True
    if name.endswith("-releases") or name.startswith(".ai-worktrees-"):
        return True
    return False


def _run_git(cwd: str | Path, args: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def normalize_repo_key(remote_url: str | None) -> str | None:
    raw = (remote_url or "").strip()
    if not raw:
        return None
    if raw.startswith("git@") and ":" in raw:
        host_part, path_part = raw[4:].split(":", 1)
        host = host_part.strip().lower()
        path = path_part.strip().lstrip("/")
    elif "://" in raw:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").strip().lower()
        path = (parsed.path or "").strip().lstrip("/")
        if parsed.scheme == "file" and not host:
            host = "local"
    else:
        # Local filesystem path as remote (e.g. bare repo in tests or local sync)
        norm = raw.replace("\\", "/").rstrip("/")
        if norm.endswith(".git"):
            norm = norm[:-4]
        return f"local/{Path(norm).name.lower()}" if norm else None
    if path.endswith(".git"):
        path = path[:-4]
    path = path.strip("/")
    if not path:
        return None
    return f"{host}/{path}".lower() if host else path.lower()


def _is_sensitive_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").strip()
    parts = [p.lower() for p in norm.split("/") if p]
    if not parts:
        return False
    base = parts[-1]
    if base in SENSITIVE_BASENAMES or base.startswith(".env."):
        return True
    if any(base.endswith(suf) for suf in SENSITIVE_SUFFIXES):
        return True
    if ".git" in parts:
        return True
    return False


def inspect_repo(cwd: str | Path) -> dict | None:
    path = Path(cwd)
    if not path.is_dir():
        return None
    probe = _run_git(path, ["rev-parse", "--is-inside-work-tree"])
    if probe.returncode != 0 or probe.stdout.strip().lower() != "true":
        return None
    top = _run_git(path, ["rev-parse", "--show-toplevel"])
    resolved_path = path.resolve()
    root_path = Path(top.stdout.strip()).resolve() if top.returncode == 0 and top.stdout.strip() else resolved_path

    head_proc = _run_git(root_path, ["rev-parse", "HEAD"])
    head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 else ""

    # Ignore degenerate ancestor repos (e.g. ~/.git, /) or unborn ancestor repos
    # so non-Git subdirectories are not misclassified as Git repositories.
    if root_path != resolved_path and (
        root_path in (Path.home().resolve(), Path("/").resolve()) or not head_sha
    ):
        return None

    remote_proc = _run_git(root_path, ["config", "--get", "remote.origin.url"])
    remote_url = remote_proc.stdout.strip() if remote_proc.returncode == 0 else ""
    repo_key = normalize_repo_key(remote_url)

    branch_proc = _run_git(root_path, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else ""

    status_proc = _run_git(root_path, ["status", "--porcelain"])
    dirty_lines = [line for line in status_proc.stdout.splitlines() if line.strip()] if status_proc.returncode == 0 else []
    dirty_count = len(dirty_lines)

    ahead = 0
    behind = 0
    has_unpushed = False
    if branch and branch != "HEAD":
        up_proc = _run_git(root_path, ["rev-list", "--left-right", "--count", "@{u}...HEAD"])
        if up_proc.returncode == 0:
            parts = up_proc.stdout.strip().split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                behind = int(parts[0])
                ahead = int(parts[1])
                has_unpushed = ahead > 0
        elif head_sha and remote_url:
            # Local branch has no upstream tracking yet.
            has_unpushed = True

    return {
        "cwd": str(root_path),
        "name": root_path.name,
        "remote_url": remote_url,
        "repo_key": repo_key,
        "branch": branch,
        "head_sha": head_sha,
        "dirty_count": dirty_count,
        "ahead": ahead,
        "behind": behind,
        "has_unpushed": bool(has_unpushed or dirty_count > 0),
    }


def scan_workspaces(roots: list[str | Path], max_depth: int = 2) -> list[dict]:
    found: dict[str, dict] = {}
    for raw in roots:
        if not raw:
            continue
        root = Path(raw).expanduser()
        if not root.is_dir():
            continue
        # Check root itself first
        if (root / ".git").exists():
            info = inspect_repo(root)
            if info:
                found[info["cwd"]] = info
        queue: list[tuple[Path, int]] = [(root, 0)]
        while queue:
            current, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            try:
                children = sorted(current.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                continue
            for child in children:
                if not child.is_dir() or child.is_symlink():
                    continue
                if _should_skip_scan_dir(child.name):
                    continue
                if (child / ".git").exists():
                    info = inspect_repo(child)
                    if info:
                        found[info["cwd"]] = info
                    continue
                if depth + 1 < max_depth:
                    queue.append((child, depth + 1))
    return sorted(found.values(), key=lambda item: (item["name"].lower(), item["cwd"]))


def _probe_tool(name: str, version_args: list[str]) -> dict:
    cmd = resolve_cli([name, *version_args])
    exe = shutil.which(cmd[0]) if cmd else None
    if not exe and cmd and Path(cmd[0]).is_file():
        exe = cmd[0]
    if not exe:
        return {"available": False, "path": None, "version": None, "error": f"{name} not found in PATH"}
    try:
        proc = subprocess.run(
            [exe, *version_args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        version = out[0][:160] if out else ""
        return {
            "available": proc.returncode == 0,
            "path": exe,
            "version": version,
            "error": None if proc.returncode == 0 else (version or f"exit {proc.returncode}"),
        }
    except Exception as exc:
        return {"available": False, "path": exe, "version": None, "error": str(exc)[:200]}


def check_tools() -> dict:
    return {
        "platform": platform.system().lower(),
        "hostname": platform.node(),
        "checked_at": int(time.time()),
        "tools": {
            "git": _probe_tool("git", ["--version"]),
            "gh": _probe_tool("gh", ["--version"]),
            "agy": _probe_tool("agy", ["--version"]),
        },
    }


def create_safety_backup(cwd: str | Path, plan_id: str) -> str | None:
    path = Path(cwd)
    ts = int(time.time())
    safe_plan = re.sub(r"[^A-Za-z0-9_-]", "", plan_id or "plan")[:24] or "plan"
    ref_name = f"refs/ai-sync-backup/{safe_plan}-{ts}"
    stash = _run_git(path, ["stash", "create", f"ai-sync-backup-{safe_plan}-{ts}"])
    sha = stash.stdout.strip() if stash.returncode == 0 and stash.stdout.strip() else ""
    if not sha:
        head = _run_git(path, ["rev-parse", "HEAD"])
        sha = head.stdout.strip() if head.returncode == 0 else ""
    if not sha:
        return None
    upd = _run_git(path, ["update-ref", ref_name, sha])
    return ref_name if upd.returncode == 0 else None


def prepare_sync_state(cwd: str | Path, sync_branch: str, plan_id: str) -> dict:
    """Inspect repo & fetch remote sync branch.

    If clean and fast-forwardable (or branch does not exist yet), switches to `sync_branch`
    safely without AI tokens. Otherwise creates a non-destructive safety backup ref and returns
    `needs_ai_merge=True` so Antigravity can merge safely before starting the step.
    """
    path = Path(cwd)
    info = inspect_repo(path)
    if not info:
        return {"status": "not_git", "needs_ai_merge": False, "head_sha": None}

    has_origin = bool(info.get("remote_url"))
    fetch_error = None
    if has_origin:
        fetch = _run_git(path, ["fetch", "origin"], timeout=45)
        if fetch.returncode != 0:
            fetch_error = (fetch.stderr or fetch.stdout or "git fetch failed").strip()[:500]

    remote_ref = f"refs/remotes/origin/{sync_branch}"
    remote_exists = _run_git(path, ["show-ref", "--verify", "--quiet", remote_ref]).returncode == 0
    local_ref = f"refs/heads/{sync_branch}"
    local_exists = _run_git(path, ["show-ref", "--verify", "--quiet", local_ref]).returncode == 0

    status_proc = _run_git(path, ["status", "--short"])
    status_short = status_proc.stdout.strip() if status_proc.returncode == 0 else ""
    dirty = bool(status_short)

    if dirty:
        backup_ref = create_safety_backup(path, plan_id)
        return {
            "status": "needs_ai_merge",
            "reason": "dirty_working_tree",
            "needs_ai_merge": True,
            "sync_branch": sync_branch,
            "current_branch": info["branch"],
            "head_sha": info["head_sha"],
            "remote_exists": remote_exists,
            "local_exists": local_exists,
            "backup_ref": backup_ref,
            "status_short": status_short[:4000],
            "fetch_error": fetch_error,
        }

    # Working tree is clean.
    if info["branch"] != sync_branch:
        if local_exists:
            co = _run_git(path, ["checkout", sync_branch])
        elif remote_exists:
            co = _run_git(path, ["checkout", "-b", sync_branch, f"origin/{sync_branch}"])
        else:
            co = _run_git(path, ["checkout", "-b", sync_branch])
        if co.returncode != 0:
            backup_ref = create_safety_backup(path, plan_id)
            return {
                "status": "needs_ai_merge",
                "reason": "checkout_failed",
                "needs_ai_merge": True,
                "sync_branch": sync_branch,
                "current_branch": info["branch"],
                "head_sha": info["head_sha"],
                "remote_exists": remote_exists,
                "local_exists": local_exists,
                "backup_ref": backup_ref,
                "status_short": (co.stderr or co.stdout).strip()[:2000],
                "fetch_error": fetch_error,
            }

    if remote_exists:
        ff = _run_git(path, ["merge", "--ff-only", f"origin/{sync_branch}"])
        if ff.returncode != 0:
            backup_ref = create_safety_backup(path, plan_id)
            div = _run_git(path, ["log", "--oneline", "--left-right", f"HEAD...origin/{sync_branch}", "-n", "20"])
            return {
                "status": "needs_ai_merge",
                "reason": "branch_diverged",
                "needs_ai_merge": True,
                "sync_branch": sync_branch,
                "current_branch": sync_branch,
                "head_sha": info["head_sha"],
                "remote_exists": True,
                "local_exists": True,
                "backup_ref": backup_ref,
                "status_short": div.stdout.strip()[:4000],
                "fetch_error": fetch_error,
            }

    new_head = _run_git(path, ["rev-parse", "HEAD"])
    return {
        "status": "clean_ready",
        "needs_ai_merge": False,
        "sync_branch": sync_branch,
        "current_branch": sync_branch,
        "head_sha": new_head.stdout.strip() if new_head.returncode == 0 else info["head_sha"],
        "remote_exists": remote_exists,
        "fetch_error": fetch_error,
    }


def build_pre_merge_prompt(sync_state: dict) -> str:
    sync_branch = sync_state.get("sync_branch") or ""
    reason = sync_state.get("reason") or "sync_required"
    backup_ref = sync_state.get("backup_ref") or "(未建立)"
    status_short = sync_state.get("status_short") or "(無)"
    remote_note = (
        f"遠端同步分支 `origin/{sync_branch}` 已存在，請務必整合其最新進度。"
        if sync_state.get("remote_exists")
        else f"遠端尚無 `origin/{sync_branch}`，請在保留本機修改的前提下切至 `{sync_branch}`。"
    )
    return (
        "## 前置同步合併階段（開始新工作前必須先完成）\n"
        f"- 偵測原因：`{reason}`（目前分支：`{sync_state.get('current_branch')}`，目標同步分支：`{sync_branch}`）\n"
        f"- 本地安全備份 ref：`{backup_ref}`（已先保留還原點，請勿刪除）\n"
        f"- {remote_note}\n"
        f"- 目前 Git 狀態／分歧摘要：\n```\n{status_short}\n```\n"
        "請先依序完成以下動作，再執行下方正式步驟：\n"
        "1. 檢視目前未提交變更或分歧提交，確保不遺失使用者已寫的程式碼。\n"
        f"2. 安全切換並合併至 `{sync_branch}`（若遠端存在則整合 `origin/{sync_branch}`），妥善解決所有合併衝突；若合併存在無法自動判定的業務歧義，請先發起提問向使用者確認。\n"
        "3. 確認合併後工作區乾淨且無衝突標記，再繼續執行本次正式步驟。\n"
    )


def commit_and_push_sync(cwd: str | Path, sync_branch: str, commit_message: str) -> dict:
    path = Path(cwd)
    info = inspect_repo(path)
    if not info:
        return {"status": "not_git", "pushed": False, "head_sha": None, "skipped_sensitive": []}

    # Ensure we are on sync_branch before committing/pushing.
    if info["branch"] != sync_branch:
        local_exists = _run_git(path, ["show-ref", "--verify", "--quiet", f"refs/heads/{sync_branch}"]).returncode == 0
        co = _run_git(path, ["checkout", sync_branch] if local_exists else ["checkout", "-b", sync_branch])
        if co.returncode != 0:
            return {
                "status": "checkout_error",
                "pushed": False,
                "head_sha": info["head_sha"],
                "error": (co.stderr or co.stdout).strip()[:500],
                "skipped_sensitive": [],
            }

    # Gather modified/untracked files and stage only non-sensitive paths.
    st = _run_git(path, ["status", "--porcelain", "-uall"])
    skipped_sensitive: list[str] = []
    stage_paths: list[str] = []
    for raw_line in st.stdout.splitlines():
        if len(raw_line) < 4:
            continue
        rel = raw_line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        rel = rel.strip('"')
        if _is_sensitive_path(rel):
            skipped_sensitive.append(rel)
        else:
            stage_paths.append(rel)

    committed = False
    if stage_paths:
        # Stage in chunks to avoid command line length limits on Windows.
        for idx in range(0, len(stage_paths), 100):
            chunk = stage_paths[idx : idx + 100]
            _run_git(path, ["add", "--", *chunk])
        diff_cached = _run_git(path, ["diff", "--cached", "--quiet"])
        if diff_cached.returncode != 0:
            cm = _run_git(path, ["commit", "-m", commit_message[:200]])
            if cm.returncode != 0:
                return {
                    "status": "commit_error",
                    "pushed": False,
                    "head_sha": info["head_sha"],
                    "error": (cm.stderr or cm.stdout).strip()[:500],
                    "skipped_sensitive": skipped_sensitive,
                }
            committed = True

    head_proc = _run_git(path, ["rev-parse", "HEAD"])
    head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 else info["head_sha"]

    if not info.get("remote_url"):
        return {
            "status": "committed_local" if committed else "clean_local",
            "pushed": False,
            "head_sha": head_sha,
            "skipped_sensitive": skipped_sensitive,
        }

    push = _run_git(path, ["push", "-u", "origin", sync_branch], timeout=60)
    if push.returncode != 0:
        return {
            "status": "push_error",
            "pushed": False,
            "head_sha": head_sha,
            "error": (push.stderr or push.stdout).strip()[:500],
            "skipped_sensitive": skipped_sensitive,
        }
    return {
        "status": "pushed" if committed else "synced_no_changes",
        "pushed": True,
        "head_sha": head_sha,
        "skipped_sensitive": skipped_sensitive,
    }
