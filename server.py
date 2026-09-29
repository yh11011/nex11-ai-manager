"""HTTP surface shared by browser, management CLI, and machine companions."""
from __future__ import annotations

import hashlib
import os
import secrets
import time
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from jose import JWTError, jwt
from pydantic import BaseModel, Field

import db
import quota

app = FastAPI(title="AI Task Manager", docs_url=None, redoc_url=None)
STATIC = Path(__file__).parent / "static"
OWNER_ID = int(os.environ.get("AI_MANAGER_OWNER_SUB", "1"))
AUTH_URL = os.environ.get("AI_MANAGER_AUTH_URL", "http://127.0.0.1:615")
JWT_SECRET = os.environ.get("JWT_SECRET_KEY", "")


@app.on_event("startup")
def startup():
    db.init()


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
        if origin and origin not in {f"https://{host}", f"http://{host}"}:
            return Response("Invalid origin", status_code=403)
    return await call_next(request)


class Login(BaseModel):
    username: str
    password: str


@app.post("/ai/api/login")
async def login(body: Login, response: Response):
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            result = await client.post(f"{AUTH_URL}/login", json={"username_or_email": body.username, "password": body.password})
        except httpx.HTTPError:
            raise HTTPException(503, "Auth service unavailable")
    if result.status_code != 200:
        raise HTTPException(401, "Invalid login")
    data = result.json()
    try:
        payload = jwt.decode(data["access_token"], JWT_SECRET, algorithms=["HS256"])
    except (JWTError, KeyError):
        raise HTTPException(502, "Auth response invalid")
    if int(payload["sub"]) != OWNER_ID or payload.get("username") != "yh":
        raise HTTPException(403, "This account cannot use AI Manager")
    response.set_cookie("ai_session", data["access_token"], httponly=True, secure=True,
                        samesite="strict", max_age=7 * 86400, path="/ai")
    return {"username": "yh"}


@app.post("/ai/api/logout")
def logout(response: Response):
    response.delete_cookie("ai_session", path="/ai")
    return {"ok": True}


@app.get("/ai/api/me")
def me(_=Depends(owner)):
    return {"username": "yh"}


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    prompt: str = Field(min_length=1, max_length=60000)
    machine: str = Field(min_length=1, max_length=80)
    provider: str = Field(pattern="^(codex|agy|both)$")
    cwd: str = Field(min_length=1, max_length=1000)
    discussion: bool = False
    review: bool = False
    backup: bool = True


@app.post("/ai/api/tasks")
def create_task(body: TaskIn, _=Depends(owner)):
    if body.provider != "both" and body.discussion:
        raise HTTPException(400, "Discussion requires both AIs")
    if body.provider == "both" and not body.discussion:
        raise HTTPException(400, "Both AIs require discussion mode")
    if body.machine != "vps" and not db.one("SELECT name FROM machines WHERE name=? AND disabled=0", (body.machine,)):
        raise HTTPException(400, "Unknown machine")
    if body.machine == "vps" and not Path(body.cwd).is_dir():
        raise HTTPException(400, "Directory does not exist on VPS")
    return db.create_task(body.title, body.prompt, body.machine, body.provider,
                          body.cwd, body.discussion, body.review, body.backup)


@app.get("/ai/api/tasks")
def tasks(_=Depends(owner)):
    return db.many("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 200")


@app.get("/ai/api/tasks/{task_id}")
def task(task_id: str, _=Depends(owner)):
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not row:
        raise HTTPException(404, "Task not found")
    return row


@app.get("/ai/api/tasks/{task_id}/events")
def events(task_id: str, after: int = 0, _=Depends(owner)):
    return db.many("SELECT * FROM events WHERE task_id=? AND id>? ORDER BY id LIMIT 500", (task_id, after))


class Comment(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@app.post("/ai/api/tasks/{task_id}/comments")
def comment(task_id: str, body: Comment, _=Depends(owner)):
    try:
        db.add_comment(task_id, body.text, "yh")
    except KeyError:
        raise HTTPException(404, "Task not found")
    return {"ok": True}


@app.post("/ai/api/tasks/{task_id}/cancel")
def cancel(task_id: str, _=Depends(owner)):
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not row:
        raise HTTPException(404, "Task not found")
    if row["status"] in {"delivered", "failed", "canceled"}:
        return row
    updated = db.update(task_id, row["version"], status="canceled")
    db.event(task_id, "canceled", "使用者取消任務")
    return updated


@app.post("/ai/api/tasks/{task_id}/resume")
def resume(task_id: str, _=Depends(owner)):
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not row or row["status"] not in {"paused", "failed"}:
        raise HTTPException(409, "Task cannot be resumed")
    updated = db.update(task_id, row["version"], status="queued", error=None)
    db.event(task_id, "resume", "使用者要求接續任務")
    return updated


@app.post("/ai/api/tasks/{task_id}/approve")
def approve(task_id: str, _=Depends(owner)):
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not row or row["status"] != "waiting_review":
        raise HTTPException(409, "Task is not waiting for approval")
    updated = db.update(task_id, row["version"], status="delivered")
    db.event(task_id, "approved", "使用者驗收完成")
    return updated


@app.get("/ai/api/machines")
def machines(_=Depends(owner)):
    return [{"name": "vps", "last_seen": db.now()}] + db.many(
        "SELECT name,last_seen,disabled FROM machines ORDER BY name")


@app.get("/ai/api/quota")
def codex_quota(_=Depends(owner)):
    try:
        report = quota.read()
        return {"available": True, "checked_at": db.now(), "limits": report.get("rateLimitsByLimitId") or
                report.get("rateLimits"), "reset_at": quota.next_reset(report)}
    except Exception as exc:
        return {"available": False, "checked_at": db.now(), "error": str(exc)}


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
    return db.claim(name, f"agent:{name}")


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
