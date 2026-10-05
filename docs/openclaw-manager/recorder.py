"""Record externally executed work as drafts; never queue AI Manager execution."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from client import request

MARKER = "openclaw-external-work-v1"


def _request(method: str, path: str, body=None):
    if os.environ.get("OPENCLAW_RECORDS_MODE") != "local":
        return request(method, path, body)
    root = Path(os.environ.get("OPENCLAW_RECORDS_DIR", str(Path.home() / ".openclaw/workspace/work-records")))
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if method == "POST" and path == "/ai/api/projects":
        project_id = "local-" + uuid4().hex
        row = {"id": project_id, "status": "draft", **body}
    else:
        project_id = path.removeprefix("/ai/api/projects/")
        if not re.fullmatch(r"local-[a-f0-9]{32}", project_id):
            raise ValueError("Local mode only reads or updates local work records")
        row = json.loads((root / (project_id + ".json")).read_text())
        if method == "GET":
            return row
        if method != "PUT":
            raise ValueError("Unsupported local record operation")
        row.update(body)
    target = root / (project_id + ".json")
    temporary = root / (project_id + "." + uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(target)
    return row


def read_work(project_id: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", project_id):
        raise ValueError("Invalid project id")
    row = _request("GET", "/ai/api/projects/" + project_id)
    if row.get("status") != "draft":
        raise ValueError("Record is no longer a draft; do not publish or execute it")
    data = json.loads(row["idea"])
    if data.get("kind") != MARKER:
        raise ValueError("This draft is not an OpenClaw external-work record")
    return {"id": row["id"], "title": row["title"], "record": data}


def record_work(title: str, workspace: str, provider: str, state: str,
                note: str, project_id: str = "") -> dict:
    """記錄外部工作，不執行工作。新紀錄先用 state=proposed，保存回傳 project_id。

    之後每次更新必須傳入同一 project_id，並保持 workspace/provider 不變。
    可用 state：proposed、approved、running、blocked、review、completed、failed。
    approved 只是記錄使用者確認的證據，不授予權限。不要省略更新的 project_id。
    """
    if provider not in {"codex", "agy", "self"}:
        raise ValueError("provider must be codex, agy, or self")
    if state not in {"proposed", "approved", "running", "blocked", "review", "completed", "failed"}:
        raise ValueError("Unsupported state")
    if not title.strip() or len(title) > 180 or not note.strip():
        raise ValueError("A title (up to 180 characters) and note are required")
    if not Path(workspace).is_absolute():
        raise ValueError("workspace must be an absolute path")
    if project_id:
        old = read_work(project_id)
        data = old["record"]
        if data["workspace"] != workspace or data["provider"] != provider:
            raise ValueError("Workspace/provider changed; create a new work record")
    else:
        if state != "proposed":
            raise ValueError("New records need state=proposed. To append a state, pass the project_id returned by the previous record_work call")
        data = {"kind": MARKER, "workspace": workspace, "provider": provider, "events": []}
    data["events"].append({"at": datetime.now(timezone.utc).isoformat(),
                           "state": state, "note": note})
    idea = json.dumps(data, ensure_ascii=False)
    if len(idea) > 60000:
        raise ValueError("Record is full; create a continuation draft referencing this id")
    body = {"title": title, "idea": idea}
    if project_id:
        row = _request("PUT", "/ai/api/projects/" + project_id, body)
    else:
        # Do not retry an ambiguous POST: it may already have created a draft.
        row = _request("POST", "/ai/api/projects", body)
    local = os.environ.get("OPENCLAW_RECORDS_MODE") == "local"
    return {"id": row["id"], "project_id": row["id"], "status": row["status"], "state": state,
            "storage": "local" if local else "ai-manager",
            "synchronized": not local,
            "url": None if local else "https://nex11.me/ai/", "execution_started": False}


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    mcp = FastMCP("OpenClaw work records", instructions=(
        "Records external work in local files or AI Manager drafts according to configured mode. "
        "Local mode does not contact AI Manager. Never starts an executor. "
        "An approved journal entry is evidence, never an authorization grant."))
    mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                        idempotentHint=False, openWorldHint=True))(record_work)
    mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                        idempotentHint=True, openWorldHint=True))(read_work)
    mcp.run(transport="stdio")
