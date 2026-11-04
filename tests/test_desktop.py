import hashlib
import asyncio
import json
import os
import tempfile
import unittest
import threading
import httpx
import anyio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

os.environ.setdefault('AI_MANAGER_DATA', tempfile.mkdtemp(prefix='desktop-test-import-'))
os.environ.setdefault('JWT_SECRET_KEY', 'desktop-test-secret')

import db
import desktop_api
import desktop_worker
import tool_inventory
from fastapi.testclient import TestClient
from jose import jwt
import server


class DesktopTests(unittest.TestCase):
    def test_concurrent_complete_chunk_retries_keep_one_artifact(self):
        self.create()
        job = self.claim()
        content = b'concurrent isolated artifact' * 1000
        checksum = hashlib.sha256(content).hexdigest()
        path = f'/ai/api/desktop/jobs/{job["id"]}/artifacts/concurrent.apk'
        params = {'run_id': job['run_id'], 'sha256': checksum, 'offset': 0, 'total': len(content)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.agent.put(path, params=params, content=content), range(2)))
        self.assertEqual([response.status_code for response in responses], [200, 200])
        self.assertEqual(responses[0].json()['id'], responses[1].json()['id'])
        self.assertEqual(self.client.get('/ai/api/desktop/artifacts/'+responses[0].json()['id']).content, content)
        self.assertEqual(db.one('SELECT COUNT(*) AS n FROM desktop_artifacts')['n'], 1)

    def test_slow_artifact_io_does_not_block_health_requests(self):
        self.create()
        job = self.claim()
        content = b'isolated upload fixture'
        checksum = hashlib.sha256(content).hexdigest()
        params = {'run_id': job['run_id'], 'sha256': checksum, 'offset': 0, 'total': len(content)}
        for target in ('prepare_artifact_upload', 'write_artifact_upload', 'finish_artifact_upload', 'close_artifact_upload'):
            with self.subTest(target=target):
                original = getattr(desktop_api, target)
                started, release = threading.Event(), threading.Event()
                health_during_wait = []

                async def run():
                    loop_thread = threading.get_ident()

                    def waiting_io(*args):
                        self.assertNotEqual(threading.get_ident(), loop_thread)
                        if not started.is_set():
                            started.set()
                            health_during_wait.append(release.wait(2))
                        return original(*args)

                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                            base_url='http://testserver', headers=self.agent.headers) as client:
                        with mock.patch.object(desktop_api, target, side_effect=waiting_io):
                            pending = asyncio.create_task(client.put(
                                f'/ai/api/desktop/jobs/{job["id"]}/artifacts/{target}.apk', params=params, content=content))
                            try:
                                self.assertTrue(await asyncio.to_thread(started.wait, 3))
                                self.assertEqual((await client.get('/ai/api/health')).json(), {'status': 'ok'})
                                release.set()
                                response = await asyncio.wait_for(pending, 3)
                                self.assertEqual(response.status_code, 200, response.text)
                                self.assertEqual(health_during_wait, [True])
                            finally:
                                release.set()
                                await pending
                    self.assertEqual(self.client.get('/ai/api/desktop/artifacts/'+response.json()['id']).content, content)
                asyncio.run(run())
                self.assertEqual([path.name for path in (db.DATA_DIR/'desktop-artifacts').iterdir()], [checksum])

    def test_interrupted_upload_closes_and_removes_temporary_file(self):
        self.create()
        job = self.claim()
        opened = []
        original = desktop_api.prepare_artifact_upload

        def tracked_prepare(*args):
            result = original(*args)
            opened.append(result)
            return result

        async def run(canceled):
            body_started = asyncio.Event()

            async def interrupted_body():
                yield b'partial upload'
                if canceled:
                    body_started.set()
                    await asyncio.Event().wait()
                raise RuntimeError('simulated disconnect')

            async def upload(client):
                await client.put(f'/ai/api/desktop/jobs/{job["id"]}/artifacts/interrupted.apk',
                    params={'run_id': job['run_id'], 'sha256': '0' * 64}, content=interrupted_body())

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                    base_url='http://testserver', headers=self.agent.headers) as client:
                with mock.patch.object(desktop_api, 'prepare_artifact_upload', side_effect=tracked_prepare):
                    if canceled:
                        async with anyio.create_task_group() as group:
                            group.start_soon(upload, client)
                            await asyncio.wait_for(body_started.wait(), 3)
                            group.cancel_scope.cancel()
                        return
                    with self.assertRaises((RuntimeError, ExceptionGroup)) as raised:
                        await upload(client)
                    errors = [raised.exception]
                    while errors:
                        error = errors.pop()
                        if isinstance(error, BaseExceptionGroup):
                            errors.extend(error.exceptions)
                        else:
                            self.assertIsInstance(error, RuntimeError)
                            self.assertEqual(str(error), 'simulated disconnect')
        for canceled in (False, True):
            with self.subTest(canceled=canceled):
                opened.clear()
                asyncio.run(run(canceled))
                self.assertEqual(len(opened), 1)
                self.assertTrue(opened[0][0].closed)
                self.assertFalse(opened[0][1].exists())
                self.assertEqual(db.one('SELECT COUNT(*) AS n FROM desktop_artifacts')['n'], 0)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data, self.old_db = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.client = TestClient(server.app)
        self.client.cookies.set('ai_session', jwt.encode({'sub': '1', 'username': 'yh'}, server.JWT_SECRET, algorithm='HS256'))
        self.identity = 'a' * 32
        self.registration = self.client.post('/ai/api/desktop/register', json={'installation_id': self.identity, 'label': 'windows'}).json()
        self.machine = self.registration['machine_name']
        self.agent = TestClient(server.app)
        self.agent.headers['Authorization'] = 'Bearer ' + self.registration['machine_token']
        with mock.patch('task_titles.generate_title', return_value='Test'):
            self.task = db.create_task('Test', 'Build', 'vps', 'codex', self.temp.name, backup=False, interactive=False)
        self.payload = {'request_key': 'build-1', 'machine': self.machine, 'repository': 'https://github.com/example/demo',
                        'commit_sha': 'f' * 40, 'instruction': 'Build the APK', 'reason': 'SDK only on Windows', 'artifacts': ['app/*.apk']}

    def tearDown(self):
        self.client.close()
        self.agent.close()
        db.DATA_DIR, db.DB_PATH = self.old_data, self.old_db
        self.temp.cleanup()

    def create(self, **changes):
        response = self.client.post(f'/ai/api/tasks/{self.task["id"]}/desktop-jobs', json={**self.payload, **changes})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def claim(self):
        job = self.agent.post('/ai/api/desktop/claim').json()
        self.assertIsNotNone(job)
        return job

    def test_registration_rotation_and_revocation(self):
        new = self.client.post('/ai/api/desktop/register', json={'installation_id': self.identity, 'label': 'renamed'}).json()
        self.assertEqual(new['machine_name'], self.machine)
        self.assertNotEqual(new['machine_token'], self.registration['machine_token'])
        self.assertEqual(self.agent.post('/ai/api/desktop/claim').status_code, 401)
        self.client.post(f'/ai/api/machines/{self.machine}/disable')
        self.assertEqual(self.client.post('/ai/api/desktop/register', json={'installation_id': self.identity, 'label': 'windows'}).status_code, 409)
        anonymous = TestClient(server.app)
        self.assertEqual(anonymous.post('/ai/api/desktop/register', json={'installation_id': 'b' * 32, 'label': 'other'}).status_code, 401)

    def test_inventory_and_offline_waiting(self):
        response = self.agent.post('/ai/api/desktop/tools', json={'markdown': '# Tools\nAndroid SDK available'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/ai/api/tools').json()[0]['machine'], self.machine)
        with db.connect() as conn:
            conn.execute('UPDATE machines SET last_seen=0 WHERE name=?', (self.machine,))
        self.assertEqual(self.create()['waiting_reason'], '等待電腦上線')
        self.assertIsNotNone(self.claim())

    def test_dispatch_idempotency_validation_and_plan_guard(self):
        first = self.create()
        self.assertEqual(self.create()['id'], first['id'])
        self.assertEqual(self.client.post(f'/ai/api/tasks/{self.task["id"]}/desktop-jobs', json={**self.payload, 'instruction': 'different'}).status_code, 409)
        for patch in ({'repository': 'https://evil.test/demo'}, {'commit_sha': 'main'}, {'artifacts': ['../secret']}, {'artifacts': ['C:/private']}, {'machine': 'vps'}):
            self.assertIn(self.client.post(f'/ai/api/tasks/{self.task["id"]}/desktop-jobs', json={**self.payload, **patch}).status_code, (409, 422))
        with db.connect() as conn:
            conn.execute('UPDATE tasks SET plan_only=1 WHERE id=?', (self.task['id'],))
        self.assertEqual(self.client.post(f'/ai/api/tasks/{self.task["id"]}/desktop-jobs', json={**self.payload, 'request_key': 'second'}).status_code, 409)

    def test_single_slot_expiry_and_run_identity(self):
        self.create()
        self.create(request_key='second')
        job = self.claim()
        self.assertIsNone(self.agent.post('/ai/api/desktop/claim').json())
        self.assertIsNone(db.claim(self.machine, 'legacy-agent'))
        with db.connect() as conn:
            conn.execute('UPDATE desktop_jobs SET lease_until=0 WHERE id=?', (job['id'],))
        self.assertIsNone(self.agent.post('/ai/api/desktop/claim').json())
        self.assertEqual(self.agent.get('/ai/api/desktop/jobs').json()[0]['status'], 'needs_recovery')
        base = f'/ai/api/desktop/jobs/{job["id"]}'
        self.assertEqual(self.agent.post(base+'/heartbeat', json={'run_id': '0'*32}).status_code, 409)
        self.assertEqual(self.agent.post(base+'/heartbeat', json={'run_id': job['run_id']}).status_code, 200)
        other = self.client.post('/ai/api/desktop/register', json={'installation_id': 'b'*32, 'label': 'other'}).json()
        second = TestClient(server.app, headers={'Authorization': 'Bearer '+other['machine_token']})
        self.assertEqual(second.get(base).status_code, 404)
        self.assertEqual(second.post(base+'/finish', json={'run_id': job['run_id'], 'status': 'failed'}).status_code, 409)

    def test_artifact_checksum_retry_download_and_finish(self):
        self.create()
        job = self.claim()
        content = b'APK fixture, isolated test only'
        checksum = hashlib.sha256(content).hexdigest()
        base = f'/ai/api/desktop/jobs/{job["id"]}'
        params = {'run_id': job['run_id'], 'sha256': checksum}
        self.assertEqual(self.agent.put(base+'/artifacts/app.apk', params={**params, 'sha256': '0'*64}, content=content).status_code, 400)
        first = self.agent.put(base+'/artifacts/app.apk', params=params, content=content)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(self.agent.put(base+'/artifacts/app.apk', params=params, content=content).json()['id'], first.json()['id'])
        response = self.client.get('/ai/api/desktop/artifacts/'+first.json()['id'])
        self.assertEqual(response.content, content)
        self.assertEqual(TestClient(server.app).get('/ai/api/desktop/artifacts/'+first.json()['id']).status_code, 401)
        result = {'run_id': job['run_id'], 'status': 'completed', 'output': 'Verified APK'}
        self.assertEqual(self.agent.post(base+'/finish', json=result).status_code, 200)
        self.assertEqual(self.agent.post(base+'/finish', json=result).status_code, 200)
        self.assertEqual(self.agent.post(base+'/finish', json={**result, 'output': 'overwrite'}).status_code, 409)
        self.assertEqual(self.agent.put(base+'/artifacts/late.apk', params=params, content=content).status_code, 409)

    def test_cancellation_during_upload_and_late_results(self):
        self.create()
        job = self.claim()
        self.assertEqual(self.client.post(f'/ai/api/tasks/{self.task["id"]}/cancel').status_code, 200)
        self.assertEqual(self.agent.get(f'/ai/api/desktop/jobs/{job["id"]}').json()['status'], 'canceled')
        result = {'run_id': job['run_id'], 'status': 'completed', 'output': 'Late reply'}
        self.assertEqual(self.agent.post(f'/ai/api/desktop/jobs/{job["id"]}/finish', json=result).status_code, 409)

    def test_worker_recovers_upload_without_running_ai(self):
        job = {'id': 'a'*32, 'run_id': 'b'*32}
        worker = desktop_worker.Worker({'root': self.temp.name, 'url': 'https://fixture.invalid', 'machine_name': 'windows', 'machine_token': 'test-only'})
        worker.journal(job, {'phase': 'upload_pending', 'result': {'status': 'completed', 'output': 'APK'}, 'files': []})
        with mock.patch.object(worker, 'deliver') as deliver, mock.patch.object(worker, 'command') as command:
            worker.recover(job)
        deliver.assert_called_once()
        command.assert_not_called()
        worker.client.close()

    def test_missing_journal_does_not_repeat_side_effects(self):
        worker = desktop_worker.Worker({'root': self.temp.name, 'url': 'https://fixture.invalid', 'machine_name': 'windows', 'machine_token': 'test-only'})
        job = {'id': 'a'*32, 'run_id': 'b'*32}
        with mock.patch.object(worker, 'api') as api, mock.patch.object(worker, 'command') as command:
            worker.recover(job)
        self.assertEqual(api.call_args.args[2]['status'], 'failed')
        command.assert_not_called()
        worker.client.close()

    def test_generated_inventory_preserves_notes_and_does_not_capture_diagnostics(self):
        root = Path(self.temp.name) / 'tools'
        root.mkdir()
        (root/'TOOLS.notes.md').write_text('Custom tool usage', encoding='utf-8')
        with mock.patch('tool_inventory.shutil.which', return_value='/fixture/git'), mock.patch('tool_inventory.subprocess.run', return_value=mock.Mock(returncode=0, stdout='version 2.4.1 token=DO_NOT_PUBLISH', stderr='')):
            markdown = tool_inventory.generate(root)
        self.assertIn('Custom tool usage', markdown)
        self.assertIn('2.4.1', markdown)
        self.assertNotIn('DO_NOT_PUBLISH', markdown)
        self.assertEqual((root/'TOOLS.notes.md').read_text(), 'Custom tool usage')

    def test_expected_artifact_and_parent_delivery_guards(self):
        self.create()
        job = self.claim()
        base = f'/ai/api/desktop/jobs/{job["id"]}'
        self.assertEqual(self.agent.post(base+'/finish', json={'run_id': job['run_id'], 'status': 'completed'}).status_code, 409)
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='running',lease_owner='test-runner' WHERE id=?", (self.task['id'],))
        with self.assertRaisesRegex(ValueError, '本機步驟尚未完成'):
            db.finish(self.task['id'], 'test-runner', 'delivered', 'Premature result')

    def test_worker_source_build_upload_complete_integration(self):
        self.create()
        job = self.claim()
        worker = desktop_worker.Worker({'root': str(Path(self.temp.name)/'computer'), 'url': 'http://testserver',
                                        'machine_name': self.machine, 'machine_token': self.registration['machine_token']})
        worker.client.close()
        worker.client = self.agent
        def command(job, args, cwd, input_text=None):
            if args[:2] == ['git', 'clone']:
                Path(args[-1]).mkdir(parents=True)
            if args[:2] == ['git', 'rev-parse']:
                return 'f'*40+'\n'
            if input_text is not None:
                target = Path(cwd)/'app'
                target.mkdir()
                (target/'alarm.apk').write_bytes(b'isolated APK fixture')
                return json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Built and verified'}})
            return ''
        with mock.patch.object(worker, 'command', side_effect=command):
            worker.perform(job)
        result = self.client.get(f'/ai/api/tasks/{self.task["id"]}/desktop-jobs').json()[0]
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['artifacts'][0]['filename'], 'alarm.apk')
        self.assertEqual(self.client.get('/ai/api/desktop/artifacts/'+result['artifacts'][0]['id']).content, b'isolated APK fixture')
        self.assertEqual(json.loads(worker.journal_path(job).read_text())['phase'], 'done')


    def test_chunk_upload_retries_offsets_checksum_and_cancellation(self):
        self.create()
        job = self.claim()
        base = f'/ai/api/desktop/jobs/{job["id"]}/artifacts/alarm.apk'
        content = b'first-part-second-part'
        checksum = hashlib.sha256(content).hexdigest()
        params = {'run_id': job['run_id'], 'sha256': checksum, 'total': len(content), 'offset': 0}
        chunk = content[:10]
        first = self.agent.put(base, params=params, content=chunk)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()['received'], 10)
        self.assertEqual(self.agent.put(base, params=params, content=chunk).json()['received'], 10)
        self.assertEqual(self.agent.put(base, params=params, content=b'conflicting').status_code, 409)
        self.assertEqual(self.agent.put(base, params={**params,'offset':11}, content=content[11:]).status_code, 409)
        last = self.agent.put(base, params={**params,'offset':10}, content=content[10:])
        self.assertEqual(last.status_code, 200, last.text)
        self.assertEqual(self.client.get('/ai/api/desktop/artifacts/'+last.json()['id']).content, content)
        self.client.post(f'/ai/api/tasks/{self.task["id"]}/cancel')
        self.assertEqual(self.agent.put(base, params=params, content=chunk).status_code, 409)

    def test_legacy_task_and_step_share_slot(self):
        legacy = db.create_task('Legacy', 'Inspect', self.machine, 'codex', self.temp.name, backup=False)
        self.assertIsNotNone(db.claim(self.machine, 'legacy'))
        self.create()
        self.assertIsNone(self.agent.post('/ai/api/desktop/claim').json())
        db.finish(legacy['id'], 'legacy', 'delivered')
        self.assertIsNotNone(self.claim())

    def test_windows_npm_shim_uses_node_without_shell(self):
        import cli_paths
        root = Path(self.temp.name)
        entry = root/'node_modules'/'@openai'/'codex'/'bin'/'codex.js'
        entry.parent.mkdir(parents=True)
        entry.write_text('fixture')
        shim = str(root/'codex.cmd')
        with mock.patch('cli_paths.os.name', 'nt'), mock.patch('cli_paths.shutil.which', side_effect=lambda name: shim if name=='codex' else 'node.exe'):
            # pathlib uses os.name at construction; pin the host Path class for the fixture.
            with mock.patch('cli_paths.Path', type(root)):
                command = cli_paths.resolve(['codex','exec','-C','folder & name','-'])
        self.assertEqual(command, ['node.exe',str(entry),'exec','-C','folder & name','-'])

    def test_mobile_release_and_apk_download_requires_owner_auth(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('publish_mobile', Path(__file__).resolve().parents[1] / 'deploy' / 'publish-mobile.py')
        publish_mobile = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(publish_mobile)

        unauth = TestClient(server.app)
        self.assertEqual(unauth.get('/ai/api/mobile/release').status_code, 401)
        self.assertEqual(unauth.get('/ai/api/mobile/apk').status_code, 401)

        self.assertEqual(self.client.get('/ai/api/mobile/release').json(), {'available': False})
        self.assertEqual(self.client.get('/ai/api/mobile/apk').status_code, 503)

        apk_path = Path(self.temp.name) / 'test.apk'
        apk_bytes = b'PK\x03\x04fake-apk-payload'
        apk_path.write_bytes(apk_bytes)
        commit = 'a' * 40
        meta = publish_mobile.publish(apk_path, commit, '1.2.0')
        self.assertEqual(meta['commit'], commit)
        self.assertEqual(meta['version_name'], '1.2.0')

        rel = self.client.get('/ai/api/mobile/release').json()
        self.assertTrue(rel['available'])
        self.assertEqual(rel['sha256'], hashlib.sha256(apk_bytes).hexdigest())

        dl = self.client.get('/ai/api/mobile/apk')
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.content, apk_bytes)
        self.assertEqual(dl.headers['X-App-Commit'], commit)
        self.assertEqual(dl.headers['X-Checksum-SHA256'], meta['sha256'])


if __name__ == '__main__':
    unittest.main()
