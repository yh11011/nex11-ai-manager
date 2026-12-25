"""OAuth and MCP integration tests; no scheduler, real credentials or live AI."""
import asyncio
import base64
import json
import os
import re
import tempfile
import time
import threading
import unittest
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
import httpx
from fastapi.testclient import TestClient
from jose import jwt

os.environ["AI_MANAGER_DATA"] = tempfile.mkdtemp(prefix="ai-manager-mcp-test-")
os.environ["JWT_SECRET_KEY"] = "test-only-secret"

import db
import mcp_app
from mcp_transport import EventMcpTransport
import oauth
import server


class McpTests(unittest.TestCase):
    def test_canceled_mcp_call_still_records_its_outcome(self):
        issued, _ = self.tokens()
        verified = asyncio.run(oauth.DatabaseTokenVerifier().verify_token(issued['access_token']))
        manager = mcp_app.create_mcp(server)
        original = mcp_app.run_in_threadpool

        async def run():
            started = asyncio.Event()

            async def blocked_endpoint(function, *args, **kwargs):
                if function is server.list_plans:
                    started.set()
                    await asyncio.Event().wait()
                return await original(function, *args, **kwargs)

            with mock.patch.object(mcp_app, 'get_access_token', return_value=verified), mock.patch.object(
                    mcp_app, 'run_in_threadpool', side_effect=blocked_endpoint):
                pending = asyncio.create_task(manager.call_tool('list_plans', {}))
                try:
                    await asyncio.wait_for(started.wait(), 3)
                finally:
                    pending.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await pending
        asyncio.run(run())
        self.assertEqual(db.one("SELECT outcome FROM mcp_audit WHERE tool='list_plans'")['outcome'], 'canceled')

    def test_slow_mcp_audit_does_not_block_other_requests(self):
        issued, _ = self.tokens()
        verified = asyncio.run(oauth.DatabaseTokenVerifier().verify_token(issued['access_token']))
        manager = mcp_app.create_mcp(server)
        app = self.client.app
        app.add_api_route('/test-health', server.health)
        started, release = threading.Event(), threading.Event()
        health_during_wait = []
        original = db.record_mcp_audit

        async def run():
            loop_thread = threading.get_ident()

            def waiting_audit(*args, **kwargs):
                self.assertNotEqual(threading.get_ident(), loop_thread)
                started.set()
                health_during_wait.append(release.wait(2))
                return original(*args, **kwargs)

            with mock.patch.object(mcp_app, 'get_access_token', return_value=verified), mock.patch.object(
                    db, 'record_mcp_audit', side_effect=waiting_audit):
                pending = asyncio.create_task(manager.call_tool('list_plans', {}))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 3))
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                            base_url='https://nex11.me') as client:
                        self.assertEqual((await client.get('/test-health')).json(), {'status': 'ok'})
                    release.set()
                    await asyncio.wait_for(pending, 3)
                    self.assertEqual(health_during_wait, [True])
                finally:
                    release.set()
                    await pending
        asyncio.run(run())
        self.assertEqual(db.one("SELECT outcome FROM mcp_audit WHERE tool='list_plans'")['outcome'], 'ok')

    def test_concurrent_token_redemption_is_single_use(self):
        form = self.authorize()

        def redeem(body):
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(lambda _: self.client.post('/ai/oauth/token', data=body), range(2)))
            self.assertEqual(sorted(response.status_code for response in responses), [200, 400])
            self.assertEqual(next(response.json()['error'] for response in responses
                                  if response.status_code == 400), 'invalid_grant')
            return next(response.json() for response in responses if response.status_code == 200)

        issued = redeem(form)
        rotated = redeem({'grant_type': 'refresh_token', 'client_id': form['client_id'],
                          'refresh_token': issued['refresh_token']})
        self.assertNotEqual(issued['refresh_token'], rotated['refresh_token'])
        self.assertEqual(db.one("SELECT COUNT(*) AS n FROM oauth_tokens WHERE kind='refresh'")['n'], 1)

    def test_oauth_database_waits_do_not_block_other_requests(self):
        issued, refresh_form = self.tokens()
        code_form = self.authorize()
        client_id = self.register()
        consent = self.client.get('/ai/oauth/authorize', params={
            'client_id': client_id, 'redirect_uri': 'https://chatgpt.com/connector_platform/oauth/callback',
            'code_challenge': oauth.challenge('v' * 64), 'code_challenge_method': 'S256'})
        pending_id = re.search(r'name="request_id" value="([^"]+)"', consent.text)[1]
        app = self.client.app
        app.add_api_route('/test-health', server.health)
        cases = [
            ('/ai/oauth/register', {'json': {'redirect_uris': ['https://example.test/callback']}}, 201),
            ('/ai/oauth/authorize', {'data': {'request_id': pending_id, 'decision': 'allow',
                                             'username': 'yh', 'password': 'fake'}}, 303),
            ('/ai/oauth/token', {'data': code_form}, 200),
            ('/ai/oauth/token', {'data': {'grant_type': 'refresh_token',
                'client_id': refresh_form['client_id'], 'refresh_token': issued['refresh_token']}}, 200),
            ('verify', {}, None),
            ('/ai/oauth/revoke', {'data': {'token': issued['access_token']}}, 200),
        ]
        original = db.connect
        for path, kwargs, status in cases:
            with self.subTest(path=path, status=status):
                started, release = threading.Event(), threading.Event()
                health_during_wait = []

                async def run():
                    loop_thread = threading.get_ident()

                    def waiting_connect():
                        self.assertNotEqual(threading.get_ident(), loop_thread)
                        if not started.is_set():
                            started.set()
                            health_during_wait.append(release.wait(2))
                        return original()

                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                            base_url='https://nex11.me', cookies=self.client.cookies) as client:
                        with mock.patch.object(db, 'connect', side_effect=waiting_connect), mock.patch.object(
                                server, 'authenticate_owner', new=mock.AsyncMock(return_value='not-stored')):
                            operation = oauth.DatabaseTokenVerifier().verify_token(issued['access_token']) if path == 'verify' else client.post(path, **kwargs)
                            work = asyncio.create_task(operation)
                            try:
                                self.assertTrue(await asyncio.to_thread(started.wait, 3))
                                self.assertEqual((await client.get('/test-health')).json(), {'status': 'ok'})
                                release.set()
                                result = await asyncio.wait_for(work, 3)
                                if status is None:
                                    self.assertEqual(result.subject, '1')
                                else:
                                    self.assertEqual(result.status_code, status, result.text)
                                self.assertEqual(health_during_wait, [True])
                            finally:
                                release.set()
                                await work
                asyncio.run(run())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data, self.old_path = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / "tasks.sqlite3"
        db.init()
        title_mock = mock.patch('task_titles.generate_title', return_value='測試持續對話')
        title_mock.start()
        self.addCleanup(title_mock.stop)
        oauth._rates.clear()
        manager = mcp_app.create_mcp(server)

        @asynccontextmanager
        async def lifespan(app):
            async with manager.session_manager.run():
                yield

        app = FastAPI(lifespan=lifespan)
        app.middleware("http")(server.browser_origin)
        oauth.register_oauth_routes(app, server.oauth_authenticate)
        app.mount("/ai", EventMcpTransport(manager))
        self.client = TestClient(app, base_url="https://nex11.me").__enter__()
        self.body = {"title": "隔離測試", "prompt": "Do not execute", "machine": "vps",
                     "provider": "codex", "cwd": self.temp.name, "interactive": False, "backup": False}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        db.DATA_DIR, db.DB_PATH = self.old_data, self.old_path
        self.temp.cleanup()

    def register(self):
        result = self.client.post("/ai/oauth/register", json={"client_name": "ChatGPT",
            "redirect_uris": ["https://chatgpt.com/connector_platform/oauth/callback"]})
        self.assertEqual(result.status_code, 201)
        return result.json()["client_id"]

    def authorize(self, scope="ai.read ai.write"):
        client_id = self.register()
        verifier = "v" * 64
        callback = "https://chatgpt.com/connector_platform/oauth/callback"
        result = self.client.get("/ai/oauth/authorize", params={"client_id": client_id,
            "redirect_uri": callback, "code_challenge": oauth.challenge(verifier),
            "code_challenge_method": "S256", "state": "exact-state", "scope": scope})
        self.assertEqual(result.status_code, 200)
        pending = re.search(r'name="request_id" value="([^"]+)"', result.text)[1]
        with mock.patch.object(server, "authenticate_owner", new=mock.AsyncMock(return_value="not-stored")):
            result = self.client.post("/ai/oauth/authorize", data={"request_id": pending,
                "username": "yh", "password": "fake", "decision": "allow"}, follow_redirects=False)
        self.assertEqual(result.status_code, 303)
        query = parse_qs(urlsplit(result.headers["location"]).query)
        self.assertEqual(query["state"], ["exact-state"])
        form = {"grant_type": "authorization_code", "client_id": client_id,
                "code": query["code"][0], "redirect_uri": callback, "code_verifier": verifier,
                "resource": oauth.RESOURCE}
        return form

    def tokens(self, scope="ai.read ai.write"):
        form = self.authorize(scope)
        result = self.client.post("/ai/oauth/token", data=form)
        self.assertEqual(result.status_code, 200)
        return result.json(), form

    def rpc(self, token, method, params=None):
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
        if token:
            headers["Authorization"] = "Bearer " + token
        body = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            body["params"] = params
        return self.client.post("/ai/mcp", json=body, headers=headers)

    def call(self, token, name, arguments=None):
        result = self.rpc(token, "tools/call", {"name": name, "arguments": arguments or {}})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()["result"]

    def value(self, result):
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def test_discovery_authentication_and_tool_schemas(self):
        root_disc_res = self.client.get("/.well-known/oauth-authorization-server")
        self.assertEqual(root_disc_res.status_code, 200)
        self.assertEqual(root_disc_res.headers.get("cache-control"), "no-store")
        discovery = root_disc_res.json()
        self.assertEqual(discovery["issuer"], "https://nex11.me")
        self.assertEqual(discovery["issuer"], oauth.ISSUER)
        self.assertEqual(discovery["registration_endpoint"], "https://nex11.me/ai/oauth/register")
        self.assertEqual(self.client.get("/.well-known/oauth-authorization-server/ai").json(), discovery)
        res_meta = self.client.get("/.well-known/oauth-protected-resource/ai/mcp")
        self.assertEqual(res_meta.headers.get("cache-control"), "no-store")
        resource = res_meta.json()
        self.assertEqual(resource["resource"], oauth.RESOURCE)
        self.assertEqual(resource["authorization_servers"], ["https://login.nex11.me"])
        self.assertEqual(resource["scopes_supported"], ["ai.read", "ai.write"])
        result = self.rpc(None, "tools/list")
        self.assertEqual(result.status_code, 401)
        self.assertEqual(
            result.headers["www-authenticate"],
            'Bearer resource_metadata="https://nex11.me/.well-known/oauth-protected-resource/ai/mcp"',
        )
        self.assertEqual(result.headers.get("cache-control"), "no-store")
        head_res = self.client.head("/ai/mcp")
        self.assertEqual(head_res.status_code, 401)
        self.assertEqual(
            head_res.headers["www-authenticate"],
            'Bearer resource_metadata="https://nex11.me/.well-known/oauth-protected-resource/ai/mcp"',
        )
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        initialized = self.rpc(token, "initialize", {"protocolVersion": "2025-06-18",
            "capabilities": {}, "clientInfo": {"name": "integration-test", "version": "1"}})
        self.assertEqual(initialized.status_code, 200)
        tools = self.rpc(token, "tools/list").json()["result"]["tools"]
        by_name = {tool["name"]: tool for tool in tools}
        self.assertEqual(len(tools), 17)
        self.assertTrue(by_name["list_plans"]["annotations"]["readOnlyHint"])
        self.assertTrue(by_name["create_plan"]["annotations"]["destructiveHint"])
        self.assertEqual(by_name["create_plan"]["_meta"]["securitySchemes"][0]["scopes"], ["ai.read", "ai.write"])
        self.assertIn("steps", json.dumps(by_name["create_plan"]["inputSchema"]))
        self.assertNotIn("add_machine", by_name)
        # OAuth credentials cannot be used as website/agent bearer credentials.
        website = TestClient(server.app)
        self.assertEqual(website.get("/ai/api/plans", headers={"Authorization": "Bearer " + token}).status_code, 401)

    def test_mcp_creates_multi_step_plan_and_allocates_models(self):
        db.save_model_capabilities("vps", "agy", [
            {"id": "gemini-4-carbon-low", "name": "Carbon Low", "efforts": ["low"], "default_effort": "low"},
            {"id": "gemini-4-neon-xhigh", "name": "Neon XHigh", "efforts": ["xhigh"], "default_effort": "xhigh"},
        ])
        issued, _ = self.tokens()
        token = issued["access_token"]
        catalog = self.value(self.call(token, "list_models"))
        self.assertTrue(catalog["available"])
        plan = self.value(self.call(token, "create_plan", {"body": {
            "title": "多步驟測試", "goal": "依難度分配模型", "cwd": self.temp.name,
            "steps": [
                {"title": "分析", "instruction": "檢查專案", "model": "gemini-4-carbon-low", "mode": "plan", "difficulty": "simple"},
                {"title": "實作", "instruction": "完成改動", "model": "gemini-4-neon-xhigh", "mode": "execute", "difficulty": "complex"},
            ],
        }}))
        self.assertEqual(plan["status"], "running")
        self.assertEqual(len(plan["steps"]), 2)
        self.assertEqual(plan["steps"][0]["model"], "gemini-4-carbon-low")
        self.assertEqual(plan["steps"][1]["model"], "gemini-4-neon-xhigh")

    def test_pkce_resource_code_replay_refresh_and_revocation(self):
        form = self.authorize()
        self.assertEqual(self.client.post("/ai/oauth/token", data={**form, "code_verifier": "x" * 64}).status_code, 400)
        self.assertEqual(self.client.post("/ai/oauth/token", data={**form, "resource": "https://stock.nex11.me/mcp"}).json()["error"], "invalid_target")
        issued = self.client.post("/ai/oauth/token", data=form).json()
        self.assertEqual(self.client.post("/ai/oauth/token", data=form).json()["error"], "invalid_grant")
        refresh = {"grant_type": "refresh_token", "client_id": form["client_id"],
                   "refresh_token": issued["refresh_token"], "scope": "ai.read"}
        rotated = self.client.post("/ai/oauth/token", data=refresh).json()
        self.assertEqual(rotated["scope"], "ai.read")
        self.assertEqual(self.client.post("/ai/oauth/token", data=refresh).status_code, 400)
        escalation = {**refresh, "refresh_token": rotated["refresh_token"], "scope": "ai.read ai.write"}
        self.assertEqual(self.client.post("/ai/oauth/token", data=escalation).json()["error"], "invalid_scope")
        self.client.post("/ai/oauth/revoke", data={"token": issued["access_token"]})
        self.assertEqual(self.rpc(issued["access_token"], "tools/list").status_code, 401)
        self.assertEqual(db.one("SELECT user_id FROM oauth_tokens")["user_id"], str(server.OWNER_ID))
        with db.connect() as conn:
            conn.execute("UPDATE oauth_tokens SET expires=? WHERE hash=?", (time.time() - 1, oauth.digest(rotated["access_token"])))
        self.assertEqual(self.rpc(rotated["access_token"], "tools/list").status_code, 401)

    def test_readonly_token_cannot_mutate_or_escalate(self):
        db.save_model_capabilities("vps", "agy", [{"id": "gemini-4-neon-medium", "name": "Neon", "efforts": ["medium"], "default_effort": "medium"}])
        tokens, form = self.tokens("ai.read")
        token = tokens["access_token"]
        self.value(self.call(token, "list_plans"))
        denied = self.call(token, "create_plan", {"body": {
            "title": "Readonly", "goal": "Denied", "cwd": self.temp.name,
            "steps": [{"title": "S1", "instruction": "Do", "model": "gemini-4-neon-medium"}],
        }})
        self.assertTrue(denied["isError"])
        self.assertIn("ai.write", denied["content"][0]["text"])
        self.assertEqual(db.many("SELECT * FROM plans"), [])
        refresh = {"grant_type": "refresh_token", "client_id": form["client_id"],
                   "refresh_token": tokens["refresh_token"], "scope": "ai.read ai.write"}
        self.assertEqual(self.client.post("/ai/oauth/token", data=refresh).status_code, 400)

    def test_main_web_app_lifespan_and_universal_origins(self):
        db.save_model_capabilities("vps", "agy", [{"id": "gemini-4-neon-medium", "name": "Neon", "efforts": ["medium"], "default_effort": "medium"}])
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        with TestClient(server.app, base_url="https://nex11.me") as website:
            self.assertEqual(website.get("/ai/api/health").json(), {"status": "ok"})
            self.assertEqual(website.get("/ai/").status_code, 200)
            for origin in ("https://claude.ai", "https://gemini.google.com", "https://chatgpt.com", None):
                hdrs = {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"}
                if origin:
                    hdrs["Origin"] = origin
                result = website.post("/ai/mcp", headers=hdrs,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                self.assertEqual(result.status_code, 200, origin)
                self.assertEqual(len(result.json()["result"]["tools"]), 17)

    def test_plan_queries_validation_and_lifecycle(self):
        db.save_model_capabilities("vps", "agy", [
            {"id": "gemini-4-carbon-low", "name": "Carbon Low", "efforts": ["low"], "default_effort": "low"},
            {"id": "gemini-4-neon-medium", "name": "Neon Medium", "efforts": ["medium"], "default_effort": "medium"},
        ])
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        invalid = self.call(token, "create_plan", {"body": {
            "title": "Bad", "goal": "Bad", "cwd": self.temp.name,
            "steps": [{"title": "S1", "instruction": "Do", "model": "nonexistent-model"}],
        }})
        self.assertTrue(invalid["isError"])
        plan = self.value(self.call(token, "create_plan", {"body": {
            "title": "隔離計畫測試", "goal": "驗證計畫查詢與生命週期", "cwd": self.temp.name,
            "steps": [{"title": "步驟一", "instruction": "檢查", "model": "gemini-4-carbon-low", "mode": "plan"}],
        }}))
        plan_id = plan["id"]
        step_id = plan["steps"][0]["id"]
        summaries = self.value(self.call(token, "list_plans"))["items"]
        self.assertEqual(summaries[0]["id"], plan_id)
        detail = self.value(self.call(token, "get_plan", {"plan_id": plan_id}))
        self.assertEqual(detail["goal"], "驗證計畫查詢與生命週期")
        step_out = self.value(self.call(token, "get_step_output", {"plan_id": plan_id, "step_id": step_id}))
        self.assertEqual(step_out["step_id"], step_id)
        found = self.value(self.call(token, "search", {"query": "隔離"}))["results"]
        self.assertEqual(found[0]["id"], "plan:" + plan_id)
        fetched = self.value(self.call(token, "fetch", {"id": found[0]["id"]}))
        self.assertEqual(json.loads(fetched["text"])["id"], plan_id)
        self.assertEqual(self.value(self.call(token, "search", {"query": "%"}))["results"], [])
        self.assertTrue(self.call(token, "search", {"query": ""})["isError"])
        appended = self.value(self.call(token, "append_steps", {"plan_id": plan_id, "body": {
            "steps": [{"title": "步驟二", "instruction": "追加", "model": "gemini-4-neon-medium"}]
        }}))
        self.assertEqual(len(appended["steps"]), 2)
        self.value(self.call(token, "cancel_plan", {"plan_id": plan_id}))
        self.assertEqual(db.one("SELECT status FROM plans WHERE id=?", (plan_id,))["status"], "canceled")
        self.assertTrue(db.one("SELECT * FROM mcp_audit WHERE tool='cancel_plan'"))

    def test_redirect_scope_form_tampering_and_owner_validation(self):
        for uri in ("http://evil.example/callback", "https://user:pass@evil.example", "https://chatgpt.com/callback#fragment"):
            self.assertEqual(self.client.post("/ai/oauth/register", json={"redirect_uris": [uri]}).status_code, 400)
        client_id = self.register()
        params = {"client_id": client_id, "redirect_uri": "https://chatgpt.com/connector_platform/oauth/callback",
                  "code_challenge": oauth.challenge("v" * 64), "code_challenge_method": "S256"}
        self.assertEqual(self.client.get("/ai/oauth/authorize", params={**params, "scope": "stock.write"}).status_code, 400)
        page = self.client.get("/ai/oauth/authorize", params=params)
        pending = re.search(r'name="request_id" value="([^"]+)"', page.text)[1]
        other = TestClient(self.client.app, base_url="https://nex11.me")
        self.assertEqual(other.post("/ai/oauth/authorize", data={"request_id": pending, "decision": "allow"}).status_code, 400)
        # Hidden fields cannot alter server-stored scope, callback or resource.
        with mock.patch.object(server, "authenticate_owner", new=mock.AsyncMock(return_value="unused")):
            accepted = self.client.post("/ai/oauth/authorize", data={"request_id": pending,
                "decision": "allow", "scope": "stock.write", "redirect_uri": "https://evil.example", "resource": "evil"}, follow_redirects=False)
        self.assertTrue(accepted.headers["location"].startswith(params["redirect_uri"]))
        self.assertEqual(db.one("SELECT scope FROM oauth_codes")["scope"], "ai.read ai.write")
        outsider = jwt.encode({"sub": "999", "username": "other"}, server.JWT_SECRET or "test", algorithm="HS256")
        response = mock.Mock(status_code=200)
        response.json.return_value = {"access_token": outsider}
        fake = mock.AsyncMock()
        fake.__aenter__.return_value.post.return_value = response
        with mock.patch.object(server.httpx, "AsyncClient", return_value=fake), mock.patch.object(server, "JWT_SECRET", server.JWT_SECRET or "test"):
            with self.assertRaises(Exception) as rejected:
                asyncio.run(server.oauth_authenticate("other", "fake"))
        self.assertEqual(rejected.exception.status_code, 403)

    def test_oauth_form_opaque_origin_with_existing_website_session(self):
        self.client.cookies.set("ai_session", "existing-browser-session")
        client_id = self.register()
        page = self.client.get("/ai/oauth/authorize", params={"client_id": client_id,
            "redirect_uri": "https://chatgpt.com/connector_platform/oauth/callback",
            "code_challenge": oauth.challenge("v" * 64), "code_challenge_method": "S256"})
        self.assertEqual(page.headers["referrer-policy"], "same-origin")
        pending = re.search(r'name="request_id" value="([^"]+)"', page.text)[1]
        form = {"request_id": pending, "decision": "allow", "username": "yh", "password": "fake"}
        rejected = self.client.post("/ai/oauth/authorize", headers={"Origin": "null"},
                                    data={**form, "request_id": "wrong"})
        self.assertEqual(rejected.status_code, 400)
        foreign = self.client.post("/ai/oauth/authorize", headers={"Origin": "https://evil.example"}, data=form)
        self.assertEqual(foreign.status_code, 403)
        with mock.patch.object(server, "authenticate_owner", new=mock.AsyncMock(return_value="not-stored")):
            accepted = self.client.post("/ai/oauth/authorize", headers={"Origin": "null"},
                                         data=form, follow_redirects=False)
        self.assertEqual(accepted.status_code, 303)
        website = TestClient(server.app, base_url="https://nex11.me")
        website.cookies.set("ai_session", "existing-browser-session")
        for origin in ("null", "https://evil.example"):
            blocked = website.post("/ai/api/tasks", headers={"Origin": origin}, json=self.body)
            self.assertEqual(blocked.status_code, 403)

    def test_consent_policy_allows_registered_callback_and_form_is_single_use(self):
        client_id = self.register()
        callback = "https://chatgpt.com/connector_platform/oauth/callback"
        page = self.client.get("/ai/oauth/authorize", params={"client_id": client_id,
            "redirect_uri": callback, "code_challenge": oauth.challenge("v" * 64),
            "code_challenge_method": "S256"})
        policy = page.headers["content-security-policy"]
        directives = {part.strip().split()[0]: part.strip().split()[1:]
                      for part in policy.split(";") if part.strip()}
        self.assertEqual(directives["form-action"], ["'self'", "https://chatgpt.com"])
        self.assertEqual(directives["frame-ancestors"], ["'none'"])
        pending = re.search(r'name="request_id" value="([^"]+)"', page.text)[1]
        form = {"request_id": pending, "decision": "allow", "username": "yh", "password": "fake"}
        with mock.patch.object(server, "authenticate_owner", new=mock.AsyncMock(return_value="not-stored")) as login:
            accepted = self.client.post("/ai/oauth/authorize", data=form, follow_redirects=False)
            self.assertEqual(accepted.status_code, 303)
            self.assertTrue(accepted.headers["location"].startswith(callback + "?"))
            replay = self.client.post("/ai/oauth/authorize", data=form, follow_redirects=False)
            self.assertEqual(replay.status_code, 400)
            login.assert_awaited_once()

    def test_callback_origin_cannot_inject_consent_policy(self):
        # Registration does not turn callback text into unrestricted CSP syntax.
        callback = "https://example.com;form-action/callback"
        registered = self.client.post("/ai/oauth/register", json={"redirect_uris": [callback]})
        self.assertEqual(registered.status_code, 201)
        page = self.client.get("/ai/oauth/authorize", params={"client_id": registered.json()["client_id"],
            "redirect_uri": callback, "code_challenge": oauth.challenge("v" * 64),
            "code_challenge_method": "S256"})
        policy = page.headers["content-security-policy"]
        self.assertEqual(policy.count("form-action"), 2)  # second occurrence is encoded hostname text
        self.assertIn("https://example.com%3Bform-action; frame-ancestors 'none'", policy)

    def test_confidential_dcr_client_secret_post_and_basic_and_iss(self):
        discovery = self.client.get("/.well-known/oauth-authorization-server/ai").json()
        self.assertEqual(
            discovery["token_endpoint_auth_methods_supported"],
            ["none", "client_secret_post"],
        )
        self.assertTrue(discovery["authorization_response_iss_parameter_supported"])

        # Unsupported auth method is rejected.
        bad = self.client.post("/ai/oauth/register", json={
            "client_name": "Bad",
            "redirect_uris": ["https://oauth-redirect.googleusercontent.com/r/test"],
            "token_endpoint_auth_method": "private_key_jwt",
        })
        self.assertEqual(bad.status_code, 400)

        # 1. client_secret_post (Google / Gemini style)
        callback = "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-test"
        reg_post = self.client.post("/ai/oauth/register", json={
            "client_name": "Google",
            "redirect_uris": [callback],
            "token_endpoint_auth_method": "client_secret_post",
        })
        self.assertEqual(reg_post.status_code, 201, reg_post.text)
        post_client = reg_post.json()
        self.assertEqual(post_client["token_endpoint_auth_method"], "client_secret_post")
        self.assertTrue(post_client["client_secret"].startswith("aisec_"))
        self.assertEqual(post_client["client_secret_expires_at"], 0)
        stored_row = json.loads(db.one("SELECT payload FROM oauth_clients WHERE client_id=?",
                                       (post_client["client_id"],))["payload"])
        self.assertNotIn("client_secret", stored_row)
        self.assertEqual(stored_row["client_secret_hash"], oauth.digest(post_client["client_secret"]))

        verifier = "g" * 64
        page = self.client.get("/ai/oauth/authorize", params={
            "client_id": post_client["client_id"],
            "redirect_uri": callback,
            "code_challenge": oauth.challenge(verifier),
            "code_challenge_method": "S256",
            "state": "g-state",
            "scope": "",
            "resource": "",
        })
        self.assertEqual(page.status_code, 200, page.text)
        pending = re.search(r'name="request_id" value="([^"]+)"', page.text)[1]
        with mock.patch.object(server, "authenticate_owner", new=mock.AsyncMock(return_value="not-stored")):
            accepted = self.client.post("/ai/oauth/authorize", data={
                "request_id": pending, "username": "yh", "password": "fake", "decision": "allow",
            }, follow_redirects=False)
        self.assertEqual(accepted.status_code, 303)
        query = parse_qs(urlsplit(accepted.headers["location"]).query)
        self.assertEqual(query["iss"], [oauth.ISSUER])
        self.assertEqual(query["state"], ["g-state"])

        base_form = {
            "grant_type": "authorization_code",
            "client_id": post_client["client_id"],
            "code": query["code"][0],
            "redirect_uri": callback,
            "code_verifier": verifier,
        }
        # Missing or wrong client_secret rejected without consuming code.
        self.assertEqual(self.client.post("/ai/oauth/token", data=base_form).json()["error"], "invalid_client")
        self.assertEqual(
            self.client.post("/ai/oauth/token", data={**base_form, "client_secret": "wrong"}).json()["error"],
            "invalid_client",
        )
        issued = self.client.post("/ai/oauth/token", data={
            **base_form, "client_secret": post_client["client_secret"],
        })
        self.assertEqual(issued.status_code, 200, issued.text)
        token_data = issued.json()
        self.assertEqual(self.rpc(token_data["access_token"], "tools/list").status_code, 200)

        # Refresh requires matching secret.
        refresh_base = {
            "grant_type": "refresh_token",
            "client_id": post_client["client_id"],
            "refresh_token": token_data["refresh_token"],
        }
        self.assertEqual(self.client.post("/ai/oauth/token", data=refresh_base).status_code, 400)
        rotated = self.client.post("/ai/oauth/token", data={
            **refresh_base, "client_secret": post_client["client_secret"],
        })
        self.assertEqual(rotated.status_code, 200, rotated.text)

        # 2. client_secret_basic
        reg_basic = self.client.post("/ai/oauth/register", json={
            "client_name": "BasicClient",
            "redirect_uris": [callback],
            "token_endpoint_auth_method": "client_secret_basic",
        })
        self.assertEqual(reg_basic.status_code, 201, reg_basic.text)
        basic_client = reg_basic.json()
        page2 = self.client.get("/ai/oauth/authorize", params={
            "client_id": basic_client["client_id"],
            "redirect_uri": callback,
            "code_challenge": oauth.challenge(verifier),
            "code_challenge_method": "S256",
            "state": "b-state",
        })
        pending2 = re.search(r'name="request_id" value="([^"]+)"', page2.text)[1]
        with mock.patch.object(server, "authenticate_owner", new=mock.AsyncMock(return_value="not-stored")):
            accepted2 = self.client.post("/ai/oauth/authorize", data={
                "request_id": pending2, "username": "yh", "password": "fake", "decision": "allow",
            }, follow_redirects=False)
        code2 = parse_qs(urlsplit(accepted2.headers["location"]).query)["code"][0]
        basic_form = {
            "grant_type": "authorization_code",
            "code": code2,
            "redirect_uri": callback,
            "code_verifier": verifier,
        }
        no_hdr = self.client.post("/ai/oauth/token", data={**basic_form, "client_id": basic_client["client_id"]})
        self.assertEqual(no_hdr.status_code, 401)
        self.assertIn("Basic", no_hdr.headers.get("www-authenticate", ""))
        creds = base64.b64encode(f"{basic_client['client_id']}:{basic_client['client_secret']}".encode()).decode()
        ok_basic = self.client.post(
            "/ai/oauth/token",
            data=basic_form,
            headers={"Authorization": f"Basic {creds}"},
        )
        self.assertEqual(ok_basic.status_code, 200, ok_basic.text)
        self.assertEqual(self.rpc(ok_basic.json()["access_token"], "tools/list").status_code, 200)

    def test_delegated_login_nex11_me_introspection_and_owner_gate(self):
        class FakeResp:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self._payload = payload
            def json(self):
                return self._payload

        seen = {}
        class FakeClient:
            def __init__(self, payload):
                self.payload = payload
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
            async def post(self, url, json=None, headers=None):
                seen["url"] = url
                seen["json"] = json
                seen["headers"] = headers
                return FakeResp(200, self.payload)

        owner_payload = {
            "active": True,
            "sub": "1",
            "client_id": "nxai_client_google",
            "scope": "ai.read ai.write",
            "resource": oauth.RESOURCE,
            "exp": int(time.time()) + 300,
        }
        with mock.patch.dict(os.environ, {"JWT_SECRET_KEY": "test-jwt-secret", "AI_MANAGER_OWNER_SUB": "1", "AI_MANAGER_AUTH_URL": "http://127.0.0.1:615"}):
            with mock.patch.object(oauth.httpx, "AsyncClient", side_effect=lambda **kw: FakeClient(owner_payload)):
                res = self.rpc("nxai_delegated_token_ok", "tools/list")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(seen["url"], "http://127.0.0.1:615/oauth/introspect-ai")
            self.assertEqual(seen["json"], {"token": "nxai_delegated_token_ok"})

            # Non-owner sub is rejected even if auth server claims active.
            non_owner = {**owner_payload, "sub": "3"}
            with mock.patch.object(oauth.httpx, "AsyncClient", side_effect=lambda **kw: FakeClient(non_owner)):
                denied = self.rpc("nxai_non_owner_token", "tools/list")
            self.assertEqual(denied.status_code, 401)

            # Wrong resource is rejected.
            wrong_res = {**owner_payload, "resource": "https://nex11.me/study/mcp"}
            with mock.patch.object(oauth.httpx, "AsyncClient", side_effect=lambda **kw: FakeClient(wrong_res)):
                denied2 = self.rpc("nxai_wrong_resource_token", "tools/list")
            self.assertEqual(denied2.status_code, 401)

    def test_delegated_call_tool_introspects_only_once(self):
        class FakeResp:
            def __init__(self, payload):
                self._payload = payload
                self.status_code = 200
            def json(self):
                return self._payload

        calls = {"count": 0}
        owner_payload = {
            "active": True,
            "sub": "1",
            "client_id": "nxai_client_single_call",
            "scope": "ai.read ai.write",
            "resource": oauth.RESOURCE,
            "exp": int(time.time()) + 300,
        }

        class CountingClient:
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
            async def post(self, url, json=None, headers=None):
                calls["count"] += 1
                return FakeResp(owner_payload)

        with mock.patch.dict(os.environ, {"JWT_SECRET_KEY": "test-jwt-secret", "AI_MANAGER_OWNER_SUB": "1", "AI_MANAGER_AUTH_URL": "http://127.0.0.1:615"}):
            with mock.patch.object(oauth.httpx, "AsyncClient", side_effect=lambda **kw: CountingClient()):
                res = self.call("nxai_delegated_single_check", "list_plans")
            self.assertFalse(res.get("isError"), res)
            self.assertEqual(calls["count"], 1)

    def test_deep_antigravity_mcp_tools_quota_artifacts_answer_and_compact_plan(self):
        db.save_model_capabilities("vps", "agy", [
            {"id": "gemini-4-neon-medium", "name": "Neon Medium", "efforts": ["medium"], "default_effort": "medium"},
        ])
        tokens, _ = self.tokens()
        token = tokens["access_token"]

        # 1. list_models includes parsed quota (with disabled warning) and capabilities
        fake_usage = (
            "Gemini Models\tWeekly Limit Remaining\t80%\t2026-12-28T02:11:07Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t59%\t2026-12-25T13:24:10Z\n"
            "Claude and GPT models\tWeekly Limit Remaining\t0%\t2026-12-29T01:01:40Z\n"
            "Claude and GPT models\tFive Hour Limit Remaining\tdisabled\t\n"
        )
        import model_capabilities
        with mock.patch.object(model_capabilities, "probe_agy_usage", return_value={"checked_at": 1, **model_capabilities.parse_agy_usage_output(fake_usage), "error": None}), \
             mock.patch.object(model_capabilities, "probe_agy_capabilities", return_value={"checked_at": 1, "slash_commands": model_capabilities.BUILTIN_SLASH_COMMANDS, "agents": ["challenger"], "plugins": [], "skills_count": 2, "skills": ["autopilot", "stitch::generate-design"], "acp_features": ["slash_commands"]}):
            cat = self.value(self.call(token, "list_models"))
        self.assertEqual(len(cat["quota"]["buckets"]), 2)
        self.assertTrue(any("Claude" in w for w in cat["quota"]["warnings"]))
        self.assertIn("challenger", cat["capabilities"]["agents"])

        # 2. list_workspaces supports machine="all" and gives helpful error on unknown machine
        ws_all = self.value(self.call(token, "list_workspaces", {"machine": "all"}))
        self.assertIn("items", ws_all)
        bad_ws = self.call(token, "list_workspaces", {"machine": "nonexistent_pc"})
        self.assertTrue(bad_ws.get("isError"))
        self.assertIn("available: vps", bad_ws["content"][0]["text"])

        # 3. create_plan + compact get_plan vs include_output=True + artifacts + answer_step_request
        root_path = Path(self.temp.name)
        work = root_path / "deep-proj"
        work.mkdir()
        extra = root_path / "extra-proj"
        extra.mkdir()
        plan = self.value(self.call(token, "create_plan", {"body": {
            "title": "深度整合測試",
            "goal": "驗證精簡輪詢、Artifact 讀取與 ACP 回覆",
            "cwd": str(work),
            "default_machine": "vps",
            "steps": [{
                "title": "ACP 互動步驟",
                "instruction": "/stitch::generate-design 設計首頁",
                "model": "gemini-4-neon-medium",
                "engine": "acp",
                "add_dirs": [str(extra)],
                "agent": "challenger",
            }],
        }}))
        step = plan["steps"][0]
        task_id = step["task_id"]
        self.assertEqual(step["engine"], "acp")
        self.assertEqual(step["add_dirs"], [str(extra.resolve())])
        self.assertEqual(step["agent"], "challenger")

        # Seed step output, session_id, artifact, and pending ACP request
        sess_id = "sess-artifact-test-1"
        brain_root = root_path / "fake-brain"
        sess_dir = brain_root / sess_id
        sess_dir.mkdir(parents=True)
        (sess_dir / "implementation_plan.md").write_text("# Plan\nHello artifact", encoding="utf-8")
        (sess_dir / "implementation_plan.md.metadata.json").write_text(json.dumps({"summary": "Plan summary", "userFacing": True}), encoding="utf-8")
        outside = root_path / "secret.txt"
        outside.write_text("TOP SECRET", encoding="utf-8")
        (sess_dir / "escape.md").symlink_to(outside)

        with db.connect() as conn:
            conn.execute("UPDATE tasks SET output=?, thread_agy=? WHERE id=?", ("FULL OUTPUT BODY" * 50, sess_id, task_id))
            conn.execute("UPDATE plan_steps SET session_id=?, token_usage_json=? WHERE id=?", (sess_id, json.dumps({"input_tokens": 1234, "cache_read_tokens": 8000, "output_tokens": 321}), step["id"]))

        # Compact get_plan omits full output by default, includes token_usage; include_output=True returns full output
        compact = self.value(self.call(token, "get_plan", {"plan_id": plan["id"]}))
        self.assertNotIn("output", compact["steps"][0])
        self.assertGreater(compact["steps"][0]["output_chars"], 100)
        self.assertEqual(compact["steps"][0]["token_usage"]["input_tokens"], 1234)
        full = self.value(self.call(token, "get_plan", {"plan_id": plan["id"], "include_output": True}))
        self.assertIn("FULL OUTPUT BODY", full["steps"][0]["output"])

        # get_step_output lists artifacts; read_step_artifact reads safely & blocks traversal/symlink/trailing-slash metadata
        with mock.patch.dict(os.environ, {"AI_MANAGER_BRAIN_DIRS": str(brain_root)}), \
             mock.patch("plans._fetch_hub_live_snapshot", return_value=None):
            step_out = self.value(self.call(token, "get_step_output", {"plan_id": plan["id"], "step_id": step["id"]}))
            self.assertEqual([a["name"] for a in step_out["artifacts"]], ["implementation_plan.md"])
            self.assertEqual(step_out["token_usage"]["output_tokens"], 321)
            art = self.value(self.call(token, "read_step_artifact", {
                "plan_id": plan["id"], "step_id": step["id"], "name": "implementation_plan.md",
            }))
            self.assertIn("Hello artifact", art["content"])
            for bad_name in ("../secret.txt", "escape.md", "implementation_plan.md.metadata.json/", "implementation_plan.md.metadata.json"):
                denied = self.call(token, "read_step_artifact", {
                    "plan_id": plan["id"], "step_id": step["id"], "name": bad_name,
                })
                self.assertTrue(denied.get("isError"), f"Expected error for artifact name={bad_name!r}")

        # Verify read_step_artifact MCP schema marks 'name' required (not PydanticUndefined default)
        mcp_instance = mcp_app.create_mcp(server)
        self.assertIn("name", mcp_instance._tool_manager._tools["read_step_artifact"].parameters.get("required", []))

        # Verify conversation_id fragment injection (#) is rejected on both list_hub_conversations and send_hub_message
        inj_send = self.call(token, "send_hub_message", {
            "conversation_id": "start#",
            "body": {"text": "hijack"},
        })
        self.assertTrue(inj_send.get("isError"))
        inj_list = self.call(token, "list_hub_conversations", {"conversation_id": "?limit=100#"})
        self.assertTrue(inj_list.get("isError"))

        # Verify add_dirs rejects parent of sensitive dirs (~ / home)
        bad_home_dir = self.call(token, "create_plan", {"body": {
            "title": "Bad Home Dir",
            "goal": "Reject home dir",
            "cwd": str(work),
            "default_machine": "vps",
            "steps": [{
                "title": "S1",
                "instruction": "Inspect",
                "model": "gemini-4-neon-medium",
                "add_dirs": [str(Path.home())],
            }],
        }})
        self.assertTrue(bad_home_dir.get("isError"))

        # answer_step_request answers pending ACP permission request over MCP
        req_id = db.save_acp_request(task_id, "conn-mcp", "session/request_permission", {
            "sessionId": sess_id,
            "toolCall": {"title": "Run deploy"},
            "options": [{"optionId": "allow", "name": "Allow"}],
        })
        answered = self.value(self.call(token, "answer_step_request", {
            "request_id": req_id,
            "body": {"result": {"outcome": {"outcome": "selected", "optionId": "allow"}}},
        }))
        self.assertEqual(answered["state"], "answered")

        # list_hub_conversations & send_hub_message
        import antigravity_hub
        with mock.patch.object(antigravity_hub, "list_conversations", return_value={"conversations": [{"conversation_id": "hub-1", "title": "Native"}], "count": 1}), \
             mock.patch.object(antigravity_hub, "send_conversation_message", return_value={"ok": True}):
            hub_list = self.value(self.call(token, "list_hub_conversations", {"limit": 5}))
            self.assertEqual(hub_list["count"], 1)
            hub_send = self.value(self.call(token, "send_hub_message", {
                "conversation_id": "hub-1",
                "body": {"text": "繼續分析"},
            }))
            self.assertTrue(hub_send["ok"])

        # Enriched mcp_audit records duration_ms, target_id, and detail
        audits = db.many("SELECT * FROM mcp_audit ORDER BY id DESC LIMIT 10")
        self.assertTrue(any(a.get("duration_ms") is not None and a.get("target_id") for a in audits))
        err_audit = db.one("SELECT * FROM mcp_audit WHERE tool='list_workspaces' AND outcome='http_400' ORDER BY id DESC LIMIT 1")
        self.assertIsNotNone(err_audit)
        self.assertIn("available: vps", err_audit["detail"] or "")
