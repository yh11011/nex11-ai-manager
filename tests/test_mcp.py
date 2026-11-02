"""OAuth and MCP integration tests; no scheduler, real credentials or live AI."""
import asyncio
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
                if function is server.tasks:
                    started.set()
                    await asyncio.Event().wait()
                return await original(function, *args, **kwargs)

            with mock.patch.object(mcp_app, 'get_access_token', return_value=verified), mock.patch.object(
                    mcp_app, 'run_in_threadpool', side_effect=blocked_endpoint):
                pending = asyncio.create_task(manager.call_tool('list_tasks', {}))
                try:
                    await asyncio.wait_for(started.wait(), 3)
                finally:
                    pending.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await pending
        asyncio.run(run())
        self.assertEqual(db.one("SELECT outcome FROM mcp_audit WHERE tool='list_tasks'")['outcome'], 'canceled')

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

            def waiting_audit(*args):
                self.assertNotEqual(threading.get_ident(), loop_thread)
                started.set()
                health_during_wait.append(release.wait(2))
                return original(*args)

            with mock.patch.object(mcp_app, 'get_access_token', return_value=verified), mock.patch.object(
                    db, 'record_mcp_audit', side_effect=waiting_audit):
                pending = asyncio.create_task(manager.call_tool('list_tasks', {}))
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
        self.assertEqual(db.one("SELECT outcome FROM mcp_audit WHERE tool='list_tasks'")['outcome'], 'ok')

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
        discovery = self.client.get("/.well-known/oauth-authorization-server/ai").json()
        self.assertEqual(discovery["issuer"], oauth.ISSUER)
        resource = self.client.get("/.well-known/oauth-protected-resource/ai/mcp").json()
        self.assertEqual(resource["resource"], oauth.RESOURCE)
        self.assertEqual(resource["scopes_supported"], ["ai.read", "ai.write"])
        result = self.rpc(None, "tools/list")
        self.assertEqual(result.status_code, 401)
        self.assertIn("/.well-known/oauth-protected-resource/ai/mcp", result.headers["www-authenticate"])
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        initialized = self.rpc(token, "initialize", {"protocolVersion": "2025-06-18",
            "capabilities": {}, "clientInfo": {"name": "integration-test", "version": "1"}})
        self.assertEqual(initialized.status_code, 200)
        tools = self.rpc(token, "tools/list").json()["result"]["tools"]
        by_name = {tool["name"]: tool for tool in tools}
        self.assertEqual(len(tools), 40)
        self.assertTrue(by_name["list_tasks"]["annotations"]["readOnlyHint"])
        self.assertTrue(by_name["create_task"]["annotations"]["destructiveHint"])
        self.assertEqual(by_name["create_task"]["_meta"]["securitySchemas"][0]["scopes"], ["ai.read", "ai.write"])
        self.assertEqual(by_name["get_quota_history"]["inputSchema"]["properties"]["limit"]["maximum"], 200)
        for name in ('create_task', 'create_task_from_preset'):
            self.assertIn('codex_mode', json.dumps(by_name[name]['inputSchema']))
            self.assertIn('goal', json.dumps(by_name[name]['inputSchema']))
        self.assertNotIn("add_machine", by_name)
        # OAuth credentials cannot be used as website/agent bearer credentials.
        website = TestClient(server.app)
        self.assertEqual(website.get("/ai/api/tasks", headers={"Authorization": "Bearer " + token}).status_code, 401)

    def test_mcp_creates_each_native_mode(self):
        issued, _ = self.tokens()
        token = issued['access_token']
        for mode in ('direct', 'plan', 'goal'):
            task = self.value(self.call(token, 'create_task', {'body': {
                **self.body, 'interactive': True, 'codex_mode': mode}}))
            self.assertEqual(task['codex_mode'], mode)
            self.assertIsNotNone(db.one('SELECT task_id FROM conversations WHERE task_id=?', (task['id'],)))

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
        tokens, form = self.tokens("ai.read")
        token = tokens["access_token"]
        self.value(self.call(token, "list_tasks"))
        denied = self.call(token, "create_task", {"body": self.body})
        self.assertTrue(denied["isError"])
        self.assertIn("ai.write", denied["content"][0]["text"])
        self.assertEqual(db.many("SELECT * FROM tasks"), [])
        refresh = {"grant_type": "refresh_token", "client_id": form["client_id"],
                   "refresh_token": tokens["refresh_token"], "scope": "ai.read ai.write"}
        self.assertEqual(self.client.post("/ai/oauth/token", data=refresh).status_code, 400)

    def test_main_web_app_lifespan_and_mocked_usage_queries(self):
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        with TestClient(server.app, base_url="https://nex11.me") as website:
            self.assertEqual(website.get("/ai/api/health").json(), {"status": "ok"})
            self.assertEqual(website.get("/ai/").status_code, 200)
            result = website.post("/ai/mcp", headers={"Authorization": "Bearer " + token,
                "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(len(result.json()["result"]["tools"]), 40)
        with mock.patch.object(server.quota, "read", return_value={"rateLimitsByLimitId": {}}):
            usage = self.value(self.call(token, "get_current_quota"))
            self.assertTrue(usage["available"])
            self.assertEqual(len(self.value(self.call(token, "get_quota_history"))["items"]), 1)
        cache = dict(server._model_cache)
        server._model_cache.update(expires_at=0, models=[])
        try:
            with mock.patch.object(server.quota, "models", return_value=[{"model": "test-model"}]):
                self.assertTrue(self.value(self.call(token, "list_codex_models"))["available"])
        finally:
            server._model_cache.update(cache)

    def test_task_queries_validation_and_lifecycle(self):
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        invalid = self.call(token, "create_task", {"body": {**self.body, "provider": "both"}})
        self.assertTrue(invalid["isError"])
        invalid = self.call(token, "create_task", {"body": {**self.body, "provider": "invalid"}})
        self.assertTrue(invalid["isError"])
        invalid = self.call(token, "get_quota_history", {"limit": 0})
        self.assertTrue(invalid["isError"])
        task = self.value(self.call(token, "create_task", {"body": self.body}))
        task_id = task["id"]
        summaries = self.value(self.call(token, "list_tasks"))["items"]
        self.assertNotIn("output", summaries[0])
        self.assertEqual(self.value(self.call(token, "get_task", {"task_id": task_id}))["prompt"], self.body["prompt"])
        self.value(self.call(token, "add_task_comment", {"task_id": task_id, "body": {"text": "Test note"}}))
        self.assertTrue(self.value(self.call(token, "get_task_events", {"task_id": task_id})))
        found = self.value(self.call(token, "search", {"query": "隔離"}))["results"]
        self.assertEqual(found[0]["id"], "task:" + task_id)
        fetched = self.value(self.call(token, "fetch", {"id": found[0]["id"]}))
        self.assertEqual(json.loads(fetched["text"])["id"], task_id)
        self.assertEqual(self.value(self.call(token, "search", {"query": "%"}))["results"], [])
        self.assertTrue(self.call(token, "search", {"query": ""})["isError"])
        self.value(self.call(token, "cancel_task", {"task_id": task_id}))
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (task_id,))["status"], "canceled")
        self.assertTrue(self.call(token, "approve_task", {"task_id": task_id})["isError"])
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='paused' WHERE id=?", (task_id,))
        self.value(self.call(token, "resume_task", {"task_id": task_id}))
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (task_id,))["status"], "queued")
        self.assertTrue(db.one("SELECT * FROM mcp_audit WHERE tool='cancel_task'"))

    def test_projects_presets_schedules_and_messages(self):
        tokens, _ = self.tokens()
        token = tokens["access_token"]
        preset = self.value(self.call(token, "create_ai_preset", {"body": {
            "name": "Test", "provider": "codex", "machine": "vps", "backup": False, "is_default": True}}))
        preset_id = preset["id"]
        task = self.value(self.call(token, "create_task_from_preset", {"body": {
            "prompt": "Test", "cwd": self.temp.name, "interactive": True}}))
        first = self.value(self.call(token, "send_conversation_message", {"task_id": task["id"],
            "body": {"text": "Message", "client_id": "same-message"}}))
        second = self.value(self.call(token, "send_conversation_message", {"task_id": task["id"],
            "body": {"text": "Message", "client_id": "same-message"}}))
        self.assertEqual(first["id"], second["id"])
        self.value(self.call(token, "get_conversation", {"task_id": task["id"]}))
        catalog = self.value(self.call(token, "list_commands", {"context": "conversation", "task_id": task["id"]}))
        self.assertTrue(next(c for c in catalog['items'] if c['name'] == 'plan')['available'])
        planned = self.value(self.call(token, "execute_task_command", {"task_id": task["id"],
            "body": {"text": "/plan Inspect only", "client_id": "mcp-plan"}}))
        self.assertEqual((planned['command'], planned['plan_only']), ('plan', 1))
        self.assertEqual(self.value(self.call(token, "execute_task_command", {"task_id": task["id"],
            "body": {"text": "/status", "client_id": "mcp-status"}}))['status'], 'queued')
        self.value(self.call(token, "control_conversation", {"task_id": task["id"], "action": "close"}))
        project = self.value(self.call(token, "create_project", {"body": {"title": "Draft", "idea": "Test"}}))
        project_id = project["id"]
        self.value(self.call(token, "update_project", {"project_id": project_id,
            "body": {"title": "Updated", "idea": "Updated idea"}}))
        self.value(self.call(token, "publish_project", {"project_id": project_id, "body": {
            "machine": "vps", "cwd": self.temp.name, "simple_preset_id": preset_id, "difficult_preset_id": preset_id}}))
        self.assertTrue(self.call(token, "approve_project_direction", {"project_id": project_id})["isError"])
        self.value(self.call(token, "get_project", {"project_id": project_id}))
        with db.connect() as conn:
            conn.execute("UPDATE projects SET status='awaiting_direction',plan='Test plan' WHERE id=?", (project_id,))
        self.value(self.call(token, "revise_project_direction", {"project_id": project_id,
            "body": {"note": "Revise"}}))
        self.assertEqual(db.one("SELECT status FROM projects WHERE id=?", (project_id,))["status"], "planning")
        with db.connect() as conn:
            conn.execute("UPDATE projects SET status='awaiting_direction' WHERE id=?", (project_id,))
        self.value(self.call(token, "approve_project_direction", {"project_id": project_id}))
        self.assertEqual(db.one("SELECT status FROM projects WHERE id=?", (project_id,))["status"], "breakdown")
        schedule = self.value(self.call(token, "create_schedule", {"body": {
            "title": "Daily", "prompt": "Test", "cron": "0 9 * * *", "timezone": "Asia/Taipei",
            "preset_id": preset_id, "cwd": self.temp.name}}))
        self.assertTrue(self.call(token, "delete_ai_preset", {"preset_id": preset_id})["isError"])
        self.value(self.call(token, "get_schedule_runs", {"schedule_id": schedule["id"]}))
        self.value(self.call(token, "disable_schedule", {"schedule_id": schedule["id"]}))
        self.assertEqual(db.one("SELECT enabled FROM schedules WHERE id=?", (schedule["id"],))["enabled"], 0)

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
