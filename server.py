"""HTTP surface shared by browser, management CLI, and machine companions."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import re
import sqlite3
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Literal
from contextlib import suppress

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse, JSONResponse
from jose import JWTError, jwt
from pydantic import BaseModel, Field, ConfigDict, model_validator

import db
import external_records
import plans
import quota
import web_push
import workflows
import conversations
import command_exec
import slash_commands
import oauth
from mcp_app import create_mcp
from mcp_transport import EventMcpTransport
import mcp_events
import model_capabilities
import mobile_push


@asynccontextmanager
async def lifespan(app):
    db.init()
    async with mcp.session_manager.run():
        delivery = asyncio.create_task(mcp_events.delivery_loop())
        push_delivery = asyncio.create_task(mobile_push.delivery_loop())
        try:
            yield
        finally:
            push_delivery.cancel()
            with suppress(asyncio.CancelledError):
                await push_delivery
            delivery.cancel()
            with suppress(asyncio.CancelledError):
                await delivery


app = FastAPI(title="AI Task Manager", docs_url=None, redoc_url=None, lifespan=lifespan)
STATIC = Path(__file__).parent / "static"
OWNER_ID = int(os.environ.get("AI_MANAGER_OWNER_SUB", "1"))
AUTH_URL = os.environ.get("AI_MANAGER_AUTH_URL", "http://127.0.0.1:615")
JWT_SECRET = os.environ.get("JWT_SECRET_KEY", "")
_model_cache = {"expires_at": 0, "models": []}
_model_lock = Lock()


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def owner(request: Request):
    bearer = request.headers.get("authorization", "")
    if bearer.startswith("Bearer "):
        token = bearer[7:]
        row = db.one("SELECT revoked FROM cli_tokens WHERE token_hash=?", (digest(token),))
        if row and not row["revoked"]:
            return "cli"
    token = request.cookies.get("ai_session", "")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        if int(payload.get("sub", -1)) == OWNER_ID and payload.get("username") == "yh":
            return "yh"
    except (JWTError, ValueError, TypeError):
        pass
    raise HTTPException(401, "Login required")


def machine_auth(request: Request):
    bearer = request.headers.get("authorization", "")
    if not bearer.startswith("Bearer "):
        raise HTTPException(401, "Machine token required")
    row = db.one("SELECT name FROM machines WHERE token_hash=? AND disabled=0", (digest(bearer[7:]),))
    if not row:
        raise HTTPException(401, "Unknown machine")
    return row["name"]


@app.middleware("http")
async def browser_origin(request: Request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.cookies.get("ai_session"):
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        # Privacy/referrer policies can make a navigation form's Origin opaque.
        # This one OAuth endpoint separately requires a matching, unguessable
        # request ID and secure cookie; other cookie-authenticated writes do not.
        oauth_form = request.url.path == "/ai/oauth/authorize" and origin == "null"
        if origin and origin not in {f"https://{host}", f"http://{host}"} and not oauth_form:
            return Response("Invalid origin", status_code=403)
        if request.url.path == "/ai/api/terminal/exec" and request.headers.get("sec-fetch-site") == "cross-site":
            return Response("Invalid origin", status_code=403)
    return await call_next(request)


@app.middleware("http")
async def external_record_boundary(request: Request, call_next):
    path = request.url.path
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        if re.fullmatch(r'/ai/api/(tasks|projects)/ext-[a-f0-9]{32}(?:/.*)?', path):
            try:
                await run_in_threadpool(owner, request)
            except HTTPException as exc:
                return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
            return JSONResponse({'detail': '外部工作僅供記錄，不可派工或發布'}, status_code=409)
        if path.startswith('/ai/api/external-records'):
            try:
                await run_in_threadpool(owner, request)
            except HTTPException as exc:
                return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
            if request.cookies.get('ai_session'):
                origin = request.headers.get('origin')
                expected = {f"https://{request.headers.get('host', '')}", f"http://{request.headers.get('host', '')}"}
                if origin not in expected or request.headers.get('sec-fetch-site') == 'cross-site':
                    return JSONResponse({'detail': 'Same-origin required'}, status_code=403)
            content = bytearray()
            async for chunk in request.stream():
                if len(content) + len(chunk) > external_records.MAX_BODY:
                    return JSONResponse({'detail': 'External record batch too large'}, status_code=413)
                content.extend(chunk)
            request._body = bytes(content)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def safe_external_validation(request: Request, exc: RequestValidationError):
    if request.url.path.startswith('/ai/api/external-records'):
        # FastAPI's default validation payload echoes inputs, which may contain secrets.
        return JSONResponse({'detail': [{'loc': list(error['loc']), 'msg': error['msg'],
                                        'type': error['type']} for error in exc.errors()]}, status_code=422)
    return await request_validation_exception_handler(request, exc)


class ExternalMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    title: str = Field(min_length=1, max_length=180)
    cwd: str = Field(min_length=1, max_length=1000)
    tool: Literal['codex'] = 'codex'
    conversation_id: str = Field(min_length=36, max_length=36)
    session: str = Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')
    window: str = Field(pattern=r'^\d{1,6}$')
    pane: str = Field(pattern=r'^%\d{1,8}$')
    launch_command: str = Field(min_length=1, max_length=8000)

    @model_validator(mode='after')
    def validate_content(self):
        external_records.validate_metadata(self.model_dump())
        return self


class ExternalEntry(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    seq: int = Field(ge=1, le=2147483647)
    message_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')
    kind: Literal['user', 'assistant', 'event', 'status']
    part: int = Field(ge=0, le=2147483647)
    final: bool
    text: str = Field(max_length=external_records.CHUNK_SIZE)
    at: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$', max_length=40)
    state: Literal['unknown', 'running', 'waiting_input', 'blocked', 'completed', 'failed', 'interrupted'] | None = None

    @model_validator(mode='after')
    def validate_content(self):
        from datetime import datetime
        datetime.fromisoformat(self.at.replace('Z', '+00:00'))
        external_records.validate_entry(self.model_dump())
        return self


class ExternalBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    entries: list[ExternalEntry] = Field(min_length=1, max_length=external_records.BATCH_SIZE)


def external_id(record_id):
    if not re.fullmatch(external_records.RECORD_ID, record_id):
        raise HTTPException(422, 'Invalid external record ID')
    return record_id


@app.put('/ai/api/external-records/{record_id}')
def create_external_record(record_id: str, body: ExternalMetadata, _=Depends(owner)):
    try:
        return db.create_external_record(external_id(record_id), OWNER_ID, body.model_dump())
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get('/ai/api/external-records')
def list_external_records(offset: int = Query(0, ge=0, le=1000000),
                          limit: int = Query(40, ge=1, le=100), _=Depends(owner)):
    rows = db.many('SELECT * FROM external_work_records WHERE owner_id=? ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?',
                   (str(OWNER_ID), limit + 1, offset))
    return {'records': [db.external_record_view(row) for row in rows[:limit]],
            'next_offset': offset + limit if len(rows) > limit else None}


@app.get('/ai/api/external-records/{record_id}')
def get_external_record(record_id: str, _=Depends(owner)):
    row = db.external_record(external_id(record_id), OWNER_ID)
    if not row:
        raise HTTPException(404, 'External record not found')
    return row


@app.post('/ai/api/external-records/{record_id}/entries')
def append_external_record(record_id: str, body: ExternalBatch, _=Depends(owner)):
    try:
        return db.append_external_entries(external_id(record_id), OWNER_ID, [entry.model_dump() for entry in body.entries])
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except sqlite3.IntegrityError:
        raise HTTPException(409, 'Conflicting external record entry')
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get('/ai/api/external-records/{record_id}/entries')
def get_external_entries(record_id: str, after: int = Query(0, ge=0, le=2147483647),
                         limit: int = Query(32, ge=1, le=64), _=Depends(owner)):
    record = get_external_record(record_id)
    rows = db.many('SELECT payload FROM external_work_entries WHERE record_id=? AND seq>? ORDER BY seq LIMIT ?',
                   (record_id, after, limit))
    entries = [json.loads(row['payload']) for row in rows]
    cursor = entries[-1]['seq'] if entries else after
    return {'entries': entries, 'next_after': cursor, 'has_more': cursor < record['last_seq']}


class Login(BaseModel):
    username: str
    password: str


async def authenticate_owner(username: str, password: str):
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            result = await client.post(f"{AUTH_URL}/login", json={"username_or_email": username, "password": password})
        except httpx.HTTPError:
            raise HTTPException(503, "Auth service unavailable")
    if result.status_code != 200:
        raise HTTPException(401, "Invalid login")
    try:
        data = result.json()
        payload = jwt.decode(data["access_token"], JWT_SECRET, algorithms=["HS256"])
        subject = int(payload["sub"])
    except (JWTError, KeyError, ValueError, TypeError):
        raise HTTPException(502, "Auth response invalid")
    if subject != OWNER_ID or payload.get("username") != "yh":
        raise HTTPException(403, "This account cannot use AI Manager")
    return data["access_token"]


@app.post("/ai/api/login")
async def login(body: Login, response: Response):
    token = await authenticate_owner(body.username, body.password)
    response.set_cookie("ai_session", token, httponly=True, secure=True,
                        samesite="strict", max_age=7 * 86400, path="/ai")
    return {"username": "yh"}


@app.post("/ai/api/logout")
def logout(response: Response, request: Request):
    db.remove_mobile_push(digest(request.cookies.get("ai_session", "")))
    response.delete_cookie("ai_session", path="/ai")
    return {"ok": True}


@app.get("/ai/api/me")
def me(_=Depends(owner)):
    return {"username": "yh", "capabilities": {"external_records": True, "workbench": True}}


class TaskIn(BaseModel):
    title: str | None = Field(default=None, max_length=180)
    prompt: str = Field(min_length=1, max_length=60000)
    machine: str = Field(min_length=1, max_length=80)
    provider: str = Field(pattern="^(codex|agy|both)$")
    codex_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    codex_effort: str | None = Field(default=None, pattern="^(none|low|medium|high|xhigh|max|ultra)$")
    agy_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    agy_effort: str | None = Field(default=None, pattern="^(low|medium|high|max)$")
    cwd: str = Field(min_length=1, max_length=1000)
    interactive: bool | None = None
    codex_mode: Literal['direct', 'plan', 'goal'] = Field(default='direct', description='Native Codex mode; Plan/Goal require VPS Codex persistent conversations')
    plan_only: bool = False
    discussion: bool = False
    review: bool = False
    backup: bool = True


class AiPresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    provider: str = Field(pattern="^(codex|agy|both)$")
    codex_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    codex_effort: str | None = Field(default=None, pattern="^(none|low|medium|high|xhigh|max|ultra)$")
    agy_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    agy_effort: str | None = Field(default=None, pattern="^(low|medium|high|max)$")
    machine: str = Field(min_length=1, max_length=80)
    review: bool = False
    backup: bool = True
    is_default: bool = False


def validate_ai_settings(codex_model, codex_effort):
    if codex_model == "gpt-6-astra" and codex_effort == "none":
        raise HTTPException(400, "GPT-6 Astra does not support none reasoning effort")


def validate_machine(machine):
    if machine != "vps" and not db.one("SELECT name FROM machines WHERE name=? AND disabled=0", (machine,)):
        avail = ["vps"] + [r["name"] for r in db.many("SELECT name FROM machines WHERE disabled=0 AND name!='vps' ORDER BY name")]
        raise HTTPException(400, f'Unknown machine "{machine}"; available: {", ".join(avail)}')


def validate_destination(machine, cwd):
    validate_machine(machine)
    if machine == "vps" and not Path(cwd).is_dir():
        raise HTTPException(400, "Directory does not exist on VPS")


class WorkspaceIn(BaseModel):
    machine: str = "vps"
    name: str = Field(min_length=1, max_length=100)


class WorkspaceArchiveIn(BaseModel):
    machine: str = "vps"
    cwd: str
    archived: bool


def workspace_registry():
    with db.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS workspace_registry (machine TEXT, cwd TEXT, archived INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(machine,cwd))")


@app.post("/ai/api/workspaces")
def create_workspace(body: WorkspaceIn, _=Depends(owner)):
    validate_machine(body.machine)
    if body.machine != "vps":
        raise HTTPException(400, "新建資料夾目前支援 VPS；其他機器請先建立資料夾，再手動指定路徑。")
    name = body.name.strip()
    if not re.fullmatch(r"[\w-][\w .-]{0,99}", name) or name in (".", ".."):
        raise HTTPException(400, "專案名稱不可包含路徑分隔符號或特殊符號")
    root = Path(os.environ.get("AI_MANAGER_PROJECT_ROOT", Path(__file__).parent.parent)).resolve()
    path = root / name
    try:
        path.mkdir(mode=0o755)
    except FileExistsError:
        raise HTTPException(409, "同名路徑已存在，請選擇原有專案或更換名稱")
    except OSError:
        raise HTTPException(400, "無法建立專案資料夾，請檢查專案根目錄權限")
    return {"name": name, "cwd": str(path)}


@app.put("/ai/api/workspaces/archive")
def archive_workspace(body: WorkspaceArchiveIn, _=Depends(owner)):
    validate_machine(body.machine)
    workspace_registry()
    with db.connect() as conn:
        conn.execute("INSERT INTO workspace_registry(machine,cwd,archived) VALUES(?,?,?) ON CONFLICT(machine,cwd) DO UPDATE SET archived=excluded.archived",
                     (body.machine, body.cwd, int(body.archived)))
    return {"archived": body.archived}


def _workspaces_for_machine(machine: str, *, include_machine: bool = False) -> list[dict]:
    paths = set()
    if machine == "vps":
        root = Path(os.environ.get("AI_MANAGER_PROJECT_ROOT", Path(__file__).parent.parent))
        if root.is_dir():
            paths.update(
                str(path.resolve()) for path in root.iterdir()
                if path.is_dir() and not path.name.startswith(".") and not db._is_non_primary_workspace_path(str(path))
            )
    for row in db.many("""SELECT cwd FROM tasks WHERE machine=?
                          UNION SELECT cwd FROM projects WHERE machine=?
                          UNION SELECT s.cwd FROM schedules s
                          JOIN ai_presets p ON p.id=s.preset_id WHERE p.machine=?""",
                       (machine, machine, machine)):
        if row["cwd"] and (machine != "vps" or Path(row["cwd"]).is_dir()):
            resolved = str(Path(row["cwd"]).resolve()) if machine == "vps" else row["cwd"]
            if not db._is_non_primary_workspace_path(resolved):
                paths.add(resolved)
    for row in db.many("SELECT cwd FROM machine_workspaces WHERE machine=?", (machine,)):
        if row["cwd"]:
            resolved = str(Path(row["cwd"]).resolve()) if machine == "vps" and Path(row["cwd"]).is_dir() else row["cwd"]
            if not db._is_non_primary_workspace_path(resolved):
                paths.add(resolved)
    sync_map = {
        row["cwd"]: row
        for row in db.many("SELECT * FROM machine_workspaces WHERE machine=?", (machine,))
    }
    items = []
    for path in paths:
        entry = {
            "name": path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1] or path,
            "cwd": path,
        }
        if include_machine:
            entry["machine"] = machine
        s = sync_map.get(path)
        if s:
            entry.update({
                "machine": machine,
                "repo_key": s.get("repo_key"),
                "branch": s.get("branch"),
                "head_sha": s.get("head_sha"),
                "dirty_count": s.get("dirty_count", 0),
                "has_unpushed": bool(s.get("has_unpushed")),
            })
        items.append(entry)
    workspace_registry()
    archived = {row["cwd"] for row in db.many("SELECT cwd FROM workspace_registry WHERE machine=? AND archived=1", (machine,))}
    for item in items:
        if item["cwd"] in archived:
            item["archived"] = True
    return sorted(items, key=lambda item: (item["name"].casefold(), item["cwd"]))


@app.get("/ai/api/workspaces")
def workspaces(machine: str = "vps", _=Depends(owner)):
    if (machine or "").strip().lower() == "all":
        machines = ["vps"] + [
            r["name"] for r in db.many("SELECT name FROM machines WHERE disabled=0 AND name!='vps' ORDER BY name")
        ]
        all_items: list[dict] = []
        for m in machines:
            all_items.extend(_workspaces_for_machine(m, include_machine=True))
        return sorted(all_items, key=lambda item: (item["machine"] != "vps", item["machine"].casefold(), item["name"].casefold(), item["cwd"]))
    validate_machine(machine)
    return _workspaces_for_machine(machine)


@app.get("/ai/api/presets")
def ai_presets(_=Depends(owner)):
    return db.list_ai_presets()


@app.post("/ai/api/presets")
def create_ai_preset(body: AiPresetIn, _=Depends(owner)):
    validate_ai_settings(body.codex_model, body.codex_effort)
    validate_machine(body.machine)
    if not body.name.strip():
        raise HTTPException(400, "Preset name is required")
    try:
        return db.save_ai_preset(body.name.strip(), body.provider, body.machine,
                                 body.codex_model, body.codex_effort, body.agy_model,
                                 body.agy_effort, body.review, body.backup, body.is_default)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Preset name already exists")


@app.put("/ai/api/presets/{preset_id}")
def update_ai_preset(preset_id: str, body: AiPresetIn, _=Depends(owner)):
    if not db.one("SELECT id FROM ai_presets WHERE id=?", (preset_id,)):
        raise HTTPException(404, "Preset not found")
    validate_ai_settings(body.codex_model, body.codex_effort)
    validate_machine(body.machine)
    if not body.name.strip():
        raise HTTPException(400, "Preset name is required")
    try:
        return db.save_ai_preset(body.name.strip(), body.provider, body.machine,
                                 body.codex_model, body.codex_effort, body.agy_model,
                                 body.agy_effort, body.review, body.backup,
                                 body.is_default, preset_id)
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Preset name already exists")


@app.delete("/ai/api/presets/{preset_id}")
def remove_ai_preset(preset_id: str, _=Depends(owner)):
    if db.one("SELECT 1 FROM projects WHERE status NOT IN ('draft','complete') AND (simple_preset_id=? OR difficult_preset_id=?) LIMIT 1",
              (preset_id, preset_id)) or db.one("SELECT 1 FROM schedules WHERE enabled=1 AND preset_id=? LIMIT 1", (preset_id,)):
        raise HTTPException(409, "Preset is used by an active project or schedule")
    if not db.delete_ai_preset(preset_id):
        raise HTTPException(404, "Preset not found")
    return {"ok": True}


@app.post("/ai/api/tasks")
def create_task(body: TaskIn, _=Depends(owner)):
    if body.plan_only and body.provider != "codex":
        raise HTTPException(400, "規劃模式目前支援 Codex")
    if body.provider != "both" and body.discussion:
        raise HTTPException(400, "Discussion requires both AIs")
    if body.provider == "both" and not body.discussion:
        raise HTTPException(400, "Both AIs require discussion mode")
    validate_ai_settings(body.codex_model, body.codex_effort)
    validate_destination(body.machine, body.cwd)
    return db.create_task(body.title, body.prompt, body.machine, body.provider,
                          body.cwd, body.discussion, body.review, body.backup,
                          body.codex_model, body.codex_effort, body.agy_model, body.agy_effort,
                          plan_only=body.plan_only,
                          codex_mode=body.codex_mode,
                          interactive=conversations.eligible(body.machine, body.provider, body.discussion, body.interactive))


class QuickTaskIn(BaseModel):
    interactive: bool | None = None
    codex_mode: Literal['direct', 'plan', 'goal'] = Field(default='direct', description='Native Codex mode; Plan/Goal require VPS Codex persistent conversations')
    plan_only: bool = False
    prompt: str = Field(min_length=1, max_length=60000)
    title: str | None = Field(default=None, max_length=180)
    preset_id: str | None = None
    cwd: str = Field(min_length=1, max_length=1000)


@app.post("/ai/api/tasks/from-preset")
def create_task_from_preset(body: QuickTaskIn, _=Depends(owner)):
    preset = db.one("SELECT * FROM ai_presets WHERE id=?", (body.preset_id,)) if body.preset_id else \
             db.one("SELECT * FROM ai_presets WHERE is_default=1")
    if not preset:
        raise HTTPException(409, "No default preset is available")
    if body.plan_only and preset["provider"] != "codex":
        raise HTTPException(400, "規劃模式目前支援 Codex")
    prompt = body.prompt
    if not prompt.strip():
        raise HTTPException(400, "Task description is required")
    title = body.title
    validate_ai_settings(preset["codex_model"], preset["codex_effort"])
    validate_destination(preset["machine"], body.cwd)
    return db.create_task(title, prompt, preset["machine"], preset["provider"], body.cwd,
                          preset["provider"] == "both", bool(preset["review"]), bool(preset["backup"]),
                          preset["codex_model"], preset["codex_effort"],
                          preset["agy_model"], preset["agy_effort"],
                          plan_only=body.plan_only,
                          codex_mode=body.codex_mode,
                          interactive=conversations.eligible(preset["machine"], preset["provider"],
                                                            preset["provider"] == "both", body.interactive))


class DraftIn(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    idea: str = Field(min_length=1, max_length=60000)


class PublishProjectIn(BaseModel):
    machine: str = Field(min_length=1, max_length=80)
    cwd: str = Field(min_length=1, max_length=1000)
    simple_preset_id: str
    difficult_preset_id: str


class DirectionIn(BaseModel):
    note: str = Field(min_length=1, max_length=20000)


@app.get("/ai/api/projects")
def projects(_=Depends(owner)):
    return db.many("SELECT * FROM projects ORDER BY updated_at DESC LIMIT 200")


@app.post("/ai/api/projects")
def new_project(body: DraftIn, _=Depends(owner)):
    if not body.title.strip() or not body.idea.strip():
        raise HTTPException(400, "Title and idea are required")
    return workflows.create_project(body.title.strip(), body.idea.strip())


@app.get("/ai/api/projects/{project_id}")
def get_project(project_id: str, _=Depends(owner)):
    row = workflows.project(project_id)
    if not row:
        raise HTTPException(404, "Project not found")
    return row


@app.put("/ai/api/projects/{project_id}")
def update_project(project_id: str, body: DraftIn, _=Depends(owner)):
    if not body.title.strip() or not body.idea.strip():
        raise HTTPException(400, "Title and idea are required")
    try:
        return workflows.edit_draft(project_id, body.title.strip(), body.idea.strip())
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/ai/api/projects/{project_id}/publish")
def publish_project(project_id: str, body: PublishProjectIn, _=Depends(owner)):
    validate_destination(body.machine, body.cwd)
    try:
        return workflows.publish_project(project_id, body.machine, body.cwd,
                                         body.simple_preset_id, body.difficult_preset_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/ai/api/projects/{project_id}/approve-direction")
def approve_project_direction(project_id: str, _=Depends(owner)):
    try:
        return workflows.approve_direction(project_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/ai/api/projects/{project_id}/revise-direction")
def revise_project_direction(project_id: str, body: DirectionIn, _=Depends(owner)):
    try:
        return workflows.revise_direction(project_id, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


class ProjectResolutionIn(BaseModel):
    action: str = Field(pattern="^(retry|fix|complete)$")
    note: str = Field(default="", max_length=20000)


@app.post("/ai/api/projects/{project_id}/resolve")
def resolve_project(project_id: str, body: ProjectResolutionIn, _=Depends(owner)):
    try:
        return workflows.resolve_project(project_id, body.action, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


class StagePolicy(BaseModel):
    providers: list[Literal['codex', 'agy']] = Field(min_length=1, max_length=2)
    model: str | None = Field(default=None, max_length=80)
    effort: str | None = Field(default=None, max_length=20)
    model_family: Literal['gemini'] | None = None


class CoordinatedProjectIn(DraftIn):
    acceptance: str = Field(min_length=1, max_length=20000)
    skip_research: bool = False
    research: StagePolicy = Field(default_factory=lambda: StagePolicy(providers=['agy'], model_family='gemini'))
    plan: StagePolicy = Field(default_factory=lambda: StagePolicy(providers=['codex']))
    execute: StagePolicy = Field(default_factory=lambda: StagePolicy(providers=['codex']))
    review: StagePolicy = Field(default_factory=lambda: StagePolicy(providers=['codex']))


class CoordinationActionIn(BaseModel):
    action: Literal['start', 'dispatch', 'retry', 'accept_plan', 'complete', 'attention', 'approve_result']
    operation_key: str = Field(min_length=1, max_length=100)
    expected_version: int = Field(ge=1)
    # True only after the user asks ChatGPT to coordinate this goal autonomously.
    autonomous_authorized: bool = False
    machine: str | None = None
    cwd: str | None = None
    stage: Literal['research', 'plan', 'execute', 'review', 'fix'] | None = None
    provider: Literal['codex', 'agy'] | None = None
    model: str | None = Field(default=None, max_length=80)
    effort: str | None = Field(default=None, max_length=20)
    difficulty: Literal['simple', 'moderate', 'complex'] | None = None
    reason: str = Field(default='', max_length=2000)
    instruction: str = Field(default='', max_length=20000)
    note: str = Field(default='', max_length=20000)


def coordination_actor():
    from mcp.server.auth.middleware.auth_context import get_access_token
    token = get_access_token()
    return f'chatgpt:{token.client_id}:{token.subject}' if token else 'user'


@app.get('/ai/api/model-capabilities')
def get_model_capabilities(machine: str = 'vps', refresh: bool = False, _=Depends(owner)):
    validate_machine(machine)
    return model_capabilities.catalog(machine, refresh)


@app.post('/ai/api/coordinated-projects')
def create_coordinated_project(body: CoordinatedProjectIn, _=Depends(owner)):
    if not body.title.strip() or not body.idea.strip() or not body.acceptance.strip():
        raise HTTPException(400, 'Title, goal and acceptance criteria are required')
    policies = {stage: getattr(body, stage).model_dump() for stage in ('research', 'plan', 'execute', 'review')}
    for policy in policies.values():
        if policy['model_family'] == 'gemini' and (policy['providers'] != ['agy'] or policy['model'] and not policy['model'].startswith('gemini-')):
            raise HTTPException(400, 'Gemini family requires Antigravity and a Gemini model')
        if (policy['model'] or policy['effort']) and len(policy['providers']) != 1:
            raise HTTPException(400, 'An explicit model/effort requires one provider')
    actor = coordination_actor()
    return workflows.create_coordinated(body.title.strip(), body.idea, body.acceptance, policies,
                                       body.skip_research, actor if actor.startswith('chatgpt:') else None)


@app.post('/ai/api/projects/{project_id}/coordinate')
def coordinate_project(project_id: str, body: CoordinationActionIn, _=Depends(owner)):
    if body.action == 'start':
        if not body.autonomous_authorized:
            raise HTTPException(400, 'Explicit user authorization for autonomous coordination is required')
        if body.machine != 'vps' or not body.cwd:
            raise HTTPException(400, 'Coordinated projects currently require a VPS workspace')
        validate_destination(body.machine, body.cwd)
    if body.action in {'dispatch', 'retry'}:
        if not all((body.stage, body.provider, body.model, body.effort, body.difficulty, body.reason.strip())):
            raise HTTPException(400, 'Stage, provider, model, effort, difficulty and selection reason are required')
    if body.action in {'accept_plan', 'complete', 'attention', 'approve_result'} and not body.note.strip():
        raise HTTPException(400, 'A decision reason is required')
    request = body.model_dump(exclude={'operation_key', 'expected_version'})
    try:
        return workflows.coordinate(project_id, body.operation_key, body.expected_version, request, coordination_actor())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


class ScheduleIn(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    prompt: str = Field(min_length=1, max_length=60000)
    cron: str = Field(min_length=9, max_length=100)
    timezone: str = Field(min_length=1, max_length=100)
    preset_id: str
    cwd: str = Field(min_length=1, max_length=1000)


@app.get("/ai/api/schedules")
def schedules(_=Depends(owner)):
    return db.many("SELECT * FROM schedules ORDER BY created_at DESC")


@app.post("/ai/api/schedules")
def new_schedule(body: ScheduleIn, _=Depends(owner)):
    if not body.title.strip() or not body.prompt.strip():
        raise HTTPException(400, "Title and prompt are required")
    try:
        settings = workflows.preset(body.preset_id)
        slash_commands.creation_settings(body.prompt, settings["provider"])
        validate_destination(settings["machine"], body.cwd)
        return workflows.create_schedule(body.title.strip(), body.prompt, body.cron,
                                         body.timezone, body.preset_id, body.cwd)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/ai/api/schedules/{schedule_id}/runs")
def schedule_runs(schedule_id: str, _=Depends(owner)):
    if not db.one("SELECT id FROM schedules WHERE id=?", (schedule_id,)):
        raise HTTPException(404, "Schedule not found")
    return db.many("""SELECT r.due_at,t.id,t.title,t.status,t.output,t.error FROM schedule_runs r
                      JOIN tasks t ON t.id=r.task_id WHERE r.schedule_id=? ORDER BY r.due_at DESC LIMIT 100""",
                   (schedule_id,))


@app.post("/ai/api/schedules/{schedule_id}/disable")
def disable_schedule(schedule_id: str, _=Depends(owner)):
    with db.connect() as conn:
        changed = conn.execute("UPDATE schedules SET enabled=0,updated_at=? WHERE id=?",
                               (db.now(), schedule_id)).rowcount
    if not changed:
        raise HTTPException(404, "Schedule not found")
    return {"ok": True}


@app.get("/ai/api/tasks")
def tasks(_=Depends(owner)):
    from task_titles import display_title
    rows = db.many(db.TASK_REVIEW_SELECT + " ORDER BY created_at DESC LIMIT 200")
    return [{**row, "display_title": display_title(row["title"])} for row in rows]


@app.get("/ai/api/tasks/{task_id}")
def task(task_id: str, _=Depends(owner)):
    row = db.one(db.TASK_REVIEW_SELECT + " WHERE tasks.id=?", (task_id,))
    if not row:
        raise HTTPException(404, "Task not found")
    from task_titles import display_title
    row["display_title"] = display_title(row["title"])
    row["interactive"] = bool(db.one("SELECT task_id FROM conversations WHERE task_id=?", (task_id,)))
    import terminals
    row['workbench'] = db.workbench_for_task(task_id)
    if row['workbench']:
        row['workbench']['stages'] = db.many('SELECT task_id,stage,provider,model,effort,state FROM project_stages WHERE project_id=? ORDER BY rowid', (row['workbench']['project_id'],))
        row['workbench']['inputs'] = db.many('SELECT client_id,state FROM workbench_inputs WHERE task_id=? ORDER BY created_at,rowid', (task_id,))
        row['workbench']['requests'] = db.workbench_requests(task_id)
    return terminals.detail(row)


@app.get("/ai/api/tasks/{task_id}/events")
def events(task_id: str, after: int = 0, _=Depends(owner)):
    return db.many("SELECT * FROM events WHERE task_id=? AND id>? ORDER BY id LIMIT 500", (task_id, after))


class Comment(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@app.post("/ai/api/tasks/{task_id}/comments")
def comment(task_id: str, body: Comment, _=Depends(owner)):
    try:
        if slash_commands.parse(body.text):
            return slash_commands.dispatch(body.text, context="conversation", task=slash_commands.task_context(task_id),
                                           client_id=secrets.token_hex(16))
        if db.one("SELECT task_id FROM conversations WHERE task_id=?", (task_id,)):
            conversations.enqueue(task_id, body.text, secrets.token_hex(16))
        else:
            db.add_comment(task_id, body.text, "yh")
    except KeyError:
        raise HTTPException(404, "Task not found")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


class ConversationMessage(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    client_id: str = Field(min_length=1, max_length=100)


class WorkbenchIn(DraftIn):
    acceptance: str = Field(min_length=1, max_length=20000)
    cwd: str = Field(min_length=1, max_length=1000)


class WorkbenchAnswer(BaseModel):
    result: dict


@app.post('/ai/api/tasks/{task_id}/workbench-requests/{request_id}/answer')
def workbench_answer(task_id: str, request_id: str, body: WorkbenchAnswer, _=Depends(owner)):
    try:
        return db.answer_workbench_request(task_id, request_id, body.result)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post('/ai/api/tasks/{task_id}/workbench-terminal/{action}')
def workbench_terminal(task_id: str, action: str, _=Depends(owner)):
    import workbench
    try:
        return workbench.terminal(task_id, action)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post('/ai/api/workbenches')
def create_workbench(body: WorkbenchIn, _=Depends(owner)):
    import workbench
    if not all(value.strip() for value in (body.title, body.idea, body.acceptance)):
        raise HTTPException(400, 'Title, goal and acceptance criteria are required')
    validate_destination('vps', body.cwd)
    return workbench.create(body.title.strip(), body.idea.strip(), body.acceptance.strip(), body.cwd)


@app.post('/ai/api/workbenches/{project_id}/{action}')
def workbench_control(project_id: str, action: str, _=Depends(owner)):
    import workbench
    try:
        return workbench.control(project_id, action)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get('/ai/api/tasks/{task_id}/workbench')
def task_workbench(task_id: str, _=Depends(owner)):
    membership = db.workbench_for_task(task_id)
    if not membership:
        return None
    result = workflows.project(membership['project_id'])
    result['inputs'] = db.many('SELECT client_id,state,created_at FROM workbench_inputs WHERE task_id=? ORDER BY created_at,rowid', (task_id,))
    return result


@app.post('/ai/api/tasks/{task_id}/workbench-message')
def workbench_message(task_id: str, body: ConversationMessage, _=Depends(owner)):
    try:
        return db.workbench_input(task_id, body.text, body.client_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/ai/api/tasks/{task_id}/conversation")
def conversation(task_id: str, _=Depends(owner)):
    try:
        return conversations.detail(task_id)
    except KeyError:
        raise HTTPException(404, "Conversation not found")


def conversation_stream_state(task_id):
    return json.dumps(db.conversation_stream_state(task_id), ensure_ascii=False)


async def conversation_stream(task_id, after, request):
    if not after:
        snapshot = await run_in_threadpool(db.conversation_snapshot, task_id)
        after = snapshot['cursor']
        yield 'event: snapshot\ndata: ' + json.dumps(snapshot, ensure_ascii=False) + '\n\n'
    last_state, heartbeat = None, time.monotonic()
    while not await request.is_disconnected():
        events = await run_in_threadpool(db.conversation_replay, task_id, after)
        for event in events:
            after = event['id']
            yield f"id: {after}\nevent: update\ndata: " + json.dumps(event['payload'], ensure_ascii=False) + '\n\n'
        serialized = await run_in_threadpool(conversation_stream_state, task_id)
        if serialized != last_state:
            yield 'event: update\ndata: ' + serialized + '\n\n'
            last_state = serialized
        if time.monotonic() - heartbeat >= 15:
            # Revalidate cookie/token during long-lived connections.
            try:
                await run_in_threadpool(owner, request)
            except HTTPException:
                yield 'event: auth-expired\ndata: {}\n\n'
                return
            yield 'event: heartbeat\ndata: {}\n\n'
            heartbeat = time.monotonic()
        await asyncio.sleep(.15 if len(events) >= 200 else .5)


@app.get('/ai/api/tasks/{task_id}/conversation/stream')
async def conversation_events(task_id: str, request: Request, after: int = Query(0, ge=0), _=Depends(owner)):
    try:
        await run_in_threadpool(conversations.row, task_id)
    except KeyError:
        raise HTTPException(404, 'Conversation not found')
    try:
        after = max(after, int(request.headers.get('last-event-id', '0')))
    except ValueError:
        raise HTTPException(400, 'Invalid event cursor')
    return StreamingResponse(conversation_stream(task_id, after, request), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'})


class ConversationAnswer(BaseModel):
    result: dict
    expected_version: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


@app.post('/ai/api/tasks/{task_id}/conversation/requests/{request_id}/answer')
def conversation_answer(task_id: str, request_id: str, body: ConversationAnswer, _=Depends(owner)):
    try:
        return conversations.answer_request(task_id, request_id, body.result, expected_version=body.expected_version)
    except KeyError:
        raise HTTPException(404, 'Request not found')
    except ValueError as exc:
        raise HTTPException(409, str(exc))


class UiPreferences(BaseModel):
    model_switch_default: Literal['next_turn', 'immediate'] = 'next_turn'


@app.get('/ai/api/preferences')
def ui_preferences(_=Depends(owner)):
    return db.ui_preferences()


@app.put('/ai/api/preferences')
def save_ui_preferences(body: UiPreferences, _=Depends(owner)):
    return db.save_ui_preferences(body.model_switch_default)


class ConversationSettings(BaseModel):
    apply_when: Literal['next_turn', 'immediate'] | None = None
    model: str | None = Field(default=None, min_length=1, max_length=80)
    effort: Literal['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'] | None = None
    mode: Literal['direct', 'plan', 'goal'] = 'direct'


@app.put('/ai/api/tasks/{task_id}/conversation/settings')
def conversation_settings(task_id: str, body: ConversationSettings, _=Depends(owner)):
    try:
        conversations.row(task_id)
        if body.model:
            catalog = codex_models()
            if catalog['available']:
                model = next((item for item in catalog['models'] if item['id'] == body.model), None)
                if not model or (body.effort and body.effort not in model['efforts']):
                    raise HTTPException(400, '模型或推理強度不在 VPS 可用清單中')
        return conversations.queue_settings(task_id, body.model_dump())
    except KeyError:
        raise HTTPException(404, 'Conversation not found')
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get("/ai/api/commands")
def command_catalog(context: str = Query("create", pattern="^(create|conversation)$"),
                    task_id: str | None = None, provider: str = "codex", _=Depends(owner)):
    task = slash_commands.task_context(task_id) if task_id else {"provider": provider, "interactive": False}
    return slash_commands.catalog(context, task)


class CommandInput(BaseModel):
    text: str = Field(min_length=1, max_length=60000)
    client_id: str = Field(min_length=1, max_length=120)
    confirmed: bool = False


@app.post("/ai/api/tasks/{task_id}/commands")
def task_command(task_id: str, body: CommandInput, _=Depends(owner)):
    return slash_commands.dispatch(body.text, context="conversation", task=slash_commands.task_context(task_id),
                                   client_id=body.client_id, confirmed=body.confirmed)


@app.post("/ai/api/tasks/{task_id}/messages")
def conversation_message(task_id: str, body: ConversationMessage, _=Depends(owner)):
    try:
        return conversations.enqueue(task_id, body.text, body.client_id)
    except KeyError:
        raise HTTPException(404, "Conversation not found")
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/ai/api/tasks/{task_id}/conversation/{action}")
def conversation_action(task_id: str, action: str, _=Depends(owner)):
    try:
        membership = db.workbench_for_task(task_id)
        if membership and membership['coordinator_task_id'] == task_id and action in ('interrupt', 'close'):
            import workbench
            workbench.control(membership['project_id'], 'stop')
            return conversations.row(task_id)
        return conversations.control(task_id, action)
    except KeyError:
        raise HTTPException(404, "Conversation not found")
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/ai/api/tasks/{task_id}/cancel")
def cancel(task_id: str, _=Depends(owner)):
    if db.one("SELECT task_id FROM conversations WHERE task_id=?", (task_id,)):
        return conversations.control(task_id, "close")
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not row:
        raise HTTPException(404, "Task not found")
    if row["status"] in {"delivered", "failed", "canceled"}:
        return row
    updated = db.update(task_id, row["version"], status="canceled")
    db.cancel_desktop_jobs(task_id)
    db.event(task_id, "canceled", "使用者取消任務")
    return updated


@app.post("/ai/api/tasks/{task_id}/resume")
def resume(task_id: str, _=Depends(owner)):
    if db.coordinated_task(task_id):
        raise HTTPException(409, 'Retry this stage through the coordinated project tools')
    if db.one("SELECT task_id FROM conversations WHERE task_id=?", (task_id,)):
        try:
            return conversations.control(task_id, "recover")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not row or row["status"] not in {"paused", "failed"}:
        raise HTTPException(409, "Task cannot be resumed")
    if row["machine"] == "vps":
        import terminals
        if terminals.running(task_id):
            raise HTTPException(409, "Previous tmux worker is still exiting; retry shortly")
    updated = db.update(task_id, row["version"], status="queued", error=None)
    db.event(task_id, "resume", "使用者要求接續任務")
    return updated


@app.post("/ai/api/tasks/{task_id}/approve")
def approve(task_id: str, _=Depends(owner)):
    try:
        return db.approve_task(task_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.get("/ai/api/machines")
def machines(_=Depends(owner)):
    return [{"name": "vps", "last_seen": db.now()}] + db.many(
        "SELECT name,last_seen,disabled FROM machines ORDER BY name")


@app.get("/ai/api/quota/history")
def codex_quota_history(limit: int = Query(50, ge=1, le=200),
                        before: int | None = Query(None, ge=1), _=Depends(owner)):
    return db.quota_history(limit, before)


@app.get("/ai/api/quota")
def codex_quota(source: str = Query("api", pattern="^(api|login|manual)$"), _=Depends(owner)):
    report = None
    try:
        report = quota.read()
        result = {"available": True, "checked_at": db.now(), "limits": report.get("rateLimitsByLimitId") or
                  report.get("rateLimits"), "reset_at": quota.next_reset(report)}
    except Exception as exc:
        result = {"available": False, "checked_at": db.now(), "error": str(exc)}
    result["id"] = db.record_quota(result, report, source)
    return result


@app.get("/ai/api/codex/models")
def codex_models(_=Depends(owner)):
    with _model_lock:
        if time.monotonic() < _model_cache["expires_at"]:
            return {"available": True, "models": _model_cache["models"]}
        try:
            models = []
            for item in quota.models():
                model_id = item.get("model") or item.get("id")
                if not model_id or item.get("hidden"):
                    continue
                models.append({
                    "id": model_id,
                    "name": item.get("displayName") or model_id,
                    "default_effort": item.get("defaultReasoningEffort"),
                    "efforts": [effort["reasoningEffort"] for effort in
                                item.get("supportedReasoningEfforts", []) if effort.get("reasoningEffort")],
                    "is_default": bool(item.get("isDefault")),
                })
            if not models:
                raise RuntimeError("Codex returned no available models")
            _model_cache.update(models=models, expires_at=time.monotonic() + 300)
            return {"available": True, "models": models}
        except Exception as exc:
            return {"available": False, "models": [], "error": str(exc)}


class MachineIn(BaseModel):
    name: str = Field(pattern="^[a-zA-Z0-9_-]{2,40}$")


@app.post("/ai/api/machines")
def add_machine(body: MachineIn, _=Depends(owner)):
    if body.name == "vps":
        raise HTTPException(400, "Reserved machine name")
    token = secrets.token_urlsafe(36)
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO machines(name,token_hash,last_seen,disabled) VALUES(?,?,NULL,0)",
                     (body.name, digest(token)))
    return {"name": body.name, "token": token}


@app.post("/ai/api/machines/{name}/disable")
def disable_machine(name: str, _=Depends(owner)):
    with db.connect() as conn:
        result = conn.execute("UPDATE machines SET disabled=1 WHERE name=?", (name,))
        if result.rowcount != 1:
            raise HTTPException(404, "Machine not found")
    return {"ok": True}


@app.post("/ai/api/device/start")
def device_start():
    code = secrets.token_hex(4).upper()
    token = secrets.token_urlsafe(36)
    with db.connect() as conn:
        conn.execute("DELETE FROM device_codes WHERE expires_at<?", (db.now(),))
        pending = conn.execute("SELECT COUNT(*) FROM device_codes").fetchone()[0]
        if pending >= 50:
            raise HTTPException(429, "Too many pending device logins")
        conn.execute("INSERT INTO device_codes(code,token_hash,expires_at) VALUES(?,?,?)",
                     (code, digest(token), db.now() + 600))
    return {"code": code, "token": token, "verification_url": "/ai/#devices"}


@app.post("/ai/api/device/{code}/approve")
def device_approve(code: str, _=Depends(owner)):
    with db.connect() as conn:
        result = conn.execute("UPDATE device_codes SET approved=1 WHERE code=? AND expires_at>?",
                              (code.upper(), db.now()))
        if result.rowcount != 1:
            raise HTTPException(404, "Device code expired")
    return {"ok": True}


class DeviceProof(BaseModel):
    token: str


@app.post("/ai/api/device/{code}/status")
def device_status(code: str, body: DeviceProof):
    token = body.token
    row = db.one("SELECT * FROM device_codes WHERE code=? AND token_hash=?", (code.upper(), digest(token)))
    if not row or row["expires_at"] <= db.now():
        raise HTTPException(404, "Device code expired")
    if row["approved"]:
        with db.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO cli_tokens(token_hash,created_at) VALUES(?,?)",
                         (digest(token), db.now()))
            conn.execute("DELETE FROM device_codes WHERE code=?", (code.upper(),))
        return {"approved": True}
    return {"approved": False}


@app.post("/ai/api/agent/claim")
def agent_claim(name=Depends(machine_auth)):
    with db.connect() as conn:
        conn.execute("UPDATE machines SET last_seen=? WHERE name=?", (db.now(), name))
    task = db.claim(name, f"agent:{name}")
    if task:
        step = db.plan_step_for_task(task["id"])
        if step:
            plan = db.one("SELECT id,title,sync_branch,repo_key FROM plans WHERE id=?", (step["plan_id"],))
            task["plan_id"] = step["plan_id"]
            task["step_id"] = step["id"]
            task["step_seq"] = step["seq"]
            task["step_title"] = step["title"]
            task["sync_branch"] = plan["sync_branch"] if plan else None
            task["plan_title"] = plan["title"] if plan else None
    return task


class AgentHeartbeat(BaseModel):
    platform: str = Field(default="", max_length=60)
    tools: dict = Field(default_factory=dict)
    workspace_roots: list[str] = Field(default_factory=list)
    workspaces: list[dict] | None = None
    active_task_id: str | None = Field(default=None, max_length=64)


@app.post("/ai/api/agent/heartbeat")
def agent_heartbeat(body: AgentHeartbeat, name=Depends(machine_auth)):
    db.upsert_machine_sync(
        name,
        platform_name=body.platform,
        tools=body.tools,
        workspace_roots=body.workspace_roots,
        workspaces=body.workspaces,
        active_task_id=body.active_task_id,
    )
    plans.advance_plans()
    return {"ok": True, "machine": name, "ts": db.now()}


class AgentSyncUpdate(BaseModel):
    sync_head_before: str | None = Field(default=None, max_length=64)
    sync_head_after: str | None = Field(default=None, max_length=64)
    sync_status: str | None = Field(default=None, max_length=200)


@app.post("/ai/api/agent/tasks/{task_id}/sync")
def agent_task_sync(task_id: str, body: AgentSyncUpdate, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.update_plan_step_sync(
        task_id,
        sync_head_before=body.sync_head_before,
        sync_head_after=body.sync_head_after,
        sync_status=body.sync_status,
    )
    return {"ok": True}


class AgentAcpRuntime(BaseModel):
    pid: int | None = None
    clear_pid: int | None = None
    thread_id: str | None = None
    output: str | None = None


@app.post("/ai/api/agent/tasks/{task_id}/acp/runtime")
def agent_acp_runtime(task_id: str, body: AgentAcpRuntime, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.acp_runtime(task_id, pid=body.pid, clear_pid=body.clear_pid, thread_id=body.thread_id, output=body.output)
    db.heartbeat(task_id, f"agent:{name}")
    return {"ok": True}


@app.post("/ai/api/agent/tasks/{task_id}/acp/heartbeat")
def agent_acp_heartbeat(task_id: str, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    ok = bool(db.heartbeat(task_id, f"agent:{name}"))
    return {"ok": ok}


class AgentAcpRequestCreate(BaseModel):
    connection: str = Field(min_length=1, max_length=120)
    method: str = Field(min_length=1, max_length=120)
    params: dict = Field(default_factory=dict)


@app.post("/ai/api/agent/tasks/{task_id}/acp/request")
def agent_acp_request_create(task_id: str, body: AgentAcpRequestCreate, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    key = db.save_acp_request(task_id, body.connection, body.method, body.params)
    try:
        step = db.plan_step_for_task(task_id)
        kind = "需要權限確認" if body.method == "session/request_permission" else "需要回答問題"
        if step:
            plan = db.one("SELECT title FROM plans WHERE id=?", (step["plan_id"],))
            title_text = plan["title"] if plan else "AI 計畫"
            web_push.notify_all(
                title=f"AI Manager：{kind}（{name}）",
                body=f"{title_text} — 步驟 {step['seq']}：{step['title']}",
                url=f"/ai/?plan={step['plan_id']}&step={step['id']}",
                tag=f"acp-{key}",
            )
    except Exception:
        pass
    plans.advance_plans()
    return {"key": key}


@app.get("/ai/api/agent/tasks/{task_id}/acp/request/{key}")
def agent_acp_request_take(task_id: str, key: str, connection: str = Query(...), name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    return {"response": db.take_acp_answer(key, connection)}


class AgentAcpStateBody(BaseModel):
    state: str = Field(min_length=1, max_length=40)


@app.post("/ai/api/agent/tasks/{task_id}/acp/request/{key}/finish")
def agent_acp_request_finish(task_id: str, key: str, body: AgentAcpStateBody, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.finish_acp_request(key, body.state)
    return {"ok": True}


class AgentAcpConnBody(BaseModel):
    connection: str = Field(min_length=1, max_length=120)


@app.post("/ai/api/agent/tasks/{task_id}/acp/resolve")
def agent_acp_resolve(task_id: str, body: AgentAcpConnBody, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.resolve_acp_requests(task_id, body.connection)
    return {"ok": True}


@app.post("/ai/api/agent/tasks/{task_id}/acp/expire")
def agent_acp_expire(task_id: str, body: AgentAcpConnBody, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.expire_acp_requests(task_id, body.connection)
    return {"ok": True}


@app.post("/ai/api/agent/tasks/{task_id}/acp/inputs/take")
def agent_acp_inputs_take(task_id: str, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    return {"inputs": db.take_acp_inputs(task_id)}


@app.post("/ai/api/agent/tasks/{task_id}/acp/inputs/settle")
def agent_acp_inputs_settle(task_id: str, body: AgentAcpStateBody, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.settle_acp_inputs(task_id, body.state)
    return {"ok": True}


@app.get("/ai/api/agent/tasks/{task_id}")
def agent_task(task_id: str, name=Depends(machine_auth)):
    row = db.one("SELECT * FROM tasks WHERE id=? AND machine=?", (task_id, name))
    if not row:
        raise HTTPException(404, "Task not found")
    return row


class AgentEvent(BaseModel):
    kind: str = Field(max_length=40)
    message: str = Field(max_length=40000)


@app.post("/ai/api/agent/tasks/{task_id}/events")
def agent_event(task_id: str, body: AgentEvent, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    db.event(task_id, body.kind, body.message)
    db.heartbeat(task_id, f"agent:{name}")
    return {"ok": True}


class AgentProgress(BaseModel):
    phase: str | None = None
    output: str | None = None
    thread_codex: str | None = None
    thread_agy: str | None = None
    github_url: str | None = None


@app.post("/ai/api/agent/tasks/{task_id}/progress")
def agent_progress(task_id: str, body: AgentProgress, name=Depends(machine_auth)):
    fields = body.model_dump(exclude_none=True)
    for _ in range(4):
        row = db.one("SELECT * FROM tasks WHERE id=? AND machine=?", (task_id, name))
        if not row or row["status"] != "running" or row["lease_owner"] != f"agent:{name}":
            raise HTTPException(409, "Task is not owned by this machine")
        if not fields:
            break
        try:
            db.update(task_id, row["version"], **fields)
            break
        except ValueError:
            continue
    else:
        raise HTTPException(409, "Task changed repeatedly")
    db.heartbeat(task_id, f"agent:{name}")
    return {"ok": True}


@app.get("/ai/api/agent/tasks/{task_id}/comments")
def agent_comments(task_id: str, name=Depends(machine_auth)):
    row = db.one("SELECT machine FROM tasks WHERE id=?", (task_id,))
    if not row or row["machine"] != name:
        raise HTTPException(404, "Task not found")
    return db.many("SELECT id,message,created_at FROM events WHERE task_id=? AND kind='comment' ORDER BY id", (task_id,))


class AgentFinish(BaseModel):
    status: str
    output: str = ""
    error: str | None = None
    resume_at: int | None = None
    phase: str | None = None


@app.post("/ai/api/agent/tasks/{task_id}/finish")
def agent_finish(task_id: str, body: AgentFinish, name=Depends(machine_auth)):
    try:
        db.finish(task_id, f"agent:{name}", body.status, body.output, body.error,
                  body.resume_at, body.phase)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    plans.advance_plans()
    return {"ok": True}


@app.get("/ai/api/health")
def health():
    return {"status": "ok"}


@app.get("/ai")
def slash():
    return RedirectResponse("/ai/")


@app.get("/ai/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get('/ai/assets/{name}')
def chat_asset(name: str):
    allowed = {
        'app.js', 'app.css', 'icon-192.png', 'icon-512.png',
        'nex11-mark-light.png', 'nex11-mark-dark.png',
        'nex11-wordmark-dark.png', 'nex11-wordmark-light.png',
        'chat.js', 'chat.css', 'external-records.js', 'external-records.css', 'workbench.js', 'workbench.css',
    }
    if name not in allowed:
        raise HTTPException(404)
    return FileResponse(STATIC / name, headers={'Cache-Control': 'no-cache'})


@app.get('/ai/manifest.webmanifest')
def webmanifest():
    return FileResponse(
        STATIC / 'manifest.webmanifest',
        media_type='application/manifest+json',
        headers={'Cache-Control': 'no-cache'},
    )


@app.get('/ai/sw.js')
def service_worker():
    return FileResponse(
        STATIC / 'sw.js',
        media_type='application/javascript',
        headers={'Cache-Control': 'no-cache', 'Service-Worker-Allowed': '/ai/'},
    )


class PlanStepSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=160)
    instruction: str = Field(min_length=1, max_length=40000)
    model: str = Field(min_length=1, max_length=80)
    effort: str | None = Field(default=None, max_length=20)
    mode: Literal["execute", "plan"] = "execute"
    difficulty: Literal["simple", "moderate", "complex"] = "moderate"
    reason: str = Field(default="", max_length=500)
    machine: str | None = Field(default=None, max_length=60)
    engine: Literal["auto", "hub", "acp"] = "auto"
    add_dirs: list[str] = Field(default_factory=list, max_length=8)
    agent: str | None = Field(default=None, max_length=64)


class PlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=160)
    goal: str = Field(min_length=1, max_length=20000)
    cwd: str = Field(default="", max_length=500)
    repo_key: str | None = Field(default=None, max_length=240)
    default_machine: str = Field(default="auto", max_length=60)
    hub_project_mode: str = Field(default="outside_of_project", max_length=40)
    git_sync_mode: Literal["auto", "always", "off"] = "auto"
    steps: list[PlanStepSpec] = Field(min_length=1, max_length=30)


class PlanAppendSteps(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[PlanStepSpec] = Field(min_length=1, max_length=30)


class PlanRetryStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(default=None, max_length=80)
    effort: str | None = Field(default=None, max_length=20)
    instruction_patch: str | None = Field(default=None, max_length=10000)
    machine: str | None = Field(default=None, max_length=60)


class PlanStepMachineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine: str = Field(min_length=1, max_length=60)


class PlanStepMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=20000)
    client_id: str | None = Field(default=None, max_length=80)


class AcpAnswerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: dict


class HubMessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=20000)
    model: str | None = Field(default=None, max_length=80)


class WebPushKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=10, max_length=500)
    auth: str = Field(min_length=6, max_length=500)


class WebPushSubscribeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(min_length=10, max_length=2048)
    keys: WebPushKeys


class WebPushUnsubscribeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(min_length=10, max_length=2048)


class TerminalExecIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=command_exec.MAX_COMMAND_LENGTH)
    cwd: str | None = Field(default=None, max_length=1000)
    timeout: int = Field(default=command_exec.DEFAULT_TIMEOUT, ge=1, le=command_exec.MAX_TIMEOUT)


@app.post("/ai/api/terminal/exec")
def terminal_exec(body: TerminalExecIn, _=Depends(owner)):
    oauth.rate("terminal_exec", 30)
    actor = "mcp" if _ == "mcp" else str(_)
    result = command_exec.execute_command(
        command=body.command,
        cwd=body.cwd,
        timeout=body.timeout,
        actor=actor,
    )
    if result["blocked"]:
        if _ == "mcp":
            raise HTTPException(403, result["blocked_reason"])
        status = 400 if result["blocked_rule"] == "cwd_missing" else 403
        return JSONResponse(status_code=status, content=result)
    return result


@app.get("/ai/api/terminal/audit")
def terminal_audit(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=1000000),
    blocked_only: bool = False,
    _=Depends(owner),
):
    return db.list_terminal_audit(limit=limit, offset=offset, blocked_only=blocked_only)


@app.get("/ai/api/models")
def list_models(refresh: bool = False, _=Depends(owner)):
    return model_capabilities.agy_catalog(refresh=refresh)


@app.get("/ai/api/devices/overview")
def devices_overview(refresh_vps: bool = False, _=Depends(owner)):
    if refresh_vps or not db.one("SELECT machine FROM machine_health WHERE machine='vps'"):
        try:
            import scheduler
            scheduler.sync_vps_workspaces()
        except Exception:
            pass
    return db.list_machine_overview()


@app.get("/ai/api/plans")
def list_plans(limit: int = Query(default=100, ge=1, le=200), _=Depends(owner)):
    return plans.list_plans(limit=limit)


@app.post("/ai/api/plans")
def create_plan(body: PlanCreate, _=Depends(owner)):
    actor = "mcp" if _ == "mcp" else "user"
    try:
        return plans.create_plan(
            title=body.title,
            goal=body.goal,
            cwd=body.cwd,
            steps=[s.model_dump() for s in body.steps],
            created_by=actor,
            default_machine=body.default_machine,
            repo_key=body.repo_key,
            hub_project_mode=body.hub_project_mode,
            git_sync_mode=body.git_sync_mode,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/ai/api/plans/{plan_id}")
def get_plan(plan_id: str, include_output: bool | None = None, _=Depends(owner)):
    want_output = (False if _ == "mcp" else True) if include_output is None else bool(include_output)
    row = plans.get_plan(plan_id, include_output=want_output)
    if not row:
        raise HTTPException(404, "Plan not found")
    return row


@app.get("/ai/api/plans/{plan_id}/steps/{step_id}")
def get_step_output(plan_id: str, step_id: str, event_limit: int = Query(default=200, ge=1, le=500), _=Depends(owner)):
    row = plans.get_step_output(plan_id, step_id, event_limit=event_limit)
    if not row:
        raise HTTPException(404, "Step not found")
    return row


@app.get("/ai/api/plans/{plan_id}/steps/{step_id}/artifact")
def read_step_artifact(
    plan_id: str,
    step_id: str,
    name: str = Query(min_length=1, max_length=240),
    max_chars: int = Query(default=32000, ge=200, le=120000),
    _=Depends(owner),
):
    try:
        return plans.read_step_artifact(plan_id, step_id, name, max_chars=max_chars)
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ai/api/plans/{plan_id}/steps")
def append_steps(plan_id: str, body: PlanAppendSteps, _=Depends(owner)):
    try:
        return plans.append_steps(plan_id, [s.model_dump() for s in body.steps])
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ai/api/plans/{plan_id}/steps/{step_id}/retry")
def retry_step(plan_id: str, step_id: str, body: PlanRetryStep, _=Depends(owner)):
    try:
        return plans.retry_step(
            plan_id,
            step_id,
            model=body.model,
            effort=body.effort,
            instruction_patch=body.instruction_patch,
            machine=body.machine,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ai/api/plans/{plan_id}/steps/{step_id}/machine")
def reassign_step_machine(plan_id: str, step_id: str, body: PlanStepMachineBody, _=Depends(owner)):
    try:
        return plans.reassign_step_machine(plan_id, step_id, body.machine)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ai/api/plans/{plan_id}/steps/{step_id}/message")
def send_step_message(plan_id: str, step_id: str, body: PlanStepMessage, _=Depends(owner)):
    try:
        return plans.send_step_message(plan_id, step_id, body.text, client_id=body.client_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ai/api/plans/{plan_id}/cancel")
def cancel_plan(plan_id: str, _=Depends(owner)):
    try:
        return plans.cancel_plan(plan_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/ai/api/acp-requests/{request_id}/answer")
def answer_acp_request(request_id: str, body: AcpAnswerBody, _=Depends(owner)):
    try:
        return db.answer_acp_request(request_id, body.result)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/ai/api/hub/conversations")
def hub_conversations(
    conversation_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    project_id: str | None = None,
    include_archived: bool = False,
    _=Depends(owner),
):
    import antigravity_hub
    import hub_bridge
    try:
        if conversation_id is not None:
            clean_cid = antigravity_hub.validate_conversation_id(conversation_id)
            return antigravity_hub.get_conversation_detail(clean_cid)
        return antigravity_hub.list_conversations(
            limit=limit,
            project_id=project_id,
            include_archived=include_archived,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except hub_bridge.BridgeHTTPError as exc:
        raise HTTPException(exc.status if exc.status in (400, 404, 409) else 502, str(exc))
    except (ConnectionError, TimeoutError, OSError) as exc:
        raise HTTPException(503, f"Antigravity Hub Bridge unavailable: {exc}")


@app.post("/ai/api/hub/conversations/{conversation_id}/message")
def send_hub_message(conversation_id: str, body: HubMessageBody, _=Depends(owner)):
    import antigravity_hub
    import hub_bridge
    try:
        clean_cid = antigravity_hub.validate_conversation_id(conversation_id)
        return antigravity_hub.send_conversation_message(
            clean_cid,
            body.text,
            model=body.model,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except hub_bridge.BridgeHTTPError as exc:
        raise HTTPException(exc.status if exc.status in (400, 404, 409) else 502, str(exc))
    except (ConnectionError, TimeoutError, OSError) as exc:
        raise HTTPException(503, f"Antigravity Hub Bridge unavailable: {exc}")


@app.get("/ai/api/plans/{plan_id}/stream")
async def plan_stream(plan_id: str, request: Request, _=Depends(owner)):
    initial = await run_in_threadpool(plans.get_plan, plan_id)
    if not initial:
        raise HTTPException(404, "Plan not found")

    async def generate():
        last_fingerprint = None
        last_ping = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            snapshot = await run_in_threadpool(plans.get_plan, plan_id)
            if not snapshot:
                break
            active = next((s for s in snapshot["steps"] if s["status"] in {"waiting_input", "running"}), None)
            if not active and snapshot["steps"]:
                active = snapshot["steps"][-1]
            events = []
            if active and active.get("task_id"):
                events = await run_in_threadpool(
                    db.many,
                    "SELECT id,kind,message,created_at FROM events WHERE task_id=? ORDER BY id DESC LIMIT 120",
                    (active["task_id"],),
                )
                events.reverse()
            payload = {"plan": snapshot, "active_events": events}
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            fingerprint = hashlib.sha256(encoded.encode()).hexdigest()
            if fingerprint != last_fingerprint:
                last_fingerprint = fingerprint
                last_ping = time.monotonic()
                yield f"event: snapshot\ndata: {encoded}\n\n"
            elif time.monotonic() - last_ping >= 15:
                last_ping = time.monotonic()
                yield ": keepalive\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/ai/api/push/vapid-public-key")
def push_vapid_public_key(_=Depends(owner)):
    subs = db.list_web_push_subscriptions()
    return {"public_key": web_push.public_key(), "subscription_count": len(subs)}


@app.post("/ai/api/push/subscribe")
def push_subscribe(body: WebPushSubscribeBody, request: Request, _=Depends(owner)):
    if not body.endpoint.startswith("https://"):
        raise HTTPException(400, "Push endpoint must use HTTPS")
    saved = db.save_web_push_subscription(
        body.endpoint,
        body.keys.p256dh,
        body.keys.auth,
        user_agent=request.headers.get("user-agent", ""),
    )
    return {"ok": True, "id": saved["id"]}


@app.delete("/ai/api/push/subscribe")
def push_unsubscribe(body: WebPushUnsubscribeBody, _=Depends(owner)):
    removed = db.delete_web_push_subscription(body.endpoint)
    return {"ok": True, "removed": removed}


@app.post("/ai/api/push/test")
def push_test(_=Depends(owner)):
    result = web_push.deliver_all(
        title="AI Manager 測試通知",
        body="手機背景推播已就緒，Antigravity 需要確認或計畫完成時會通知你。",
        url="/ai/",
        tag="ai-manager-test",
    )
    return result


async def oauth_authenticate(username: str, password: str):
    await authenticate_owner(username, password)
    return str(OWNER_ID)


oauth.register_oauth_routes(app, oauth_authenticate)
mcp = create_mcp(sys.modules[__name__])
import desktop_api
desktop_api.register_routes(app, owner, machine_auth)
model_capabilities.register_routes(app, machine_auth)


class MobilePushRegistration(BaseModel):
    installation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    token: str = Field(min_length=20, max_length=4096, pattern=r"^[A-Za-z0-9_:\-]+$")


@app.post("/ai/api/mobile/push")
def register_mobile_push(body: MobilePushRegistration, request: Request, _=Depends(owner)):
    cookie = request.cookies.get("ai_session", "")
    try:
        payload = jwt.decode(cookie, JWT_SECRET, algorithms=["HS256"])
        expires = int(payload["exp"])
    except (JWTError, KeyError, ValueError, TypeError):
        raise HTTPException(401, "Mobile login required")
    db.register_mobile_push(body.token, digest(cookie), expires, body.installation_id)
    return {"enabled": mobile_push.configured(), "subscription_id": digest(digest(cookie) + body.token)}


@app.delete("/ai/api/mobile/push")
def unregister_mobile_push(request: Request, _=Depends(owner)):
    db.remove_mobile_push(digest(request.cookies.get("ai_session", "")))
    return {"ok": True}


@app.get("/ai/api/mobile/attention")
def mobile_attention(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), _=Depends(owner)):
    items = db.mobile_attention_items()
    return {"items": items[offset:offset+limit], "total": len(items)}


@app.get("/ai/api/mobile/push/status")
def mobile_push_status(request: Request, _=Depends(owner)):
    devices = db.mobile_push_devices()
    return {"configured": mobile_push.configured(),
            "registered": any(d['session_hash'] == digest(request.cookies.get('ai_session', '')) for d in devices)}


@app.get("/ai/api/mobile/tasks/{task_id}/answers/{request_id}")
def mobile_answer_receipt(task_id: str, request_id: str, _=Depends(owner)):
    try:
        return db.mobile_answer_receipt(task_id, request_id)
    except KeyError:
        raise HTTPException(404, "Request not found")


@app.post("/ai/api/mobile/push/test")
def mobile_push_test(request: Request, _=Depends(owner)):
    if not mobile_push.configured():
        raise HTTPException(503, "Firebase 尚未設定")
    devices = [d for d in db.mobile_push_devices() if d['session_hash'] == digest(request.cookies.get('ai_session', ''))]
    if not devices:
        raise HTTPException(409, "這次登入尚未註冊推播")
    try:
        for device in devices:
            mobile_push.send(device['token'], '', 'test:' + secrets.token_hex(8), digest(device['session_hash'] + device['token']))
    except Exception:
        raise HTTPException(502, "推播提交失敗，請檢查伺服器設定")
    return {"state": "submitted"}


# Explicit parent lifespan runs the mounted MCP session manager.
app.mount("/ai", EventMcpTransport(mcp))
