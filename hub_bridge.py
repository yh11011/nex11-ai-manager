"""Antigravity Hub Sidecar bridge for AI Manager.

Runs as an official Antigravity Sidecar managed by the VPS Antigravity Hub
(`language_server --enable_sidecars`). Exposes a local owner-only (0600) Unix
domain socket so `ai-manager` can launch and monitor native Antigravity Hub
project conversations without ever exposing Hub CSRF tokens outside this
sidecar process.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

DEFAULT_SOCKET_NAME = "hub-bridge.sock"
OUTSIDE_PROJECT_ID = "outside-of-project"
VALID_HUB_PROJECT_MODES = {"outside_of_project", "create_project"}


class BridgeRPCError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class BridgeHTTPError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def default_socket_path() -> Path:
    explicit = os.environ.get("AI_MANAGER_HUB_BRIDGE_SOCK", "").strip()
    if explicit:
        return Path(explicit)
    data_dir = Path(os.environ.get("AI_MANAGER_DATA", str(Path(__file__).resolve().parent / "data")))
    return data_dir / DEFAULT_SOCKET_NAME


def _file_uri_to_path(uri: str) -> Path | None:
    if not uri or not uri.startswith("file://"):
        return None
    parsed = urllib.parse.urlparse(uri)
    raw = urllib.parse.unquote(parsed.path)
    if not raw:
        return None
    try:
        return Path(raw).resolve()
    except OSError:
        return Path(raw)


def _extract_project_folders(project: dict[str, Any]) -> list[Path]:
    resources = (project.get("projectResources") or {}).get("resources") or []
    folders: list[Path] = []
    for item in resources:
        if not isinstance(item, dict):
            continue
        for key in ("gitFolder", "localFolder", "folder"):
            entry = item.get(key)
            if isinstance(entry, dict) and entry.get("folderUri"):
                path = _file_uri_to_path(entry["folderUri"])
                if path:
                    folders.append(path)
    return folders


def load_hub_projects(projects_dir: Path) -> list[dict[str, Any]]:
    if not projects_dir.is_dir():
        return []
    projects: list[dict[str, Any]] = []
    for entry in sorted(projects_dir.glob("*.json")):
        if entry.name == "default-cli-project.json":
            continue
        try:
            data = json.loads(entry.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not data.get("id"):
            continue
        if data.get("sidecar"):
            continue
        folders = _extract_project_folders(data)
        if not folders:
            continue
        projects.append({
            "id": str(data["id"]),
            "name": str(data.get("name") or data["id"]),
            "folders": folders,
        })
    return projects


def _is_git_repo(cwd: Path) -> tuple[bool, str]:
    try:
        resolved = cwd.resolve()
        inside = subprocess.run(
            ["git", "-C", str(resolved), "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=5,
        )
        if inside.returncode != 0 or inside.stdout.strip().lower() != "true":
            return False, ""
        top_proc = subprocess.run(
            ["git", "-C", str(resolved), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=5,
        )
        root = Path(top_proc.stdout.strip()).resolve() if top_proc.returncode == 0 and top_proc.stdout.strip() else resolved
        if root != resolved:
            head_proc = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
                capture_output=True, text=True, timeout=5,
            )
            if root in (Path.home().resolve(), Path("/").resolve()) or head_proc.returncode != 0:
                return False, ""
        branch = subprocess.run(
            ["git", "-C", str(root), "branch", "--show-current"],
            capture_output=True, text=True, timeout=5,
        )
        name = branch.stdout.strip() if branch.returncode == 0 else ""
        return True, name or "main"
    except (OSError, subprocess.SubprocessError):
        return False, ""


def _sanitize_project_name(raw: str) -> str:
    clean = re.sub(r"[\r\n\t]+", " ", (raw or "").strip())
    clean = re.sub(r"\s{2,}", " ", clean)
    return clean[:80] or "AI Manager Project"


def _is_scratch_workspace(cwd: Path) -> bool:
    parts = cwd.parts
    return "plan-workspaces" in parts


def _is_isolated_worktree(cwd: Path) -> bool:
    return any(part.startswith(".ai-worktrees-") for part in cwd.parts)


def resolve_or_create_project(
    projects_dir: Path,
    cwd: str,
    mode: str = "outside_of_project",
    *,
    project_name_hint: str | None = None,
) -> dict[str, Any]:
    """Match cwd against Antigravity Hub projects, or create / leave uncategorized."""
    clean_mode = (mode or "outside_of_project").strip().lower()
    if clean_mode not in VALID_HUB_PROJECT_MODES:
        clean_mode = "outside_of_project"

    target = Path(cwd).resolve() if cwd else None
    scratch_or_isolated = target is not None and (_is_scratch_workspace(target) or _is_isolated_worktree(target))
    projects = load_hub_projects(projects_dir)
    if target is not None:
        best: tuple[int, dict[str, Any]] | None = None
        for proj in projects:
            for folder in proj["folders"]:
                # Scratch plan workspaces & isolated worktrees must never be hijacked
                # by an ancestor repo project (e.g. ai-manager/); only exact matches apply.
                if target == folder or (not scratch_or_isolated and folder in target.parents):
                    depth = len(folder.parts)
                    if best is None or depth > best[0]:
                        best = (depth, proj)
        if best is not None:
            proj = best[1]
            return {
                "project_id": proj["id"],
                "project_name": proj["name"],
                "resolution": "matched",
            }

    if clean_mode == "create_project" and target is not None and target.is_dir():
        projects_dir.mkdir(parents=True, exist_ok=True)
        pid = str(uuid.uuid4())
        if _is_scratch_workspace(target) and project_name_hint:
            name = _sanitize_project_name(project_name_hint)
        else:
            name = _sanitize_project_name(target.name or project_name_hint or pid)
        is_git, default_branch = _is_git_repo(target)
        if is_git:
            resource: dict[str, Any] = {
                "gitFolder": {
                    "folderUri": target.as_uri(),
                    "defaultBranch": default_branch,
                }
            }
        else:
            resource = {
                "localFolder": {
                    "folderUri": target.as_uri(),
                }
            }
        payload = {
            "id": pid,
            "name": name,
            "projectResources": {"resources": [resource]},
            "permissionGrants": {"v2Migrated": True},
            "settings": {},
            "isWorkspaceOnly": False,
        }
        dest = projects_dir / f"{pid}.json"
        fd, tmp_name = tempfile.mkstemp(prefix=".proj-", suffix=".tmp", dir=str(projects_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(tmp_name, dest)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return {
            "project_id": pid,
            "project_name": name,
            "resolution": "created",
        }

    return {
        "project_id": OUTSIDE_PROJECT_ID,
        "project_name": "未歸類對話",
        "resolution": "outside_of_project",
    }


def _load_full_step_contents(full_path: Path, step_indices: set[int]) -> dict[int, str]:
    if not step_indices or not full_path.is_file():
        return {}
    found: dict[int, str] = {}
    try:
        with full_path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                idx = entry.get("step_index")
                if isinstance(idx, int) and idx in step_indices:
                    val = entry.get("content")
                    if isinstance(val, str):
                        found[idx] = val
                        if len(found) == len(step_indices):
                            break
    except OSError:
        return found
    return found


BG_TASK_START_RE = re.compile(r"Tool is running as a background task with task id:\s*(\S+)")
BG_TASK_LOG_RE = re.compile(r"Task logs are available at:\s*file://([^\s\n]+)")
BG_TASK_DESC_RE = re.compile(r"Task Description:\s*(.+)")
SYS_SENDER_RE = re.compile(r"sender=(\S+)")
SYS_TASK_ID_RE = re.compile(r'Task id "([^"]+)"')
SYS_CONTENT_RE = re.compile(r"content=(.*)", re.DOTALL)
MANAGE_CANCELLED_RE = re.compile(r'Task "([^"]+)" cancelled\.')
MANAGE_STATUS_DONE_RE = re.compile(r"Task:\s*(\S+)\s*\nStatus:\s*(DONE|FAILED|CANCELLED|KILLED|ERROR)\b")


def _is_truthy_arg(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().strip('"').lower() in {"true", "1", "yes"}
    return bool(value)


def _parse_steps_arg(raw: Any) -> list[dict[str, str]]:
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(data, list):
        return []
    parsed: list[dict[str, str]] = []
    for item in data:
        if isinstance(item, dict) and item.get("title"):
            parsed.append({
                "title": str(item["title"])[:200],
                "status": str(item.get("status") or "pending")[:40],
            })
    return parsed[:20]


def read_transcript_state(
    app_data_dir: Path,
    conversation_id: str,
    *,
    since_step: int = -1,
) -> dict[str, Any]:
    """Read visible assistant replies, tool activity, background tasks, steps, and tokens."""
    logs_dir = app_data_dir / "brain" / conversation_id / ".system_generated" / "logs"
    compact_path = logs_dir / "transcript.jsonl"
    full_path = logs_dir / "transcript_full.jsonl"
    if not compact_path.is_file():
        return {
            "exists": False,
            "last_step_index": since_step,
            "user_turn_count": 0,
            "planner_step_count": 0,
            "assistant_count": 0,
            "output": "",
            "tool_events": [],
            "active_background_tasks": [],
            "live_steps": [],
            "token_usage": {
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "planner_turns": 0,
                "tool_calls": 0,
                "cache_hit_ratio": 0.0,
            },
            "latest_activity_mtime": 0.0,
        }

    last_step = since_step
    user_turn_count = 0
    planner_step_count = 0
    raw_assistant: list[tuple[int, str, bool]] = []
    truncated_indices: set[int] = set()
    tool_events: list[dict[str, Any]] = []
    pending_bg_tasks: dict[str, dict[str, Any]] = {}
    daemon_step_indices: set[int] = set()
    daemon_cmd_prefixes: list[str] = []
    live_steps: list[dict[str, str]] = []
    in_tok = 0
    cache_tok = 0
    out_tok = 0
    total_tool_calls = 0

    def _clean_tid(raw_tid: str) -> str:
        return raw_tid.strip().strip(".,;:'\"`)")

    try:
        with compact_path.open("r", encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                step_idx = entry.get("step_index")
                entry_type = entry.get("type")
                entry_status = entry.get("status")
                entry_content = entry.get("content") if isinstance(entry.get("content"), str) else ""

                if isinstance(step_idx, int) and step_idx > last_step:
                    last_step = step_idx
                if entry_type == "USER_INPUT" or entry.get("source") == "USER_EXPLICIT":
                    user_turn_count += 1

                # Track daemon tool calls, update_steps, and background task lifecycle.
                if entry_type == "PLANNER_RESPONSE":
                    tcs = entry.get("tool_calls") or []
                    for offset, tc in enumerate(tcs, start=1):
                        if not isinstance(tc, dict):
                            continue
                        tc_name = tc.get("name")
                        tc_args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                        if tc_name in {"run_command", "schedule"} and _is_truthy_arg(tc_args.get("IsDaemon")):
                            if isinstance(step_idx, int):
                                daemon_step_indices.add(step_idx + offset)
                            cmd_arg = str(tc_args.get("CommandLine") or tc_args.get("Prompt") or "").strip().strip('"').strip("'")
                            if cmd_arg:
                                daemon_cmd_prefixes.append(cmd_arg[:80])
                        elif tc_name == "update_steps" and "steps" in tc_args:
                            parsed_steps = _parse_steps_arg(tc_args.get("steps"))
                            if parsed_steps:
                                live_steps = parsed_steps
                elif entry_type == "GENERIC":
                    if entry_status == "RUNNING":
                        m_start = BG_TASK_START_RE.search(entry_content)
                        if m_start:
                            tid = _clean_tid(m_start.group(1))
                            m_desc = BG_TASK_DESC_RE.search(entry_content)
                            desc = m_desc.group(1).strip()[:200] if m_desc else ""
                            is_daemon = (
                                (isinstance(step_idx, int) and step_idx in daemon_step_indices)
                                or (bool(desc) and any(desc.startswith(p) or p.startswith(desc[:60]) for p in daemon_cmd_prefixes if len(p) >= 3))
                            )
                            if tid and not is_daemon:
                                m_log = BG_TASK_LOG_RE.search(entry_content)
                                pending_bg_tasks[tid] = {
                                    "task_id": tid,
                                    "step_index": step_idx,
                                    "description": desc,
                                    "log_path": (urllib.parse.unquote(m_log.group(1).strip()) if m_log else ""),
                                    "started_at": entry.get("created_at") or "",
                                }
                    elif pending_bg_tasks:
                        # Clear any pending task whose GENERIC step itself transitioned out of RUNNING.
                        if isinstance(step_idx, int):
                            for k in [tk for tk, tv in pending_bg_tasks.items() if tv.get("step_index") == step_idx]:
                                pending_bg_tasks.pop(k, None)
                        if entry_status == "DONE":
                            for m_cancel in MANAGE_CANCELLED_RE.finditer(entry_content):
                                pending_bg_tasks.pop(_clean_tid(m_cancel.group(1)), None)
                            for m_done in MANAGE_STATUS_DONE_RE.finditer(entry_content):
                                pending_bg_tasks.pop(_clean_tid(m_done.group(1)), None)
                elif entry_type == "SYSTEM_MESSAGE" and pending_bg_tasks:
                    # A single SYSTEM_MESSAGE may contain multiple [Message] blocks; scan each block.
                    blocks = re.split(r"(?=\[Message\]\s)", entry_content)
                    for block in blocks:
                        m_body = SYS_CONTENT_RE.search(block)
                        body_text = m_body.group(1).strip() if m_body else block.strip()
                        if body_text.startswith("Background command is still running"):
                            continue
                        candidates = {_clean_tid(m.group(1)) for m in SYS_SENDER_RE.finditer(block)}
                        candidates.update(_clean_tid(m.group(1)) for m in SYS_TASK_ID_RE.finditer(block))
                        for cand in candidates:
                            pending_bg_tasks.pop(cand, None)

                if not isinstance(step_idx, int) or step_idx <= since_step:
                    continue
                if entry_type == "PLANNER_RESPONSE":
                    planner_step_count += 1
                    in_tok += int(entry.get("input_tokens") or 0)
                    cache_tok += int(entry.get("cache_read_tokens") or 0)
                    out_tok += int(entry.get("output_tokens") or 0)
                    truncated = entry.get("truncated_fields") or []
                    needs_full = isinstance(truncated, list) and "content" in truncated
                    if needs_full:
                        truncated_indices.add(step_idx)
                    raw_assistant.append((step_idx, entry_content, needs_full))
                    for tc in entry.get("tool_calls") or []:
                        if isinstance(tc, dict) and tc.get("name"):
                            total_tool_calls += 1
                            tool_events.append({
                                "step_index": step_idx,
                                "name": str(tc["name"]),
                                "id": str(tc.get("id") or ""),
                            })
    except OSError:
        pass

    full_contents = _load_full_step_contents(full_path, truncated_indices)
    assistant_parts: list[str] = []
    for step_idx, content, needs_full in raw_assistant:
        resolved = full_contents.get(step_idx, content) if needs_full else content
        if isinstance(resolved, str) and resolved.strip():
            assistant_parts.append(resolved.strip())

    latest_mtime = 0.0
    try:
        latest_mtime = max(latest_mtime, compact_path.stat().st_mtime)
    except OSError:
        pass
    # When polling a follow-up turn (since_step >= 0), only count background tasks started
    # during this turn or whose log file is still fresh; avoid stale pre-turn tasks blocking forever.
    active_bg_list = [
        bg for bg in pending_bg_tasks.values()
        if since_step < 0 or not isinstance(bg.get("step_index"), int) or bg["step_index"] > since_step
    ]
    for bg in active_bg_list:
        lp = bg.get("log_path")
        if lp:
            try:
                latest_mtime = max(latest_mtime, Path(lp).stat().st_mtime)
            except OSError:
                pass

    total_prompt_tok = in_tok + cache_tok
    cache_hit = round(cache_tok / total_prompt_tok, 4) if total_prompt_tok > 0 else 0.0
    return {
        "exists": True,
        "last_step_index": last_step,
        "user_turn_count": user_turn_count,
        "planner_step_count": planner_step_count,
        "assistant_count": len(assistant_parts),
        "output": "\n\n".join(assistant_parts),
        "tool_events": tool_events[-80:],
        "active_background_tasks": active_bg_list,
        "live_steps": live_steps,
        "token_usage": {
            "input_tokens": in_tok,
            "cache_read_tokens": cache_tok,
            "output_tokens": out_tok,
            "planner_turns": planner_step_count,
            "tool_calls": total_tool_calls,
            "cache_hit_ratio": cache_hit,
        },
        "latest_activity_mtime": latest_mtime,
    }


class ConversationServiceClient:
    """HTTP+JSON client for Antigravity Hub's official ConversationService & agentapi."""

    def __init__(
        self,
        ls_address: str | None = None,
        csrf_token: str | None = None,
        app_data_dir: Path | None = None,
        projects_dir: Path | None = None,
        agentapi_bin: str | None = None,
    ):
        self.ls_address = (ls_address if ls_address is not None else os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")).strip()
        self.csrf_token = (csrf_token if csrf_token is not None else os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")).strip()
        self.app_data_dir = Path(
            app_data_dir or os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or (Path.home() / ".gemini" / "antigravity")
        )
        self.projects_dir = Path(
            projects_dir or os.environ.get("ANTIGRAVITY_PROJECTS_DIR") or (Path.home() / ".gemini" / "config" / "projects")
        )
        self.agentapi_bin = (
            agentapi_bin
            or os.environ.get("ANTIGRAVITY_AGENTAPI_BIN")
            or shutil.which("agentapi")
            or str(self.app_data_dir / "bin" / "agentapi")
        )
        self._lock = threading.Lock()
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _rpc(self, method: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
        if not self.ls_address or not self.csrf_token:
            raise BridgeRPCError(503, "Antigravity Hub environment (ANTIGRAVITY_LS_ADDRESS / ANTIGRAVITY_CSRF_TOKEN) is missing")
        addr = self.ls_address
        base = addr if addr.startswith(("http://", "https://")) else f"http://{addr}"
        url = f"{base.rstrip('/')}/product.v1.ConversationService/{method}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": self.csrf_token,
            },
            method="POST",
        )
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise BridgeRPCError(exc.code, f"ConversationService/{method} HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise BridgeRPCError(502, f"ConversationService/{method} unreachable: {exc.reason}") from exc

    def health(self) -> dict[str, Any]:
        ls_ok = False
        ls_error = None
        try:
            self._rpc("ListConversations", {"pageSize": 1}, timeout=5.0)
            ls_ok = True
        except Exception as exc:
            ls_error = str(exc)
        projects = [
            {"id": p["id"], "name": p["name"], "folders": [str(f) for f in p["folders"]]}
            for p in load_hub_projects(self.projects_dir)
        ]
        return {
            "ok": ls_ok,
            "ls_connected": ls_ok,
            "ls_error": ls_error,
            "app_data_dir": str(self.app_data_dir),
            "projects": projects,
        }

    def start_conversation(
        self,
        *,
        cwd: str,
        prompt: str,
        title: str | None = None,
        model: str | None = None,
        tags: list[str] | None = None,
        hub_project_mode: str = "outside_of_project",
        project_name_hint: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            resolved = resolve_or_create_project(
                self.projects_dir,
                cwd,
                hub_project_mode,
                project_name_hint=project_name_hint,
            )
        payload: dict[str, Any] = {
            "projectId": resolved["project_id"],
        }
        if title:
            payload["title"] = title[:160]
        if model:
            payload["model"] = model
        if tags:
            payload["tags"] = [str(t)[:80] for t in tags[:10] if t]
        if prompt:
            payload["prompt"] = [{"text": prompt}]
        result = self._rpc("CreateConversation", payload, timeout=30.0)
        conv = result.get("conversation") or result
        cid = conv.get("id")
        if not cid:
            raise RuntimeError(f"CreateConversation did not return a conversation id: {result}")
        state = conv.get("state") or {}
        return {
            "conversation_id": cid,
            "project_id": resolved["project_id"],
            "project_name": resolved["project_name"],
            "project_resolution": resolved["resolution"],
            "run_state": state.get("runState") or "",
        }

    def send_message(self, conversation_id: str, text: str, *, model: str | None = None) -> dict[str, Any]:
        if not self.ls_address or not self.csrf_token:
            raise RuntimeError("Antigravity Hub environment is missing")
        cmd = [self.agentapi_bin, "send-message", "--as-user"]
        if model:
            cmd.append(f"--model={model}")
        cmd.extend(["--", conversation_id, text])
        env = os.environ.copy()
        env["ANTIGRAVITY_LS_ADDRESS"] = self.ls_address
        env["ANTIGRAVITY_CSRF_TOKEN"] = self.csrf_token
        env["ANTIGRAVITY_APP_DATA_DIR"] = str(self.app_data_dir)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()[-500:]
            raise RuntimeError(f"agentapi send-message failed: {err or result.returncode}")
        return {"ok": True}

    def update_title(self, conversation_id: str, title: str) -> dict[str, Any]:
        result = self._rpc(
            "UpdateConversation",
            {"conversationId": conversation_id, "annotations": {"title": title[:160]}},
            timeout=10.0,
        )
        return {"ok": True, "conversation": result}

    def list_conversations(
        self,
        *,
        limit: int = 20,
        project_id: str | None = None,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "pageSize": min(max(int(limit or 20), 1), 100),
            "includeArchived": bool(include_archived),
            "parentConversationId": "",
        }
        if project_id:
            payload["projectId"] = project_id
        res = self._rpc("ListConversations", payload, timeout=15.0)
        projects_by_id = {p["id"]: p["name"] for p in load_hub_projects(self.projects_dir)}
        items: list[dict[str, Any]] = []
        for conv in res.get("conversations") or []:
            if not isinstance(conv, dict) or not conv.get("id"):
                continue
            meta = conv.get("metadata") or {}
            ann = conv.get("annotations") or {}
            state = conv.get("state") or {}
            pid = meta.get("projectId") or ""
            tags = list(ann.get("tags") or meta.get("tags") or [])
            items.append({
                "conversation_id": conv["id"],
                "title": ann.get("title") or state.get("summary") or "",
                "summary": state.get("summary") or "",
                "run_state": state.get("runState") or "",
                "update_time": state.get("updateTime") or "",
                "create_time": meta.get("createTime") or "",
                "project_id": pid,
                "project_name": projects_by_id.get(pid) or ("未歸類對話" if pid == OUTSIDE_PROJECT_ID else pid),
                "tags": tags,
                "is_ai_manager": "ai-manager" in tags,
                "archived": bool(ann.get("archived")),
            })
        return {"conversations": items, "count": len(items)}

    def conversation_status(self, conversation_id: str, *, since_step: int = -1) -> dict[str, Any]:
        conv = self._rpc("GetConversation", {"conversationId": conversation_id}, timeout=10.0)
        state = conv.get("state") or {}
        run_state = state.get("runState") or ""
        transcript = read_transcript_state(self.app_data_dir, conversation_id, since_step=since_step)
        active_subagents: list[dict[str, Any]] = []
        if run_state == "RUN_STATE_IDLE":
            try:
                children = self._rpc(
                    "ListConversations",
                    {"parentConversationId": conversation_id, "pageSize": 50},
                    timeout=5.0,
                )
                for child in children.get("conversations") or []:
                    if not isinstance(child, dict):
                        continue
                    c_state = (child.get("state") or {}).get("runState") or ""
                    if c_state in {"RUN_STATE_RUNNING", "RUN_STATE_CANCELLING"}:
                        active_subagents.append({
                            "conversation_id": child.get("id") or "",
                            "title": (child.get("annotations") or {}).get("title") or (child.get("state") or {}).get("summary") or "",
                            "run_state": c_state,
                            "update_time": (child.get("state") or {}).get("updateTime") or "",
                        })
            except Exception:
                pass
        has_pending_async = bool(transcript.get("active_background_tasks") or active_subagents)
        return {
            "conversation_id": conversation_id,
            "run_state": run_state,
            "summary": state.get("summary") or "",
            "update_time": state.get("updateTime") or "",
            "project_id": (conv.get("metadata") or {}).get("projectId") or "",
            "title": (conv.get("annotations") or {}).get("title") or "",
            "active_subagents": active_subagents,
            "has_pending_async_work": has_pending_async,
            **transcript,
        }


class _ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_handler(service: ConversationServiceClient):
    class BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            if length > 2_000_000:
                raise ValueError("Payload too large")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            return data

        def do_GET(self) -> None:
            if "#" in self.path or ".." in self.path:
                self._send_json(400, {"error": "Invalid request path"})
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            try:
                if path == "/health":
                    self._send_json(200, service.health())
                    return
                if path == "/conversations":
                    qs = urllib.parse.parse_qs(parsed.query)
                    limit = int((qs.get("limit") or ["20"])[0])
                    project_id = (qs.get("project_id") or [None])[0]
                    include_archived = (qs.get("include_archived") or ["false"])[0].lower() in {"1", "true", "yes"}
                    self._send_json(
                        200,
                        service.list_conversations(
                            limit=limit,
                            project_id=project_id,
                            include_archived=include_archived,
                        ),
                    )
                    return
                match = re.fullmatch(r"/conversations/([A-Za-z0-9_-]+)/status", path)
                if match:
                    qs = urllib.parse.parse_qs(parsed.query)
                    since = int((qs.get("since_step") or ["-1"])[0])
                    self._send_json(200, service.conversation_status(match.group(1), since_step=since))
                    return
                self._send_json(404, {"error": "Not found"})
            except BridgeRPCError as exc:
                self._send_json(exc.status if exc.status in (400, 404, 409) else 502, {"error": str(exc)})
            except Exception as exc:
                self._send_json(502, {"error": str(exc)})

        def do_POST(self) -> None:
            if "#" in self.path or ".." in self.path:
                self._send_json(400, {"error": "Invalid request path"})
                return
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            try:
                body = self._read_json()
                if path == "/conversations/start":
                    res = service.start_conversation(
                        cwd=str(body.get("cwd") or ""),
                        prompt=str(body.get("prompt") or ""),
                        title=body.get("title"),
                        model=body.get("model"),
                        tags=body.get("tags"),
                        hub_project_mode=str(body.get("hub_project_mode") or "outside_of_project"),
                        project_name_hint=body.get("project_name_hint"),
                    )
                    self._send_json(200, res)
                    return
                match_msg = re.fullmatch(r"/conversations/([A-Za-z0-9_-]+)/message", path)
                if match_msg:
                    text = str(body.get("text") or "").strip()
                    if not text:
                        self._send_json(400, {"error": "Message text is required"})
                        return
                    res = service.send_message(match_msg.group(1), text, model=body.get("model"))
                    self._send_json(200, res)
                    return
                match_title = re.fullmatch(r"/conversations/([A-Za-z0-9_-]+)/title", path)
                if match_title:
                    title = str(body.get("title") or "").strip()
                    if not title:
                        self._send_json(400, {"error": "Title is required"})
                        return
                    res = service.update_title(match_title.group(1), title)
                    self._send_json(200, res)
                    return
                self._send_json(404, {"error": "Not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except BridgeRPCError as exc:
                self._send_json(exc.status if exc.status in (400, 404, 409) else 502, {"error": str(exc)})
            except Exception as exc:
                self._send_json(502, {"error": str(exc)})

    return BridgeHandler


def serve(socket_path: Path | None = None, service: ConversationServiceClient | None = None) -> None:
    sock_path = Path(socket_path or default_socket_path())
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    if sock_path.is_dir():
        raise RuntimeError(f"Socket path is a directory: {sock_path}")
    try:
        sock_path.unlink()
    except FileNotFoundError:
        pass

    svc = service or ConversationServiceClient()
    old_umask = os.umask(0o077)
    try:
        server = _ThreadingUnixServer(str(sock_path), _make_handler(svc))
        os.chmod(sock_path, 0o600)
        bound_inode = os.stat(sock_path).st_ino
    finally:
        os.umask(old_umask)

    def _shutdown(signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    print(f"[hub_bridge] listening on {sock_path} (ls={svc.ls_address or 'unset'})", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        try:
            if os.stat(sock_path).st_ino == bound_inode:
                sock_path.unlink()
        except OSError:
            pass


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 15.0):
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def request_bridge(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    socket_path: Path | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    sock = Path(socket_path or default_socket_path())
    if not sock.exists():
        raise ConnectionError(f"Hub bridge socket not found: {sock}")
    conn = UnixHTTPConnection(str(sock), timeout=timeout)
    try:
        headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip() else {}
        if resp.status >= 400:
            raise BridgeHTTPError(resp.status, data.get("error") or f"Hub bridge HTTP {resp.status}")
        return data
    finally:
        conn.close()


if __name__ == "__main__":
    serve()
