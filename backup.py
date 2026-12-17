"""Create a private, filtered GitHub snapshot without rewriting the source repository."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import db

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".codex", ".gemini", ".ssh", "build"}
SKIP_NAMES = {".env", "id_rsa", "id_ed25519", "credentials.json", "secrets.json", "hosts.yml", "local.properties", "google-services.json", "vapid.json"}
SKIP_SUFFIX = {".pem", ".p12", ".pfx", ".key", ".keystore", ".jks", ".db", ".sqlite", ".sqlite3"}
KEEP_HIDDEN = {".gitignore", ".gitattributes", ".editorconfig"}
SECRET = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|sk-(?:proj-)?[A-Za-z0-9_-]{20,}")
MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
MAX_FILES = 5000


def command(args, cwd):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed: {result.stderr[-2000:]}")
    return result.stdout.strip()


def snapshot(task_id: str, source: str, label: str):
    source_path = Path(source).resolve()
    if not source_path.is_dir():
        raise RuntimeError("Backup source directory is missing")
    repo = db.DATA_DIR / "snapshots" / task_id
    repo.mkdir(parents=True, exist_ok=True)
    if not (repo / ".git").is_dir():
        command(["git", "init", "-b", "main"], repo)
    files = repo / "files"
    if files.exists():
        shutil.rmtree(files)
    files.mkdir()
    skipped = []
    count = total = 0
    private_data = db.DATA_DIR.resolve()
    for root, dirs, names in os.walk(source_path, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")
                   and not (Path(root) / d).is_symlink()
                   and (Path(root) / d).resolve() != private_data]
        for name in names:
            path = Path(root) / name
            relative = path.relative_to(source_path)
            lower = name.lower()
            if (path.is_symlink() or name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIX
                or (name.startswith(".") and name not in KEEP_HIDDEN)
                or any(word in lower for word in ("token", "secret", "password", "credential"))):
                skipped.append(str(relative)); continue
            try:
                size = path.stat().st_size
                if size > MAX_FILE or total + size > MAX_TOTAL or count >= MAX_FILES:
                    skipped.append(str(relative)); continue
                content = path.read_bytes()
                if SECRET.search(content):
                    skipped.append(str(relative)); continue
                dest = files / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)
                total += size
                count += 1
            except (OSError, PermissionError):
                skipped.append(str(relative))
    if not count:
        raise RuntimeError("No safe files found for GitHub backup")
    (repo / "BACKUP_SCOPE.txt").write_text(
        f"Task: {task_id}\nSource: {source_path}\nStage: {label}\n"
        f"Included: {count} files, {total} bytes\nExcluded:\n" + "\n".join(skipped[:1000]) + "\n")
    command(["git", "add", "-A"], repo)
    changed = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=repo).returncode != 0
    if changed:
        command(["git", "-c", "user.name=AI Manager", "-c", "user.email=ai-manager@localhost",
                 "commit", "-m", f"{label}: {task_id}"], repo)
    if not command(["git", "remote"], repo):
        command(["gh", "repo", "create", f"ai-task-{task_id}", "--private", "--source", str(repo),
                 "--remote", "origin", "--push"], repo)
    else:
        command(["git", "push", "origin", "main"], repo)
    url = command(["gh", "repo", "view", "--json", "url", "--jq", ".url"], repo)
    return url, skipped, count
