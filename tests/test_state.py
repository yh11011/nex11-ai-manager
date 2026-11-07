import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["AI_MANAGER_DATA"] = tempfile.mkdtemp(prefix="ai-manager-test-")
os.environ["JWT_SECRET_KEY"] = "test-only-secret"

import db
import scheduler
from jose import jwt
from fastapi.testclient import TestClient
from server import app
import server


class TaskStateTests(unittest.TestCase):
    def test_task_list_index_upgrade_preserves_results_and_reduces_work(self):
        with db.connect() as conn:
            # Model an existing database before these indexes were introduced.
            for name in ('tasks_created', 'events_task_kind', 'conversation_messages_task_state'):
                conn.execute(f'DROP INDEX {name}')
            for i in range(12):
                task_id = f'index-test-{i}'
                conn.execute("""INSERT INTO tasks(id,title,prompt,machine,provider,cwd,status,error,created_at,updated_at)
                    VALUES(?, 'Index regression', 'Inspect', 'vps', 'codex', ?, ?, ?, ?, ?)""",
                    (task_id, self.temp.name, 'queued' if i == 0 else 'waiting_input',
                     'Failed' if i == 1 else None, i, i))
                conn.executemany("INSERT INTO events(task_id,kind,message,created_at) VALUES(?,?, '', 1)",
                    [(task_id, 'finished'), (task_id, 'approved')] + [(task_id, 'heartbeat')] * 300)
                conn.executemany("""INSERT INTO conversation_messages(task_id,client_id,text,state,created_at)
                    VALUES(?,?, '', 'received', 1)""", [(task_id, str(j)) for j in range(30)])
                if i in (2, 3):
                    conn.execute("""INSERT INTO conversation_messages(task_id,client_id,text,state,created_at)
                        VALUES(?, 'pending', '', ?, 1)""", (task_id, 'queued' if i == 2 else 'submitting'))
                if i == 4:
                    conn.execute("INSERT INTO events(task_id,kind,message,created_at) VALUES(?, 'comment', '', 1)", (task_id,))

        query = db.TASK_REVIEW_SELECT + ' ORDER BY created_at DESC LIMIT 200'

        def measured_query():
            steps = 0

            def progress():
                nonlocal steps
                steps += 1
                return 0

            with db.connect() as conn:
                conn.set_progress_handler(progress, 1)
                rows = [dict(row) for row in conn.execute(query)]
                conn.set_progress_handler(None, 0)
            return rows, steps

        before, before_steps = measured_query()
        db.init()
        db.init()  # Startup migrations remain safe to repeat.
        after, after_steps = measured_query()
        self.assertEqual(after, before)
        self.assertEqual([row['id'] for row in after if row['human_approved']],
                         [f'index-test-{i}' for i in range(11, 4, -1)])
        self.assertEqual([row['id'] for row in after if row['pending_input']],
                         ['index-test-3', 'index-test-2'])
        self.assertLess(after_steps, before_steps // 5)

    def test_api_native_modes_and_preset_creation(self):
        body = {'title': 'Native test', 'prompt': 'Inspect', 'machine': 'vps', 'provider': 'codex',
                'cwd': self.temp.name, 'backup': False}
        for mode in ('direct', 'plan', 'goal'):
            response = self.client.post('/ai/api/tasks', json={**body, 'codex_mode': mode})
            self.assertEqual(response.status_code, 200, response.text)
            task = response.json()
            self.assertEqual(task['codex_mode'], mode)
            self.assertEqual(bool(task['plan_only']), mode == 'plan')
            self.assertIsNotNone(db.one('SELECT task_id FROM conversations WHERE task_id=?', (task['id'],)))
        self.assertEqual(self.client.post('/ai/api/tasks', json={**body, 'codex_mode': 'goal', 'interactive': False}).status_code, 400)
        self.assertEqual(self.client.post('/ai/api/tasks', json={**body, 'codex_mode': 'fake'}).status_code, 422)
        preset = db.save_ai_preset('Native preset', 'codex', 'vps', backup=False)
        response = self.client.post('/ai/api/tasks/from-preset', json={'title': 'Preset goal', 'prompt': 'Verify',
            'cwd': self.temp.name, 'preset_id': preset['id'], 'codex_mode': 'goal'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['codex_mode'], 'goal')

    def test_explicit_human_approval_and_new_conversation_round(self):
        import conversations
        row = db.create_task('手動長標題保持完整不要自動改寫', 'Inspect', 'vps', 'codex', self.temp.name, interactive=True)
        task_id = row['id']
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='waiting_input',output='Result' WHERE id=?", (task_id,))
            conn.execute("UPDATE conversations SET state='open',runtime_state='idle' WHERE task_id=?", (task_id,))
            conn.execute("UPDATE conversation_messages SET state='received' WHERE task_id=?", (task_id,))
        self.assertFalse(self.client.get('/ai/api/tasks').json()[0]['human_approved'])
        response = self.client.post(f'/ai/api/tasks/{task_id}/approve')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['human_approved'])
        self.assertEqual(response.json()['status'], 'waiting_input')
        self.assertEqual(response.json()['title'], row['title'])
        db.event(task_id, 'heartbeat', 'Still connected')
        self.assertTrue(self.client.get(f'/ai/api/tasks/{task_id}').json()['human_approved'])
        conversations.enqueue(task_id, 'Follow up', 'followup')
        self.assertFalse(self.client.get('/ai/api/tasks').json()[0]['human_approved'])
        self.assertEqual(self.client.post(f'/ai/api/tasks/{task_id}/approve').status_code, 409)
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='received' WHERE task_id=?", (task_id,))
        db.event(task_id, 'start', 'Second turn')
        db.event(task_id, 'finished', 'Second result')
        self.assertFalse(self.client.get(f'/ai/api/tasks/{task_id}').json()['human_approved'])
        self.assertTrue(self.client.post(f'/ai/api/tasks/{task_id}/approve').json()['human_approved'])

    def test_delivery_is_not_human_approval_and_active_tasks_reject_it(self):
        row = db.create_task('Delivery', 'Inspect', 'vps', 'codex', self.temp.name)
        task_id = row['id']
        self.assertEqual(self.client.post(f'/ai/api/tasks/{task_id}/approve').status_code, 409)
        for status in ('delivered', 'waiting_review'):
            with db.connect() as conn:
                conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
            self.assertFalse(self.client.get('/ai/api/tasks').json()[0]['human_approved'])
        self.assertTrue(self.client.post(f'/ai/api/tasks/{task_id}/approve').json()['human_approved'])
        self.assertEqual(db.one('SELECT status FROM tasks WHERE id=?', (task_id,))['status'], 'delivered')

    def test_existing_titles_have_display_alias_without_database_rewrite(self):
        title = '請改善目前的 Dashboard 並整合所有歷史工作與專案資訊'
        row = db.create_task(title, 'Original prompt', 'vps', 'codex', self.temp.name)
        for result in (self.client.get('/ai/api/tasks').json()[0], self.client.get('/ai/api/tasks/'+row['id']).json()):
            self.assertEqual(result['title'], title)
            self.assertEqual(result['display_title'], '強化任務總覽')
            self.assertEqual(result['prompt'], 'Original prompt')
        self.assertEqual(db.one('SELECT title FROM tasks WHERE id=?', (row['id'],))['title'], title)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data = db.DATA_DIR
        self.old_db_path = db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / "tasks.sqlite3"
        db.init()
        self.title_mock = mock.patch('task_titles.generate_title', side_effect=lambda prompt: '檢查部署流程')
        self.title_mock.start()
        self.addCleanup(self.title_mock.stop)
        self.client = TestClient(app)
        token = jwt.encode({"sub": "1", "username": "yh"}, os.environ["JWT_SECRET_KEY"], algorithm="HS256")
        self.client.cookies.set("ai_session", token)

    def tearDown(self):
        db.DATA_DIR = self.old_data
        db.DB_PATH = self.old_db_path
        self.temp.cleanup()

    def test_workspace_catalog_filters_machine_and_merges_old_paths(self):
        root = Path(self.temp.name) / "workspace"
        root.mkdir()
        project = root / "demo"
        project.mkdir()
        (root / ".hidden").mkdir()
        (root / "file.txt").write_text("not a directory")
        alias = Path(self.temp.name) / "old-demo"
        alias.symlink_to(project, target_is_directory=True)
        db.create_task("old", "prompt", "vps", "codex", str(alias))
        db.create_task("missing", "prompt", "vps", "codex", str(root / "missing"))
        with db.connect() as conn:
            conn.execute("INSERT INTO machines(name,token_hash) VALUES (?,?)", ("windows", "test"))
        db.create_task("remote", "prompt", "windows", "codex", r"C:\Projects\Remote")
        self.assertEqual(TestClient(app).get("/ai/api/workspaces").status_code, 401)
        with mock.patch.dict(os.environ, {"AI_MANAGER_PROJECT_ROOT": str(root)}):
            self.assertEqual(self.client.get("/ai/api/workspaces").json(),
                             [{"name": "demo", "cwd": str(project)}])
            self.assertEqual(self.client.get("/ai/api/workspaces?machine=windows").json(),
                             [{"name": "Remote", "cwd": r"C:\Projects\Remote"}])
            self.assertEqual(self.client.get("/ai/api/workspaces?machine=unknown").status_code, 400)

    def test_codex_model_catalog_is_authenticated_cached_and_resilient(self):
        server._model_cache.update(expires_at=0, models=[])
        model = {"model": "gpt-6-sol", "displayName": "GPT-6 Sol", "isDefault": True,
                 "defaultReasoningEffort": "medium", "supportedReasoningEfforts": [
                     {"reasoningEffort": "low"}, {"reasoningEffort": "medium"}]}
        self.assertEqual(TestClient(app).get("/ai/api/codex/models").status_code, 401)
        with mock.patch.object(server.quota, "models", return_value=[model, {"model": "hidden", "hidden": True}]) as query:
            first = self.client.get("/ai/api/codex/models").json()
            second = self.client.get("/ai/api/codex/models").json()
        self.assertEqual(first, second)
        self.assertEqual(first["models"], [{"id": "gpt-6-sol", "name": "GPT-6 Sol",
            "default_effort": "medium", "efforts": ["low", "medium"], "is_default": True}])
        query.assert_called_once()
        server._model_cache["expires_at"] = 0
        with mock.patch.object(server.quota, "models", side_effect=TimeoutError("unavailable")):
            failure = self.client.get("/ai/api/codex/models").json()
        self.assertFalse(failure["available"])
        self.assertEqual(failure["models"], [])

    def test_quota_queries_persist_success_failure_and_paginate(self):
        report = {"rateLimitsByLimitId": {"codex": {
            "primary": {"usedPercent": 23, "windowDurationMins": 300, "resetsAt": 123456},
            "secondary": {"usedPercent": 47, "windowDurationMins": 10080}}}}
        with mock.patch.object(server.quota, "read", return_value=report) as query:
            first = self.client.get("/ai/api/quota?source=login").json()
            self.assertTrue(first["available"])
            self.assertEqual(first["limits"], report["rateLimitsByLimitId"])
            history = self.client.get("/ai/api/quota/history").json()
            query.assert_called_once()
        self.assertEqual(history["items"][0]["source"], "login")
        import json
        self.assertEqual(json.loads(db.one("SELECT report_json FROM quota_history")["report_json"]), report)
        with mock.patch.object(server.quota, "read", side_effect=TimeoutError("timeout")):
            failure = self.client.get("/ai/api/quota?source=manual").json()
        self.assertFalse(failure["available"])
        page = self.client.get("/ai/api/quota/history?limit=1").json()
        self.assertEqual(page["items"][0]["error"], "timeout")
        older = self.client.get(f"/ai/api/quota/history?limit=1&before={page['next_before']}").json()
        self.assertEqual(older["items"][0]["id"], first["id"])
        self.assertIsNone(older["next_before"])
        db.init()
        self.assertEqual(len(db.quota_history()["items"]), 2)
        self.assertEqual(self.client.get("/ai/api/quota/history?limit=0").status_code, 422)
        self.assertEqual(self.client.get("/ai/api/quota?source=invalid").status_code, 422)
        anonymous = TestClient(app)
        self.assertEqual(anonymous.get("/ai/api/quota/history").status_code, 401)
        with mock.patch.object(server.quota, "read") as query:
            self.assertEqual(anonymous.get("/ai/api/quota").status_code, 401)
            query.assert_not_called()
        self.assertEqual(len(db.quota_history()["items"]), 2)

    def test_owner_only_and_cli_device_flow(self):
        outsider = jwt.encode({"sub": "3", "username": "yy"}, os.environ["JWT_SECRET_KEY"], algorithm="HS256")
        outsider_client = TestClient(app)
        outsider_client.cookies.set("ai_session", outsider)
        self.assertEqual(outsider_client.get("/ai/api/me").status_code, 401)
        started = self.client.post("/ai/api/device/start", json={}).json()
        code, token = started["code"], started["token"]
        self.assertFalse(self.client.post(f"/ai/api/device/{code}/status", json={"token": token}).json()["approved"])
        self.assertEqual(self.client.post(f"/ai/api/device/{code}/approve", json={}).status_code, 200)
        self.assertTrue(self.client.post(f"/ai/api/device/{code}/status", json={"token": token}).json()["approved"])
        other = TestClient(app)
        self.assertEqual(other.get("/ai/api/me", headers={"Authorization": f"Bearer {token}"}).status_code, 200)

    def test_conversation_api_default_auth_queue_and_close(self):
        with tempfile.TemporaryDirectory() as cwd:
            response = self.client.post("/ai/api/tasks", json={"title": "Chat", "prompt": "Discuss", "machine": "vps",
                "provider": "codex", "cwd": cwd, "backup": False})
            self.assertEqual(response.status_code, 200)
            task = response.json()
            prefix = "/ai/api/tasks/" + task["id"]
            self.assertTrue(self.client.get(prefix).json()["interactive"])
            self.assertEqual(TestClient(app).get(prefix + "/conversation").status_code, 401)
            first = self.client.post(prefix + "/messages", json={"text": "More", "client_id": "one"})
            second = self.client.post(prefix + "/messages", json={"text": "More", "client_id": "one"})
            self.assertEqual(first.json(), second.json())
            self.assertEqual(self.client.post(prefix + "/conversation/close", json={}).json()["state"], "closing")
            self.assertEqual(self.client.post(prefix + "/messages", json={"text": "Late", "client_id": "two"}).status_code, 409)
            self.assertEqual(len(self.client.get(prefix + "/conversation").json()["messages"]), 2)

    def test_optional_title_consistent_across_creation_routes(self):
        with tempfile.TemporaryDirectory() as cwd, mock.patch('task_titles.generate_title', return_value='修正後續對話回傳') as generate:
            settings = {'prompt': '請修正第一輪完成後新訊息未顯示的問題', 'machine': 'vps',
                        'provider': 'codex', 'cwd': cwd, 'backup': False}
            for title in (None, '', '   '):
                payload = dict(settings)
                if title is not None:
                    payload['title'] = title
                response = self.client.post('/ai/api/tasks', json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['title'], '修正後續對話回傳')
                self.assertTrue(self.client.get('/ai/api/tasks/' + response.json()['id']).json()['interactive'])
            manual = self.client.post('/ai/api/tasks', json={**settings, 'title': '自訂標題', 'interactive': False}).json()
            self.assertEqual(manual['title'], '自訂標題')
            preset = db.save_ai_preset('default', 'codex', 'vps', backup=False, is_default=True)
            quick = self.client.post('/ai/api/tasks/from-preset', json={'prompt': settings['prompt'], 'cwd': cwd}).json()
            self.assertEqual(quick['title'], '修正後續對話回傳')
            self.assertEqual(generate.call_count, 4)

    def test_slash_creation_and_command_endpoints_are_authoritative(self):
        with tempfile.TemporaryDirectory() as cwd:
            settings = {'title': '規劃登入重構', 'prompt': '/plan 重構登入流程',
                        'provider': 'codex', 'machine': 'vps', 'cwd': cwd, 'backup': True, 'review': True}
            response = self.client.post('/ai/api/tasks', json=settings)
            self.assertEqual(response.status_code, 200, response.text)
            task = response.json()
            self.assertEqual((task['prompt'], task['plan_only'], task['backup'], task['review']), ('重構登入流程', 1, 0, 0))
            preset = db.save_ai_preset('default', 'codex', 'vps', is_default=True)
            invalid_schedule = self.client.post('/ai/api/schedules', json={'title': 'Bad', 'prompt': '/foo',
                'cron': '0 9 * * *', 'timezone': 'UTC', 'preset_id': preset['id'], 'cwd': cwd})
            self.assertEqual(invalid_schedule.status_code, 400)
            quick = self.client.post('/ai/api/tasks/from-preset', json={'title': '規劃預設任務', 'prompt': '/plan 修正回傳', 'cwd': cwd}).json()
            self.assertEqual(quick['plan_only'], 1)
            catalog = self.client.get('/ai/api/commands', params={'context': 'conversation', 'task_id': task['id']}).json()
            self.assertTrue(catalog[0]['available'])
            prefix = '/ai/api/tasks/' + task['id']
            message = self.client.post(prefix + '/messages', json={'text': '/plan 新目標', 'client_id': 'plan-api'}).json()
            self.assertEqual((message['command'], message['plan_only']), ('plan', 1))
            before = len(db.many('SELECT * FROM conversation_messages'))
            result = self.client.post(prefix + '/commands', json={'text': '/status', 'client_id': 'status-api'})
            self.assertEqual(result.json()['status'], 'queued')
            self.assertEqual(len(db.many('SELECT * FROM conversation_messages')), before)
            unknown = self.client.post(prefix + '/messages', json={'text': '/foo', 'client_id': 'unknown'})
            self.assertEqual(unknown.status_code, 400)
            self.assertIn('未知指令 /foo', unknown.json()['detail'])
            self.assertEqual(len(db.many('SELECT * FROM conversation_messages')), before)
            self.assertEqual(TestClient(app).get('/ai/api/commands').status_code, 401)
            self.assertEqual(TestClient(app).post(prefix + '/commands', json={'text': '/status', 'client_id': 'anonymous'}).status_code, 401)

    def test_claim_version_and_completion(self):
        with tempfile.TemporaryDirectory() as cwd:
            task = self.client.post("/ai/api/tasks", json={"title": "T", "prompt": "Do T", "machine": "vps",
                "provider": "codex", "cwd": cwd, "backup": False, "interactive": False}).json()
            self.assertEqual(task["status"], "queued")
            claimed = db.claim("vps", f"runner:{task['id']}")
            self.assertEqual(claimed["status"], "running")
            self.assertIsNone(db.claim("vps", "second"))
            with self.assertRaises(ValueError):
                db.update(task["id"], task["version"], status="delivered")
            self.assertTrue(db.heartbeat(task["id"], f"runner:{task['id']}"))
            with mock.patch('terminals.pane', return_value={'pane_pid': 123, 'pane_dead': False, 'exit_code': None}):
                runtime = self.client.get(f"/ai/api/tasks/{task['id']}").json()
            self.assertEqual(runtime['tmux_session'], 'ai-task-' + task['id'])
            self.assertIn('tmux -S', runtime['attach_command'])
            self.assertIn('ai-task-' + task['id'], runtime['attach_command'])
            self.assertEqual(runtime['pane']['pane_pid'], 123)
            self.assertEqual(runtime['worker_unit'], f"ai-job-{task['id']}-1.service")
            db.finish(task["id"], f"runner:{task['id']}", "delivered", "Result")
            self.assertEqual(self.client.get(f"/ai/api/tasks/{task['id']}").json()["output"], "Result")

    def test_model_and_effort_are_saved_and_validated(self):
        with tempfile.TemporaryDirectory() as cwd:
            response = self.client.post("/ai/api/tasks", json={
                "title": "Configured", "prompt": "Work", "machine": "vps", "provider": "both",
                "cwd": cwd, "discussion": True, "backup": False,
                "codex_model": "gpt-6-astra", "codex_effort": "high",
                "agy_model": "gemini-3.8-flash-high", "agy_effort": "low"})
            self.assertEqual(response.status_code, 200)
            task = self.client.get(f"/ai/api/tasks/{response.json()['id']}").json()
            self.assertEqual((task["codex_model"], task["codex_effort"]), ("gpt-6-astra", "high"))
            self.assertEqual((task["agy_model"], task["agy_effort"]), ("gemini-3.8-flash-high", "low"))
            ultra = {"title": "Ultra", "prompt": "Work", "machine": "vps", "provider": "codex",
                     "cwd": cwd, "codex_model": "gpt-6-sol", "codex_effort": "ultra", "backup": False}
            self.assertEqual(self.client.post("/ai/api/tasks", json=ultra).status_code, 200)
            invalid = {"title": "Invalid", "prompt": "Work", "machine": "vps",
                       "provider": "codex", "cwd": cwd, "codex_model": "gpt-6-astra",
                       "codex_effort": "none"}
            self.assertEqual(self.client.post("/ai/api/tasks", json=invalid).status_code, 400)
            invalid["codex_model"] = "bad model"
            self.assertEqual(self.client.post("/ai/api/tasks", json=invalid).status_code, 422)

    def test_ai_preset_can_publish_description_with_saved_settings(self):
        with tempfile.TemporaryDirectory() as cwd:
            settings = {"name": "日常開發", "provider": "codex", "machine": "vps",
                        "codex_model": "gpt-6-sol", "codex_effort": "high",
                        "review": True, "backup": False, "is_default": True}
            created = self.client.post("/ai/api/presets", json=settings)
            self.assertEqual(created.status_code, 200)
            preset = created.json()
            self.assertEqual(self.client.get("/ai/api/presets").json()[0]["id"], preset["id"])
            self.assertNotIn("cwd", preset)
            self.assertNotIn("cwd", self.client.get("/ai/api/presets").json()[0])
            self.assertEqual(self.client.post("/ai/api/tasks/from-preset",
                                              json={"prompt": "缺少工作目錄"}).status_code, 422)
            published = self.client.post("/ai/api/tasks/from-preset", json={"prompt": "檢查部署流程", "cwd": cwd})
            self.assertEqual(published.status_code, 200)
            task = published.json()
            self.assertEqual(task["title"], "檢查部署流程")
            self.assertEqual((task["provider"], task["codex_model"], task["codex_effort"]),
                             ("codex", "gpt-6-sol", "high"))
            self.assertEqual((task["cwd"], task["review"], task["backup"]), (cwd, 1, 0))
            with tempfile.TemporaryDirectory() as other_cwd:
                another = self.client.post("/ai/api/tasks/from-preset",
                                           json={"prompt": "另一個任務", "cwd": other_cwd})
                self.assertEqual(another.status_code, 200)
                self.assertEqual(another.json()["cwd"], other_cwd)
            settings["codex_effort"] = "medium"
            updated = self.client.put(f"/ai/api/presets/{preset['id']}", json=settings)
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["codex_effort"], "medium")
            self.assertEqual(self.client.delete(f"/ai/api/presets/{preset['id']}").status_code, 200)
            self.assertEqual(self.client.post("/ai/api/tasks/from-preset", json={"prompt": "再試一次", "cwd": cwd}).status_code, 409)

    def test_existing_schedule_keeps_its_directory_after_migration(self):
        preset = db.save_ai_preset("Legacy", "codex", "vps")
        with db.connect() as conn:
            conn.execute("UPDATE ai_presets SET cwd=? WHERE id=?", ("/legacy/project", preset["id"]))
            conn.execute("DROP TABLE schedules")
            conn.execute("""CREATE TABLE schedules (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL,
                cron TEXT NOT NULL, timezone TEXT NOT NULL, preset_id TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1, next_at INTEGER NOT NULL,
                created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""")
            conn.execute("""INSERT INTO schedules(id,title,prompt,cron,timezone,preset_id,next_at,created_at,updated_at)
                            VALUES(?,?,?,?,?,?,?,?,?)""",
                         ("old", "Daily", "Work", "0 9 * * *", "UTC", preset["id"], 1, 1, 1))
        db.init()
        self.assertEqual(db.one("SELECT cwd FROM schedules WHERE id='old'")["cwd"], "/legacy/project")

    def test_existing_task_table_gains_model_columns(self):
        db.DB_PATH.unlink()
        conn = sqlite3.connect(db.DB_PATH)
        try:
            conn.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT)")
            conn.execute("INSERT INTO tasks(id,title) VALUES('old','Existing')")
            conn.commit()
        finally:
            conn.close()
        db.init()
        row = db.one("SELECT * FROM tasks WHERE id='old'")
        self.assertEqual(row["title"], "Existing")
        for name in ("codex_model", "codex_effort", "agy_model", "agy_effort"):
            self.assertIsNone(row[name])

    def test_waiting_quota_is_due_only_after_reset(self):
        t = db.create_task("Quota", "Wait", "vps", "codex", "/tmp", backup=False)
        claimed = db.claim("vps", f"runner:{t['id']}")
        db.finish(t["id"], f"runner:{t['id']}", "waiting_quota", resume_at=db.now() + 1000)
        self.assertIsNone(db.claim("vps", "other"))
        latest = db.one("SELECT * FROM tasks WHERE id=?", (t["id"],))
        db.update(t["id"], latest["version"], resume_at=db.now() - 1)
        self.assertEqual(db.claim("vps", "other")["id"], t["id"])

    def test_expired_runner_lease_requeues_without_duplicating_active_unit(self):
        from unittest.mock import patch
        t = db.create_task("Restart", "Continue", "vps", "codex", "/tmp", backup=False)
        db.claim("vps", f"runner:{t['id']}")
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET lease_until=? WHERE id=?", (db.now() - 1, t["id"]))
        with patch.object(scheduler, "unit_active", return_value=True):
            scheduler.reconcile()
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (t["id"],))["status"], "running")
        with patch.object(scheduler, "unit_active", return_value=False):
            scheduler.reconcile()
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (t["id"],))["status"], "queued")

    def test_failed_final_upload_retries_without_rerunning_work(self):
        t = db.create_task("Upload", "Work", "vps", "codex", "/tmp", backup=True)
        db.claim("vps", f"runner:{t['id']}")
        db.finish(t["id"], f"runner:{t['id']}", "upload_pending", "Completed work",
                  resume_at=db.now() + 1000, phase="backup_after")
        self.assertIsNone(db.claim("vps", "another"))
        latest = db.one("SELECT * FROM tasks WHERE id=?", (t["id"],))
        db.update(t["id"], latest["version"], resume_at=db.now() - 1)
        retry = db.claim("vps", f"runner:{t['id']}")
        self.assertEqual(retry["phase"], "backup_after")
        self.assertEqual(retry["output"], "Completed work")

    def test_all_index_assets_are_served(self):
        client = TestClient(app)
        res = client.get('/ai/')
        self.assertEqual(res.status_code, 200)
        for asset in ('chat.css', 'chat.js', 'external-records.css', 'external-records.js', 'workbench.css', 'workbench.js'):
            r = client.get(f'/ai/assets/{asset}')
            self.assertEqual(r.status_code, 200, f'Asset {asset} failed with {r.status_code}')
        self.assertEqual(client.get('/ai/assets/unknown.js').status_code, 404)


if __name__ == "__main__":
    unittest.main()
