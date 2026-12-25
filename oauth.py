"""Single-owner OAuth 2.1 for the ChatGPT MCP connection."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque
from html import escape
from threading import Lock
from urllib.parse import quote, unquote_plus, urlencode, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jose import jwt
from mcp.server.auth.provider import AccessToken, TokenVerifier

import db

ISSUER = "https://nex11.me"
AUTH_ISSUER = "https://login.nex11.me"
APP_BASE = "https://nex11.me/ai"
RESOURCE = APP_BASE + "/mcp"
SCOPES = "ai.read ai.write"
_rates = defaultdict(deque)
_rate_lock = Lock()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def challenge(value):
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).rstrip(b"=").decode()


def rate(bucket, limit):
    # Shared limits are deliberate: the existing proxy has one trusted local peer.
    with _rate_lock:
        now = time.time()
        entries = _rates[bucket]
        while entries and entries[0] <= now - 60:
            entries.popleft()
        if len(entries) >= limit:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": "60"})
        entries.append(now)


def valid_redirect(uri):
    if not isinstance(uri, str) or len(uri) > 2048:
        return False
    try:
        parsed = urlsplit(uri)
        port = parsed.port
    except ValueError:
        return False
    if parsed.username or parsed.password or parsed.fragment:
        return False
    return bool(parsed.hostname) and (parsed.scheme == "https" or (
        parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1", "localhost"}
        and port is not None))


def valid_scope(scope):
    scopes = set(scope.split())
    if not scopes or not scopes <= set(SCOPES.split()) or "ai.read" not in scopes:
        raise HTTPException(400, "invalid_scope")
    return " ".join(s for s in SCOPES.split() if s in scopes)


class VerifiedAccessToken(AccessToken):
    token_origin: str = "local"


async def _introspect_nex11_auth(token: str):
    if not token or len(token) > 4096:
        return None
    secret = os.environ.get("JWT_SECRET_KEY", "")
    auth_url = os.environ.get("AI_MANAGER_AUTH_URL", "http://127.0.0.1:615").rstrip("/")
    if not secret or not auth_url.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:")):
        return None
    owner_id = int(os.environ.get("AI_MANAGER_OWNER_SUB", "1"))
    now = int(time.time())
    proof = jwt.encode(
        {"aud": "ai-introspection", "iat": now, "exp": now + 30, "token_hash": digest(token)},
        secret,
        algorithm="HS256",
    )
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                auth_url + "/oauth/introspect-ai",
                json={"token": token},
                headers={"Authorization": "Bearer " + proof},
            )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not data.get("active") or data.get("resource") != RESOURCE:
            return None
        if int(data.get("sub", -1)) != owner_id:
            return None
        scopes = str(data.get("scope") or "").split()
        return VerifiedAccessToken(
            token=token,
            client_id=str(data.get("client_id") or "nex11-auth"),
            subject=str(data["sub"]),
            scopes=scopes,
            expires_at=int(data.get("exp") or (now + 300)),
            resource=RESOURCE,
            token_origin="external",
        )
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return None


class DatabaseTokenVerifier(TokenVerifier):
    async def verify_token(self, token):
        row = await run_in_threadpool(db.one,
            "SELECT * FROM oauth_tokens WHERE hash=? AND kind='access' AND expires>?",
            (digest(token), time.time()))
        if row and row["resource"] == RESOURCE:
            return VerifiedAccessToken(token=token, client_id=row["client_id"], subject=row["user_id"],
                                       scopes=row["scope"].split(), expires_at=int(row["expires"]),
                                       resource=row["resource"], token_origin="local")
        return await _introspect_nex11_auth(token)


def register_oauth_routes(app, authenticate):
    from fastapi.exception_handlers import http_exception_handler

    @app.exception_handler(HTTPException)
    async def oauth_error(request, exc):
        if request.url.path.startswith("/ai/oauth/") and isinstance(exc.detail, str) and (
                exc.detail.startswith("invalid_") or exc.detail == "unsupported_grant_type"):
            headers = dict(exc.headers or {})
            headers["Cache-Control"] = "no-store"
            return JSONResponse({"error": exc.detail}, status_code=exc.status_code, headers=headers)
        return await http_exception_handler(request, exc)

    @app.get("/.well-known/oauth-authorization-server")
    @app.get("/.well-known/oauth-authorization-server/ai")
    @app.get("/ai/.well-known/oauth-authorization-server")
    def metadata():
        return JSONResponse(
            {"issuer": ISSUER, "authorization_endpoint": APP_BASE + "/oauth/authorize",
             "token_endpoint": APP_BASE + "/oauth/token",
             "registration_endpoint": APP_BASE + "/oauth/register",
             "revocation_endpoint": APP_BASE + "/oauth/revoke",
             "response_types_supported": ["code"],
             "grant_types_supported": ["authorization_code", "refresh_token"],
             "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
             "code_challenge_methods_supported": ["S256"],
             "scopes_supported": SCOPES.split(),
             "authorization_response_iss_parameter_supported": True},
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/.well-known/oauth-protected-resource/ai/mcp")
    @app.get("/ai/.well-known/oauth-protected-resource")
    def protected_metadata():
        return JSONResponse(
            {"resource": RESOURCE, "authorization_servers": [AUTH_ISSUER],
             "scopes_supported": SCOPES.split()},
            headers={"Cache-Control": "no-store"},
        )

    def client(client_id):
        row = db.one("SELECT payload FROM oauth_clients WHERE client_id=?", (client_id,))
        if not row:
            raise HTTPException(400, "invalid_client")
        return json.loads(row["payload"])

    @app.post("/ai/oauth/register", status_code=201)
    async def register(request: Request):
        rate("register", 20)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Invalid JSON")
        return await run_in_threadpool(register_client, body)

    def register_client(body):
        redirects = body.get("redirect_uris") if isinstance(body, dict) else None
        if (not isinstance(redirects, list) or not 1 <= len(redirects) <= 10
                or any(not valid_redirect(uri) for uri in redirects)):
            raise HTTPException(400, "Use HTTPS or loopback redirect_uris")
        auth_method = body.get("token_endpoint_auth_method", "none")
        if auth_method not in {"none", "client_secret_post", "client_secret_basic"}:
            raise HTTPException(400, "Unsupported token_endpoint_auth_method")
        now = time.time()
        stored = {"client_id": "ai_" + secrets.token_urlsafe(24),
                  "client_id_issued_at": int(now),
                  "client_name": str(body.get("client_name") or "ChatGPT")[:100],
                  "redirect_uris": redirects, "grant_types": ["authorization_code", "refresh_token"],
                  "response_types": ["code"], "token_endpoint_auth_method": auth_method}
        result = dict(stored)
        if auth_method != "none":
            raw_secret = "aisec_" + secrets.token_urlsafe(32)
            stored["client_secret_hash"] = digest(raw_secret)
            result["client_secret"] = raw_secret
            result["client_secret_expires_at"] = 0
        with db.connect() as conn:
            conn.execute("INSERT INTO oauth_clients VALUES (?,?,?)",
                         (stored["client_id"], json.dumps(stored), now))
        return result

    @app.get("/ai/oauth/authorize", response_class=HTMLResponse)
    def authorize(client_id: str, redirect_uri: str, code_challenge: str,
                  code_challenge_method: str, state: str = "", scope: str = SCOPES,
                  response_type: str = "code", resource: str = RESOURCE):
        rate("authorize", 60)
        info = client(client_id)
        if (redirect_uri not in info["redirect_uris"] or response_type != "code"
                or code_challenge_method != "S256"
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code_challenge)):
            raise HTTPException(400, "Invalid authorization request")
        target_resource = resource or RESOURCE
        if target_resource != RESOURCE:
            raise HTTPException(400, "invalid_target")
        effective_scope = valid_scope(scope or SCOPES)
        # Some browsers apply form-action to the POST's redirect destination.
        # Permit only this request's registered callback origin, not all HTTPS.
        callback = urlsplit(redirect_uri)
        callback_origin = callback.scheme + "://" + quote(callback.netloc, safe="[]:.-")
        pending = secrets.token_urlsafe(32)
        payload = dict(client_id=client_id, redirect_uri=redirect_uri, challenge=code_challenge,
                       scope=effective_scope, resource=target_resource, state=state)
        with db.connect() as conn:
            conn.execute("DELETE FROM oauth_requests WHERE expires<?", (time.time(),))
            conn.execute("INSERT INTO oauth_requests VALUES (?,?,?)",
                         (digest(pending), json.dumps(payload), time.time() + 600))
        permissions = "查詢任務、紀錄、專案、排程與設定"
        if "ai.write" in effective_scope.split():
            permissions += "；建立及操作任務、專案、排程與 AI 預設（可能啟動 AI 執行工作）"
        response = HTMLResponse(f'''<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>授權 AI Manager</title>
<style>body{{font:16px system-ui;max-width:36rem;margin:8vh auto;padding:1.5rem;color:#172a3a}}label{{display:block;margin:1rem 0}}input{{box-sizing:border-box;width:100%;padding:.75rem}}button{{padding:.75rem 1.2rem;background:#226954;color:white;border:0;border-radius:.4rem}}</style>
<h1>授權 {escape(info['client_name'])} 存取 AI Manager</h1><p>{permissions}。</p>
<form method="post" action="/ai/oauth/authorize">
<input type="hidden" name="request_id" value="{escape(pending)}">
<label>帳號<input name="username" autocomplete="username" required></label>
<label>密碼<input name="password" type="password" autocomplete="current-password" required></label>
<button name="decision" value="allow">登入並授權</button>
<button name="decision" value="deny" formnovalidate>拒絕</button></form></html>''')
        response.set_cookie("ai_oauth_request", pending, httponly=True, secure=True,
                            samesite="lax", max_age=600, path="/ai/oauth/authorize")
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
                                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                 f"form-action 'self' {callback_origin}; frame-ancestors 'none'"})
        return response

    @app.post("/ai/oauth/authorize")
    async def authorize_submit(request: Request):
        rate("login", 10)
        form = await request.form()
        pending = str(form.get("request_id", ""))
        cookie = request.cookies.get("ai_oauth_request", "")
        if not pending or not cookie or not secrets.compare_digest(pending, cookie):
            raise HTTPException(400, "Invalid authorization session")
        row = await run_in_threadpool(db.one,
            "SELECT payload FROM oauth_requests WHERE hash=? AND expires>?",
            (digest(pending), time.time()))
        if not row:
            raise HTTPException(400, "Expired authorization request")
        saved = json.loads(row["payload"])
        decision = form.get("decision")
        if decision not in {"allow", "deny"}:
            raise HTTPException(400, "Invalid decision")
        user_id = None
        if decision == "allow":
            user_id = await authenticate(str(form.get("username", "")), str(form.get("password", "")))
        query = await run_in_threadpool(complete_authorization, pending, saved, decision, user_id)
        response = RedirectResponse(saved["redirect_uri"] + ("&" if "?" in saved["redirect_uri"] else "?") + urlencode(query), 303)
        response.delete_cookie("ai_oauth_request", path="/ai/oauth/authorize")
        response.headers["Cache-Control"] = "no-store"
        return response

    def complete_authorization(pending, saved, decision, user_id):
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("DELETE FROM oauth_requests WHERE hash=? AND expires>?",
                                (digest(pending), time.time())).rowcount:
                raise HTTPException(400, "Expired authorization request")
            query = {"state": saved["state"], "iss": ISSUER}
            if decision == "deny":
                query["error"] = "access_denied"
            else:
                code = secrets.token_urlsafe(32)
                conn.execute("INSERT INTO oauth_codes VALUES (?,?,?,?,?,?,?,?)",
                             (digest(code), saved["client_id"], str(user_id), saved["redirect_uri"],
                              saved["challenge"], saved["scope"], saved["resource"], time.time() + 300))
                query["code"] = code
        return query

    def issue(conn, row, scope, reauthorize=False):
        now = time.time()
        access, refresh = secrets.token_urlsafe(36), secrets.token_urlsafe(40)
        for raw, kind, expiry in ((access, "access", now + 3600), (refresh, "refresh", now + 2592000)):
            conn.execute("INSERT INTO oauth_tokens VALUES (?,?,?,?,?,?,?,?)",
                         (digest(raw), kind, row["client_id"], row["user_id"], scope, RESOURCE, expiry, now))
        db.refresh_event_grant(conn, row, scope, now + 2592000, reauthorize)
        return JSONResponse({"access_token": access, "refresh_token": refresh, "token_type": "Bearer",
                             "expires_in": 3600, "scope": scope},
                            headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    def parse_basic_auth(auth_header):
        if not auth_header:
            return None, None
        scheme, _, encoded = auth_header.partition(" ")
        if scheme.lower() != "basic" or not encoded.strip():
            raise HTTPException(401, "invalid_client", headers={"WWW-Authenticate": 'Basic realm="ai-manager"'})
        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
        except Exception:
            raise HTTPException(401, "invalid_client", headers={"WWW-Authenticate": 'Basic realm="ai-manager"'})
        if ":" not in decoded:
            raise HTTPException(401, "invalid_client", headers={"WWW-Authenticate": 'Basic realm="ai-manager"'})
        raw_id, raw_secret = decoded.split(":", 1)
        return unquote_plus(raw_id), unquote_plus(raw_secret)

    @app.post("/ai/oauth/token")
    async def token(request: Request):
        rate("token", 120)
        form = await request.form()
        return await run_in_threadpool(exchange_token, form, request.headers.get("authorization", ""))

    def exchange_token(form, auth_header=""):
        basic_id, basic_secret = parse_basic_auth(auth_header)
        form_id = str(form.get("client_id", ""))
        form_secret = str(form.get("client_secret", ""))
        if basic_id is not None and form_id and form_id != basic_id:
            raise HTTPException(400, "invalid_client")
        if basic_id is not None and form_secret:
            raise HTTPException(400, "invalid_client")
        client_id = basic_id if basic_id is not None else form_id
        try:
            info = client(client_id)
        except HTTPException:
            if basic_id is not None:
                raise HTTPException(401, "invalid_client", headers={"WWW-Authenticate": 'Basic realm="ai-manager"'})
            raise
        auth_method = info.get("token_endpoint_auth_method", "none")
        expected_hash = info.get("client_secret_hash") or ""
        if auth_method == "client_secret_basic":
            if basic_secret is None or not expected_hash or not secrets.compare_digest(expected_hash, digest(basic_secret)):
                raise HTTPException(401, "invalid_client", headers={"WWW-Authenticate": 'Basic realm="ai-manager"'})
        elif auth_method == "client_secret_post":
            if not form_secret or not expected_hash or not secrets.compare_digest(expected_hash, digest(form_secret)):
                raise HTTPException(400, "invalid_client")
        elif basic_id is not None:
            raise HTTPException(401, "invalid_client", headers={"WWW-Authenticate": 'Basic realm="ai-manager"'})
        if (form.get("resource") or RESOURCE) != RESOURCE:
            raise HTTPException(400, "invalid_target")
        grant = form.get("grant_type")
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if grant == "authorization_code":
                raw = str(form.get("code", ""))
                row = conn.execute("SELECT * FROM oauth_codes WHERE hash=? AND client_id=? AND expires>?",
                                   (digest(raw), client_id, time.time())).fetchone()
                verifier = str(form.get("code_verifier", ""))
                if (not row or form.get("redirect_uri") != row["redirect_uri"]
                        or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier)
                        or not secrets.compare_digest(challenge(verifier), row["challenge"])):
                    raise HTTPException(400, "invalid_grant")
                scope = row["scope"]
                conn.execute("DELETE FROM oauth_codes WHERE hash=?", (digest(raw),))
            elif grant == "refresh_token":
                raw = str(form.get("refresh_token", ""))
                row = conn.execute("SELECT * FROM oauth_tokens WHERE hash=? AND kind='refresh' AND client_id=? AND expires>?",
                                   (digest(raw), client_id, time.time())).fetchone()
                if not row:
                    raise HTTPException(400, "invalid_grant")
                scope = valid_scope(str(form.get("scope") or row["scope"]))
                if not set(scope.split()) <= set(row["scope"].split()):
                    raise HTTPException(400, "invalid_scope")
                conn.execute("DELETE FROM oauth_tokens WHERE hash=?", (digest(raw),))
            else:
                raise HTTPException(400, "unsupported_grant_type")
            return issue(conn, row, scope, reauthorize=grant == "authorization_code")

    @app.post("/ai/oauth/revoke")
    async def revoke(request: Request):
        rate("revoke", 120)
        form = await request.form()
        await run_in_threadpool(revoke_token, str(form.get("token", "")))
        return JSONResponse({}, headers={"Cache-Control": "no-store"})

    def revoke_token(raw):
        with db.connect() as conn:
            token_hash = digest(raw)
            db.revoke_event_grant(conn, token_hash)
            conn.execute("DELETE FROM oauth_tokens WHERE hash=?", (token_hash,))
