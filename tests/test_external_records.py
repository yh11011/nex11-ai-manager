import hashlib
import asyncio
import json
import os
from pathlib import Path
import tempfile
import sqlite3
import unittest
import threading
import httpx
from unittest import mock
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault('AI_MANAGER_DATA', tempfile.mkdtemp(prefix='external-record-tests-'))
os.environ.setdefault('JWT_SECRET_KEY', 'test-only-secret')
from fastapi.testclient import TestClient
from jose import jwt
import db
import server
import work_records as local
import external_records


def metadata():
    return dict(title='tmux 外部工作', cwd='/tmp/example', tool='codex', conversation_id=str(uuid4()),
                session='h-codex', window='0', pane='%1', launch_command='codex resume')


def entry(seq=1, **kwargs):
    return dict(dict(seq=seq, message_id='message'+str(seq), kind='user', part=0, final=True,
                     text='完整提示詞', at='2026-10-06T12:00:00Z', state=None), **kwargs)


class ExternalRecordTests(unittest.TestCase):
    def test_boundary_authentication_does_not_query_on_event_loop(self):
        original = db.one

        async def run():
            loop_thread = threading.get_ident()

            def checked_read(*args, **kwargs):
                self.assertNotEqual(threading.get_ident(), loop_thread)
                return original(*args, **kwargs)

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                    base_url='http://testserver', headers={'Authorization': 'Bearer test-owner-token'}) as client:
                with mock.patch.object(db, 'one', side_effect=checked_read):
                    result = await client.put(self.path, json=self.meta)
                    self.assertEqual(result.status_code, 200, result.text)
                    for kind in ('tasks', 'projects'):
                        result = await client.post(f'/ai/api/{kind}/{self.id}/resume')
                        self.assertEqual(result.status_code, 409, result.text)
        asyncio.run(run())

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for name, value in [('DATA_DIR', root/'db'), ('DB_PATH', root/'db/tasks.sqlite3')]:
            patch = mock.patch.object(db, name, value)
            patch.start(); self.addCleanup(patch.stop)
        db.init()
        self.client = TestClient(server.app)
        self.client.headers['Authorization'] = 'Bearer test-owner-token'
        with db.connect() as conn:
            conn.execute('INSERT INTO cli_tokens(token_hash,created_at) VALUES(?,?)',
                         (server.digest('test-owner-token'), 1))
        self.id = 'ext-' + uuid4().hex
        self.path = '/ai/api/external-records/' + self.id
        self.meta = metadata()
        self.root = root/'spool'
        self.sessions = root/'sessions'
        patch = mock.patch.object(local, 'SESSIONS', self.sessions)
        patch.start();self.addCleanup(patch.stop)

    def create(self):
        response = self.client.put(self.path, json=self.meta)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def post(self, entries):
        return self.client.post(self.path+'/entries', json={'entries': entries})

    def init_local(self):
        return local.init_record(self.meta, self.root, self.id)

    def transport(self, base, token, method, path, body=None):
        if body is not None:
            self.assertLessEqual(len(local.encode(body).encode()), external_records.WIRE_BUDGET)
        response = self.client.request(method, path, content=local.encode(body) if body is not None else None, headers={'Content-Type':'application/json'})
        if response.status_code != 200:
            raise ValueError(response.text)
        return response.json()

    def test_auth_csrf_owner_and_revocation(self):
        self.create()
        outsider = TestClient(server.app)
        for path in ['/ai/api/external-records', self.path, self.path+'/entries']:
            self.assertEqual(outsider.get(path).status_code, 401)
        self.assertEqual(outsider.put(self.path, json=self.meta).status_code, 401)
        self.assertEqual(outsider.post(self.path+'/entries', json={'entries':[entry()]}).status_code, 401)
        outsider.cookies.set('ai_session', jwt.encode({'sub':'2','username':'yh'}, server.JWT_SECRET, algorithm='HS256'))
        self.assertEqual(outsider.get(self.path).status_code, 401)
        outsider.cookies.set('ai_session', jwt.encode({'sub':str(server.OWNER_ID),'username':'yh'}, server.JWT_SECRET, algorithm='HS256'))
        for origin in [None, 'null', 'https://evil.invalid']:
            headers = {'origin':origin} if origin else {}
            self.assertEqual(outsider.post(self.path+'/entries',json={'entries':[entry()]},headers=headers).status_code,403)
        self.assertEqual(outsider.post(self.path+'/entries',json={'entries':[entry()]},headers={'origin':'http://testserver'}).status_code,200)
        self.assertEqual(outsider.post(self.path+'/entries',json={'entries':[entry()]},headers={'origin':'http://testserver','sec-fetch-site':'cross-site'}).status_code,403)
        with db.connect() as conn:
            conn.execute('UPDATE cli_tokens SET revoked=1')
            conn.execute('INSERT INTO machines(name,token_hash) VALUES(?,?)', ('external-machine',server.digest('machine-only')))
        self.assertEqual(self.client.get(self.path).status_code,401)
        self.client.headers['Authorization']='Bearer machine-only'
        self.assertEqual(self.client.get(self.path).status_code,401)

    def test_private_owner_scope(self):
        db.create_external_record(self.id, 'other', self.meta)
        self.assertEqual(self.client.get(self.path).status_code,404)
        self.assertEqual(self.client.get(self.path+'/entries').status_code,404)
        self.assertEqual(self.client.get('/ai/api/external-records').json()['records'],[])
        self.assertEqual(self.client.put(self.path,json=self.meta).status_code,409)
        self.assertEqual(self.post([entry()]).status_code,404)

    def test_idempotency_conflicts_gaps_atomic_rollback(self):
        original = self.create()
        self.assertEqual(self.create(),original)
        self.assertEqual(self.client.put(self.path,json=dict(self.meta,title='changed')).status_code,409)
        self.assertEqual(self.post([entry()]).status_code,200)
        self.assertEqual(self.post([entry()]).json()['last_seq'],1)
        self.assertEqual(self.post([entry(text='changed')]).status_code,409)
        self.assertEqual(self.post([entry(2),entry(4)]).status_code,409)
        self.assertEqual(self.client.get(self.path).json()['last_seq'],1)
        self.assertEqual(self.post([entry(2,kind='status',state='completed')]).json()['state'],'completed')
        self.assertEqual(self.post([entry()]).json()['state'],'completed')
        self.assertEqual(self.client.get(self.path+'/entries?after=1&limit=1').json()['next_after'],2)

    def test_validation_limits_and_secrets(self):
        self.create()
        for change in [dict(text='x'*16385),dict(state='completed'),dict(at='2026-99-06T12:00:00Z'),dict(extra='x'),dict(kind='execute'),dict(seq=True),dict(text='sk-proj-'+'a'*25)]:
            self.assertEqual(self.post([entry(**change)]).status_code,422,change)
        rejected = self.post([entry(text='sk-proj-'+'z'*30)])
        self.assertNotIn('z'*30, rejected.text)
        self.assertEqual(self.post([entry()]*65).status_code,422)
        self.assertEqual(self.client.post(self.path+'/entries',content=b' '* (external_records.MAX_BODY+1)).status_code,413)
        for change in [dict(session='x; touch /tmp/bad'),dict(pane='../../auth.json'),dict(owner_id='2'),dict(cwd='relative'),dict(tool='shell'),dict(title=' '),dict(conversation_id='../auth.json')]:
            self.assertEqual(self.client.put('/ai/api/external-records/ext-'+uuid4().hex,json=dict(self.meta,**change)).status_code,422)
        self.assertEqual(self.client.get('/ai/api/external-records/invalid').status_code,422)
        self.assertEqual(self.client.get(self.path+'/entries?limit=65').status_code,422)

    def test_integrity_conflict_has_safe_4xx(self):
        self.create()
        with mock.patch('db.append_external_entries',side_effect=sqlite3.IntegrityError('private SQL details')):
            response=self.post([entry()])
        self.assertEqual(response.status_code,409)
        self.assertNotIn('private SQL',response.text)

    def test_continuation_rules_and_split_secret(self):
        self.create()
        self.assertEqual(self.post([entry(final=False)]).status_code,200)
        self.assertEqual(self.post([entry(2)]).status_code,409)
        self.assertEqual(self.post([entry(2,message_id='message1',part=2)]).status_code,409)
        self.assertEqual(self.post([entry(2,message_id='message1',part=1,kind='assistant')]).status_code,409)
        self.assertEqual(self.post([entry(2,message_id='message1',part=1)]).status_code,200)
        self.assertEqual(self.post([entry(3,message_id='message1')]).status_code,409)
        self.assertEqual(self.post([entry(3,text='sk-proj-',final=False)]).status_code,200)
        self.assertEqual(self.post([entry(4,message_id='message3',part=1,text='a'*25)]).status_code,409)

    def test_secret_split_across_three_batches(self):
        self.create()
        self.assertEqual(self.post([entry(text='sk-',final=False)]).status_code,200)
        self.assertEqual(self.post([entry(2,message_id='message1',part=1,text='proj-',final=False)]).status_code,200)
        self.assertEqual(self.post([entry(3,message_id='message1',part=2,text='a'*25)]).status_code,409)
        self.assertEqual(self.client.get(self.path).json()['last_seq'],2)

    def test_wire_budget_worst_case_unicode_and_json_escaping(self):
        self.init_local()
        original=('🚀'*16384 + '\x01'*16384 + '繁體中文'*16384)*3
        local.add_entry(self.id,'assistant',original,self.root)
        sizes=[]
        def proxy(base,token,method,path,body=None):
            if body is not None:
                size=len(local.encode(body).encode('utf-8'))
                self.assertLessEqual(size,120*1024)
                self.assertLess(size,128*1024)
                sizes.append(size)
            return self.transport(base,token,method,path,body)
        local.sync(self.id,'https://example.test',self.root,'test',proxy)
        self.assertGreater(len(sizes),3)
        values=db.many('SELECT payload FROM external_work_entries ORDER BY seq')
        self.assertEqual(''.join(json.loads(row['payload'])['text'] for row in values),original)

    def test_upload_batch_exact_byte_boundary(self):
        entries = [entry(1, text='繁體🚀\n"\\'), entry(2, text='\x01' * 20), entry(3)]
        rows = [(local.encode(value),) for value in entries]
        boundary = len(local.encode({'entries': entries[:2]}).encode())
        with mock.patch.object(external_records, 'WIRE_BUDGET', boundary):
            self.assertEqual(local.upload_batch(rows), entries[:2])
        with mock.patch.object(external_records, 'WIRE_BUDGET', boundary - 1):
            self.assertEqual(local.upload_batch(rows), entries[:1])
        first_size = len(local.encode({'entries': entries[:1]}).encode())
        with mock.patch.object(external_records, 'WIRE_BUDGET', first_size - 1):
            with self.assertRaisesRegex(ValueError, 'wire budget'):
                local.upload_batch(rows)

    def test_concurrent_identical_retries(self):
        self.create()
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: db.append_external_entries(self.id,server.OWNER_ID,[entry()]), range(8)))
        self.assertTrue(all(row['last_seq']==1 for row in results))
        self.assertEqual(len(db.many('SELECT * FROM external_work_entries')),1)

    def test_no_execution_side_effects_and_action_rejection(self):
        with mock.patch('workflows.create_project',side_effect=AssertionError('execution')), mock.patch('db.create_task',side_effect=AssertionError('execution')):
            self.create(); self.assertEqual(self.post([entry()]).status_code,200)
            for path in [f'/projects/{self.id}/publish',f'/projects/{self.id}/coordinate',f'/tasks/{self.id}/commands',f'/tasks/{self.id}/resume',f'/tasks/{self.id}/dispatch']:
                self.assertEqual(self.client.post('/ai/api'+path,json={}).status_code,409)
        for table in ['tasks','projects','desktop_jobs','conversations']:
            self.assertEqual(db.one(f'SELECT COUNT(*) AS n FROM {table}')['n'],0)
        self.assertIsNone(db.claim('vps', 'isolated-test'))
        # MCP/direct workflow calls also reject before preset/model/dispatch work.
        with self.assertRaisesRegex(ValueError, 'cannot be published'):
            server.workflows.publish_project(self.id, 'vps', '/tmp/example', '', '')
        with self.assertRaisesRegex(ValueError, 'cannot be coordinated'):
            server.workflows.coordinate(self.id, 'test', 0, {'action':'dispatch'}, 'owner')
        self.assertEqual(self.client.get('/ai/api/tasks/'+self.id).status_code,404)
        self.assertEqual(self.client.get('/ai/api/projects/'+self.id).status_code,404)

    def test_local_default_no_network_manual_idempotency(self):
        with mock.patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('network')):
            self.assertFalse(self.init_local()['synchronized'])
            self.init_local()
            local.add_entry(self.id,'user','文字'*50000,self.root,message_id='manual-one')
            local.add_entry(self.id,'user','文字'*50000,self.root,message_id='manual-one')
            self.assertEqual(local.inspect(self.id,self.root)['last_seq'],7)
            with self.assertRaises(ValueError):
                local.add_entry(self.id,'user','different',self.root,message_id='manual-one')
            with mock.patch.dict(os.environ,{'AI_MANAGER_RECORDS_TOKEN':''}):
                with self.assertRaises(ValueError):local.sync(self.id,'https://example.test',self.root)
            self.assertFalse(local.inspect(self.id,self.root)['synchronized'])
        self.assertEqual((self.root/(self.id+'.sqlite3')).stat().st_mode & 0o777,0o600)

    def test_long_text_sync_resume_after_ambiguous_response(self):
        self.init_local()
        prompt='使用者完整提示\n'*12000
        answer='助手完整回覆🚀\n'*160000
        local.add_entry(self.id,'user',prompt,self.root)
        local.add_entry(self.id,'assistant',answer,self.root)
        calls=[]
        def lost(base, token, method, path, body=None):
            result=self.transport(base,token,method,path,body)
            if method=='POST':
                calls.append(body['entries'][0]['seq'])
                raise TimeoutError('response lost after commit')
            return result
        with self.assertRaises(TimeoutError):local.sync(self.id,'https://example.test',self.root,'test',lost)
        received=self.client.get(self.path).json()['last_seq']
        self.assertGreater(received,0)
        self.assertFalse(local.inspect(self.id,self.root)['synchronized'])
        def continued(base,token,method,path,body=None):
            if method=='POST':calls.append(body['entries'][0]['seq'])
            return self.transport(base,token,method,path,body)
        result=local.sync(self.id,'https://example.test',self.root,'test',continued)
        self.assertTrue(result['synchronized']);self.assertEqual(calls[1],received+1)
        local.sync(self.id,'https://example.test',self.root,'test',self.transport)
        all_entries=[]; after=0
        while True:
            page=self.client.get(self.path+f'/entries?after={after}').json()
            all_entries+=page['entries'];after=page['next_after']
            if not page['has_more']:break
        self.assertEqual(''.join(e['text'] for e in all_entries if e['kind']=='user'),prompt)
        self.assertEqual(''.join(e['text'] for e in all_entries if e['kind']=='assistant'),answer)
        self.assertEqual(db.one('SELECT COUNT(*) n FROM external_work_records')['n'],1)
        local.add_entry(self.id,'status','使用者確認完成',self.root,state='completed')
        self.assertFalse(local.inspect(self.id,self.root)['synchronized'])

    def write_source(self, rows=None, extra=b''):
        relative='2026/10/06/rollout-2026-10-06T12-00-00-'+self.meta['conversation_id']+'.jsonl'
        path=self.sessions/relative;path.parent.mkdir(parents=True,exist_ok=True)
        header={'type':'session_meta','payload':{'id':self.meta['conversation_id'],'cwd':self.meta['cwd'],'cli_version':'0.160.1'}}
        records=[header]+(rows or [])
        path.write_bytes(b''.join((json.dumps(row,ensure_ascii=False)+'\n').encode() for row in records)+extra)
        return relative,path

    def message(self, role='user', text='完整文字', **kw):
        return dict(type='response_item',timestamp='2026-10-06T12:00:00Z',payload=dict(type='message',role=role,content=[dict(type='input_text' if role=='user' else 'output_text',text=text)],**kw))

    def event(self, kind):
        return dict(type='event_msg',timestamp='2026-10-06T12:00:01Z',payload=dict(type=kind))

    def test_collector_format_partial_line_and_states(self):
        self.init_local()
        final=self.message('assistant','完整回覆'*30000)
        encoded=(json.dumps(final,ensure_ascii=False)+'\n').encode()
        relative,path=self.write_source([self.event('task_started'),self.message(text='完整提示詞'*20000),self.message('developer','不收集'),dict(type='response_item',timestamp='2026-10-06T12:00:00Z',payload={'type':'custom_tool_call_output','output':'不收集密鑰'})], encoded[:100])
        local.collect(self.id,relative,self.root)
        count=local.inspect(self.id,self.root)['last_seq']
        local.collect(self.id,relative,self.root)
        self.assertEqual(local.inspect(self.id,self.root)['last_seq'],count)
        with path.open('ab') as stream:stream.write(encoded[100:]+(json.dumps(self.event('task_complete'))+'\n').encode())
        local.collect(self.id,relative,self.root)
        local.sync(self.id,'https://example.test',self.root,'test',self.transport)
        self.assertEqual(self.client.get(self.path).json()['state'],'waiting_input')
        values=[json.loads(row['payload']) for row in db.many('SELECT payload FROM external_work_entries ORDER BY seq')]
        self.assertEqual(''.join(x['text'] for x in values if x['kind']=='assistant'),'完整回覆'*30000)
        self.assertNotIn('不收集',json.dumps(values,ensure_ascii=False))
        self.assertEqual(''.join(x['text'] for x in values if x['kind']=='user'),'完整提示詞'*20000)

    def test_collector_rejects_paths_versions_identity_changes(self):
        self.init_local()
        relative,path=self.write_source([self.message()])
        for source in ['../../auth.json','auth.json',str(path)]:
            with self.assertRaises(ValueError):local.collect(self.id,source,self.root)
        local.collect(self.id,relative,self.root)
        content=path.read_bytes();path.write_bytes(content.replace('完整文字'.encode(),'來源變更'.encode()))
        with self.assertRaises(ValueError):local.collect(self.id,relative,self.root)
        path.unlink();path.symlink_to('/etc/passwd')
        with self.assertRaises(OSError):local.collect(self.id,relative,self.root)
        path.unlink();path.write_bytes(content.replace(b'0.160.1',b'0.159.1'))
        with self.assertRaises(ValueError):local.collect(self.id,relative,self.root)
        path.write_bytes(content.replace(self.meta['conversation_id'].encode(),str(uuid4()).encode()))
        with self.assertRaises(ValueError):local.collect(self.id,relative,self.root)

    def test_collector_rejects_hardlinks_and_directory_symlinks(self):
        self.init_local()
        relative,path=self.write_source([self.message()])
        outside=Path(self.temp.name)/'outside.jsonl'
        os.link(path,outside)
        with self.assertRaisesRegex(ValueError,'hard links'):
            local.collect(self.id,relative,self.root)
        outside.unlink()
        parent=path.parent
        moved=parent.with_name('original')
        parent.rename(moved)
        parent.symlink_to(moved,target_is_directory=True)
        with self.assertRaises(OSError):local.collect(self.id,relative,self.root)

    def test_collector_secret_or_nontext_rolls_back_offset(self):
        self.init_local()
        relative,path=self.write_source([self.message(),self.message(text='sk-proj-'+'a'*30)])
        with self.assertRaises(ValueError):local.collect(self.id,relative,self.root)
        self.assertEqual(local.inspect(self.id,self.root)['last_seq'],0)
        self.assertIsNone(local.inspect(self.id,self.root)['source'])
        row=self.message();row['payload']['content'].append({'type':'input_image','image_url':'private'})
        self.write_source([row])
        with self.assertRaises(ValueError):local.collect(self.id,relative,self.root)
        self.assertEqual(local.inspect(self.id,self.root)['last_seq'],0)

    def test_sync_destination_and_prefix_safety(self):
        self.init_local();local.add_entry(self.id,'user','local',self.root)
        for origin in ['http://example.test','https://user:pass@example.test','https://example.test/path','https://example.test?x=1']:
            with self.assertRaises(ValueError):local.sync(self.id,origin,self.root,'test',self.transport)
        local.sync(self.id,'https://example.test',self.root,'test',self.transport)
        with self.assertRaises(ValueError):local.sync(self.id,'https://other.test',self.root,'test',self.transport)
        with local.spool(self.id,self.root) as conn:
            conn.execute('UPDATE entries SET payload=? WHERE seq=1',(local.encode(entry(text='diverged')),))
        with self.assertRaises(ValueError):local.sync(self.id,'https://example.test',self.root,'test',self.transport)
        with self.assertRaises(ValueError):local.NoRedirect().redirect_request(None,None,302,'',{},'https://other.test')

    def test_list_pagination_and_safe_plaintext(self):
        self.meta['title']='<img src=x onerror=alert(1)>'
        self.meta['launch_command']='codex; $(touch /tmp/should-not-run)'
        self.create()
        second='ext-'+uuid4().hex
        db.create_external_record(second,server.OWNER_ID,self.meta)
        page=self.client.get('/ai/api/external-records?limit=1').json()
        self.assertEqual(page['next_offset'],1)
        self.assertEqual(len(self.client.get('/ai/api/external-records?offset=1&limit=1').json()['records']),1)
        self.assertEqual(self.client.get(self.path).json()['metadata'],self.meta)
        self.assertEqual(self.client.get(self.path).json()['attach_command'],'tmux attach-session -t =h-codex')


if __name__ == '__main__':
    unittest.main()
