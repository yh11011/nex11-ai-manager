"""Safe discovery and read-only access for Antigravity session artifacts.

Searches both Antigravity Hub (`~/.gemini/antigravity/brain/<session_id>`) and
Antigravity CLI/ACP (`~/.gemini/antigravity-cli/brain/<session_id>`) while
strictly confining access to the target session directory and blocking symlinks,
path traversal, system directories, and binary files.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Any

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,127}$")
IGNORED_TOP_DIRS = frozenset({".system_generated", ".user_uploaded", "scratch"})
DEFAULT_MAX_CHARS = 32000
MAX_ALLOWED_CHARS = 120000
MAX_READ_BYTES = 2 * 1024 * 1024
MAX_ARTIFACT_SCAN = 100


def default_brain_roots() -> list[Path]:
    env_override = (os.environ.get("AI_MANAGER_BRAIN_DIRS") or "").strip()
    if env_override:
        return [Path(p).expanduser() for p in env_override.split(os.pathsep) if p.strip()]
    home = Path.home()
    hub_dir = Path(os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or (home / ".gemini" / "antigravity")) / "brain"
    cli_dir = Path(os.environ.get("ANTIGRAVITY_CLI_DATA_DIR") or (home / ".gemini" / "antigravity-cli")) / "brain"
    roots: list[Path] = []
    for candidate in (hub_dir, cli_dir):
        if candidate not in roots:
            roots.append(candidate)
    return roots


def _validate_session_id(session_id: str | None) -> str:
    clean = (session_id or "").strip()
    if not clean or not SESSION_ID_RE.fullmatch(clean):
        raise ValueError("Invalid Antigravity session_id")
    return clean


def _has_symlink_component(root: Path, target: Path) -> bool:
    rel = target.relative_to(root)
    cur = root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def find_session_brain_dir(session_id: str | None, *, brain_roots: list[Path] | None = None) -> Path | None:
    try:
        clean = _validate_session_id(session_id)
    except ValueError:
        return None
    for root in (brain_roots if brain_roots is not None else default_brain_roots()):
        if not root.is_dir():
            continue
        candidate = root / clean
        if candidate.is_symlink() or not candidate.is_dir():
            continue
        try:
            resolved_root = root.resolve()
            resolved_cand = candidate.resolve()
        except OSError:
            continue
        if resolved_cand.is_relative_to(resolved_root) and resolved_cand != resolved_root:
            return resolved_cand
    return None


def _load_artifact_metadata(file_path: Path) -> dict[str, Any]:
    meta_path = Path(str(file_path) + ".metadata.json")
    if not meta_path.is_file() or meta_path.is_symlink():
        return {}
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key in ("summary", "Summary", "artifactType", "updatedAt"):
        if key in raw and raw[key] is not None:
            out[key[0].lower() + key[1:]] = raw[key]
    if "userFacing" in raw or "UserFacing" in raw:
        out["user_facing"] = bool(raw.get("userFacing", raw.get("UserFacing")))
    if "requestFeedback" in raw or "RequestFeedback" in raw:
        out["request_feedback"] = bool(raw.get("requestFeedback", raw.get("RequestFeedback")))
    return out


def list_session_artifacts(session_id: str | None, *, brain_roots: list[Path] | None = None) -> list[dict[str, Any]]:
    brain_dir = find_session_brain_dir(session_id, brain_roots=brain_roots)
    if not brain_dir:
        return []
    artifacts: list[dict[str, Any]] = []
    queue: list[tuple[Path, int]] = [(brain_dir, 0)]
    while queue and len(artifacts) < MAX_ARTIFACT_SCAN:
        current, depth = queue.pop(0)
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            if child.is_symlink():
                continue
            name = child.name
            if name.startswith(".") or (depth == 0 and name in IGNORED_TOP_DIRS):
                continue
            if child.is_dir():
                if depth < 1:
                    queue.append((child, depth + 1))
                continue
            if not child.is_file() or name.endswith(".metadata.json"):
                continue
            try:
                stat = child.stat()
            except OSError:
                continue
            rel = child.relative_to(brain_dir).as_posix()
            meta = _load_artifact_metadata(child)
            artifacts.append({
                "name": rel,
                "size_bytes": int(stat.st_size),
                "updated_at": int(stat.st_mtime),
                "summary": meta.get("summary") or "",
                "user_facing": meta.get("user_facing"),
                "request_feedback": meta.get("request_feedback"),
            })
            if len(artifacts) >= MAX_ARTIFACT_SCAN:
                break
    artifacts.sort(key=lambda item: (-item["updated_at"], item["name"]))
    return artifacts


def read_session_artifact(
    session_id: str | None,
    name: str,
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    brain_roots: list[Path] | None = None,
) -> dict[str, Any]:
    clean_sid = _validate_session_id(session_id)
    clean_name = (name or "").strip().replace("\\", "/")
    if (
        not clean_name
        or "\x00" in clean_name
        or clean_name.startswith("/")
        or clean_name.endswith("/")
        or "//" in clean_name
    ):
        raise ValueError("Invalid artifact name")
    parts = clean_name.split("/")
    if not parts or any(not p or p in {".", ".."} or p.startswith(".") for p in parts):
        raise ValueError("Invalid artifact path")
    if parts[0] in IGNORED_TOP_DIRS or parts[-1].lower().endswith(".metadata.json"):
        raise ValueError("Access to internal or metadata files is not permitted")

    brain_dir = find_session_brain_dir(clean_sid, brain_roots=brain_roots)
    if not brain_dir:
        raise FileNotFoundError(f"No Antigravity brain directory found for session {clean_sid}")

    candidate = brain_dir.joinpath(*parts)
    if _has_symlink_component(brain_dir, candidate):
        raise ValueError("Symlink artifact paths are not permitted")
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise FileNotFoundError(f"Artifact not found: {clean_name}") from exc
    if not resolved.is_relative_to(brain_dir):
        raise FileNotFoundError(f"Artifact not found: {clean_name}")

    limit = min(max(int(max_chars or DEFAULT_MAX_CHARS), 200), MAX_ALLOWED_CHARS)
    byte_cap = min((limit + 1) * 4, MAX_READ_BYTES)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(resolved), flags)
    except OSError as exc:
        if exc.errno in (getattr(os, "ELOOP", 40),):
            raise ValueError("Symlink artifact paths are not permitted") from exc
        raise FileNotFoundError(f"Artifact not found: {clean_name}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise FileNotFoundError(f"Artifact not found: {clean_name}")
        chunks: list[bytes] = []
        remaining = byte_cap + 1
        while remaining > 0:
            chunk = os.read(fd, min(remaining, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw_bytes = b"".join(chunks)
    finally:
        os.close(fd)

    if b"\x00" in raw_bytes[:4096]:
        raise ValueError(f"Artifact '{clean_name}' is a binary file and cannot be read as text")
    read_truncated = len(raw_bytes) > byte_cap or int(st.st_size) > byte_cap
    if len(raw_bytes) > byte_cap:
        raw_bytes = raw_bytes[:byte_cap]
    text = raw_bytes.decode("utf-8", errors="replace")
    truncated = read_truncated or len(text) > limit
    return {
        "session_id": clean_sid,
        "name": resolved.relative_to(brain_dir).as_posix(),
        "content": text[:limit] if len(text) > limit else text,
        "truncated": truncated,
        "total_chars": len(text) if not read_truncated else max(len(text), int(st.st_size)),
        "size_bytes": int(st.st_size),
        "updated_at": int(st.st_mtime),
        "metadata": _load_artifact_metadata(resolved),
    }
