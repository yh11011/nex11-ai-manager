"""Isolated workbench dispatch, handoff, stopping and delivery regressions."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ['AI_MANAGER_DATA'] = tempfile.mkdtemp(prefix='aim-workbench-test-')
os.environ['JWT_SECRET_KEY'] = 'test-only-secret'
import db
import conversations
import model_capabilities
import runner
import server
import workbench
import workflows


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.tmp.name) / 'data'
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.p = workbench.create('工作台', 'Build the requested feature', 'Verify actual results', self.tmp.name)
        self.id = self.p['id']
        self.coordinator = self.p['workbench']['coordinator_task_id']
        self.counter = 0
        patch = mock.patch.object(model_capabilities, 'validate_selection')
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old
        self.tmp.cleanup()

    def decision(self, action='dispatch', **kw):
        self.counter += 1
        body = {'action': action, 'operation_key': str(self.counter),
                'expected_version': workflows.project(self.id)['version'], 'note': 'Verified evidence', **kw}
        if action in ('dispatch', 'retry'):
            body = {'stage': 'execute', 'provider': 'codex', 'model': 'verified', 'effort': 'medium',
                    'difficulty': 'simple', 'reason': 'Small bounded change', 'instruction': 'Make and test the change', **body}
        return workbench.decide(self.coordinator, body)

    def finish(self, output='Verified result', status='delivered'):
        stage = workflows.project(self.id)['stages'][-1]
        with db.connect() as c:
            c.execute('UPDATE tasks SET status=?,output=? WHERE id=?', (status, output, stage['task_id']))
        db.collect_coordinated_results()
        return stage['task_id']

    def test_simple_work_does_not_force_second_ai_and_notification_is_idempotent(self):
        result = self.decision()
        task = db.one('SELECT * FROM tasks WHERE id=?', (result['task_id'],))
        self.assertEqual(task['cwd'], self.tmp.name)
        self.assertNotEqual(task['cwd'], db.one('SELECT cwd FROM tasks WHERE id=?', (self.coordinator,))['cwd'])
        self.assertIsNotNone(db.one('SELECT * FROM conversations WHERE task_id=?', (task['id'],)))
        self.finish()
        workbench.tick()
        workbench.tick()
        notes = db.many("SELECT * FROM conversation_messages WHERE task_id=? AND client_id LIKE 'workbench:%'", (self.coordinator,))
        self.assertEqual(len(notes), 1)
        self.assertFalse(self.decision('complete')['human_approved'])
        self.assertEqual(len(workflows.project(self.id)['stages']), 1)
        with self.assertRaisesRegex(ValueError, 'stopped or completed'):
            conversations.enqueue(self.coordinator, 'more work', 'new')

    def test_complex_work_needs_plan_and_review(self):
        with self.assertRaisesRegex(ValueError, 'simple bounded'):
            self.decision(difficulty='complex')
        self.decision(stage='plan', difficulty='complex')
        self.finish('Plan with acceptance checks')
        self.decision('accept_plan')
        self.decision(difficulty='complex')
        self.finish()
        with self.assertRaisesRegex(ValueError, 'Only verified simple'):
            self.decision('complete')
        self.decision(stage='review', provider='agy', difficulty='complex')
        for index in range(2):
            self.finish('{"pass":false,"issues":["fix behavior"]}')
            self.decision(stage='fix', difficulty='complex')
            self.finish('Fixed and tested')
            self.decision(stage='review', difficulty='complex')
        self.finish('{"pass":false,"issues":["still wrong"]}')
        with self.assertRaisesRegex(ValueError, 'correction limit'):
            self.decision(stage='fix', difficulty='complex')

    def test_stop_blocks_dispatch_and_resume_does_not_restart_stage(self):
        stage = self.decision(provider='agy')
        workbench.control(self.id, 'stop')
        self.assertEqual(db.one('SELECT status FROM tasks WHERE id=?', (stage['task_id'],))['status'], 'canceled')
        with self.assertRaisesRegex(ValueError, 'stopped'):
            self.decision()
        with self.assertRaisesRegex(ValueError, 'stopped'):
            db.workbench_input(stage['task_id'], 'Do more', 'stop-message')
        db.collect_coordinated_results()
        workbench.control(self.id, 'resume')
        workbench.tick()
        self.assertEqual(len(workflows.project(self.id)['stages']), 1)
        self.assertEqual(db.one('SELECT status FROM tasks WHERE id=?', (stage['task_id'],))['status'], 'canceled')

    def test_stop_cancels_queued_interactive_stage(self):
        stage = self.decision()
        workbench.control(self.id, 'stop')
        self.assertEqual(conversations.row(stage['task_id'])['state'], 'closing')
        self.assertEqual(db.one('SELECT status FROM tasks WHERE id=?', (stage['task_id'],))['status'], 'canceled')
        controller = conversations.Controller(self.coordinator)
        controller.rpc = mock.Mock()
        controller.dispatch()
        controller.rpc.call.assert_not_called()

    def test_stopping_workbench_pauses_native_goal_continuation(self):
        controller = conversations.Controller(self.coordinator)
        controller.task['thread_codex'] = 'native-thread'
        controller.rpc = mock.Mock()
        controller.rpc.call.return_value = {'goal': {'status': 'paused', 'objective': 'Work'}}
        conversations.set_state(self.coordinator, state='open', runtime_state='running', turn_id='turn',
                                goal_json=json.dumps({'status': 'active', 'objective': 'Work'}))
        workbench.control(self.id, 'stop')
        controller.dispatch()
        controller.rpc.call.assert_called_once_with('thread/goal/set', {'threadId': 'native-thread', 'status': 'paused'})
        self.assertEqual(json.loads(conversations.row(self.coordinator)['goal_json'])['status'], 'paused')

    def test_completed_workbench_allows_coordinator_final_summary(self):
        self.decision()
        self.finish()
        self.decision('complete')
        controller = conversations.Controller(self.coordinator)
        controller.rpc = mock.Mock()
        conversations.set_state(self.coordinator, state='open', runtime_state='running', turn_id='summary')
        controller.dispatch()
        self.assertEqual(conversations.row(self.coordinator)['runtime_state'], 'running')
        controller.rpc.call.assert_not_called()

    def test_handoff_rejects_old_stage_input_and_preserves_user_intervention(self):
        stage = self.decision()
        conversations.enqueue(stage['task_id'], 'Also check edge case', 'user-1')
        self.assertEqual(workflows.project(self.id)['decisions'][-1]['note'], 'Also check edge case')
        self.finish()
        with self.assertRaisesRegex(ValueError, 'handed off'):
            conversations.enqueue(stage['task_id'], 'Too late', 'user-2')

    def test_uncertain_input_blocks_success_and_is_not_retried(self):
        stage = self.decision(provider='agy')
        a = db.workbench_input(stage['task_id'], 'Extra requirement', 'input-1')
        self.assertEqual(a, db.workbench_input(stage['task_id'], 'Extra requirement', 'input-1'))
        with self.assertRaisesRegex(ValueError, 'different text'):
            db.workbench_input(stage['task_id'], 'Changed', 'input-1')
        self.assertEqual(len(db.take_workbench_inputs(stage['task_id'])), 1)
        db.settle_workbench_inputs(stage['task_id'], 'uncertain')
        self.assertEqual(db.take_workbench_inputs(stage['task_id']), [])
        self.finish()
        self.assertEqual(workflows.project(self.id)['status'], 'needs_attention')
        self.assertEqual(workflows.project(self.id)['stages'][-1]['state'], 'failed')

    def test_unassigned_actor_cannot_dispatch_and_attention_does_not_loop(self):
        with self.assertRaisesRegex(ValueError, 'assigned workbench coordinator'):
            workbench.decide('f' * 16, {'action': 'attention', 'operation_key': 'bad', 'expected_version': 1, 'note': 'x'})
        with self.assertRaisesRegex(ValueError, 'Send instructions'):
            workflows.coordinate(self.id, 'bad', 1, {'action': 'attention'}, 'user')
        self.decision('attention', note='Need owner information')
        workbench.tick()
        self.assertEqual(db.many("SELECT * FROM conversation_messages WHERE client_id LIKE 'workbench:%'"), [])

    def test_atomic_idempotency_and_version_conflict(self):
        body = {'action': 'dispatch', 'operation_key': 'stable', 'expected_version': 1,
                'stage': 'execute', 'provider': 'agy', 'model': 'verified', 'effort': 'medium',
                'difficulty': 'simple', 'reason': 'Small change', 'instruction': 'Do and verify'}
        first = workbench.decide(self.coordinator, body)
        self.assertEqual(first, workbench.decide(self.coordinator, body))
        with self.assertRaisesRegex(ValueError, 'version changed'):
            workbench.decide(self.coordinator, {**body, 'operation_key': 'different'})
        self.assertEqual(len(workflows.project(self.id)['stages']), 1)

    def test_api_validation_and_legacy_projects_unchanged(self):
        from fastapi.testclient import TestClient
        server.app.dependency_overrides[server.owner] = lambda: 'owner'
        self.addCleanup(server.app.dependency_overrides.clear)
        client = TestClient(server.app)
        self.assertEqual(client.post('/ai/api/workbenches', json={'title': ' ', 'idea': 'x', 'acceptance': 'y', 'cwd': self.tmp.name}).status_code, 400)
        self.assertEqual(client.post('/ai/api/workbenches/'+self.id+'/unknown', json={}).status_code, 409)
        task = client.get('/ai/api/tasks/'+self.coordinator).json()
        self.assertEqual(task['workbench']['project_id'], self.id)
        server.app.dependency_overrides[server.machine_auth] = lambda: 'desktop-reporter'
        response = client.post('/ai/api/desktop/model-capabilities', json={'codex': [
            {'id': 'verified-local', 'name': 'Local', 'efforts': ['low'], 'default_effort': 'low'}]})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(model_capabilities.catalog('desktop-reporter')['available'])
        invalid = client.post('/ai/api/desktop/model-capabilities', json={'codex': [
            {'id': 'bad', 'name': 'Bad', 'efforts': ['invented']}]})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(model_capabilities.catalog('desktop-reporter')['providers'][0]['models'][0]['id'], 'verified-local')
        legacy = workflows.create_project('Legacy', 'Unchanged')
        self.assertEqual(legacy['workflow_mode'], 'legacy')

    def test_acp_answers_are_scoped_to_request_options_and_connection(self):
        stage = self.decision(provider='agy')
        task_id = stage['task_id']
        params = {'sessionId': 'session', 'toolCall': {'title': 'Command'},
                  'options': [{'optionId': 'once', 'name': 'Allow once', 'kind': 'allow_once'}]}
        key = db.save_workbench_request(task_id, 'connection', 'session/request_permission', params)
        with self.assertRaisesRegex(ValueError, 'original permission'):
            db.answer_workbench_request(task_id, key, {'outcome': {'outcome': 'selected', 'optionId': 'all'}})
        answer = {'outcome': {'outcome': 'selected', 'optionId': 'once'}}
        db.answer_workbench_request(task_id, key, answer)
        self.assertIsNone(db.take_workbench_answer(key, 'wrong-connection'))
        self.assertEqual(db.take_workbench_answer(key, 'connection'), answer)
        self.assertIsNone(db.take_workbench_answer(key, 'connection'))
        db.expire_workbench_requests(task_id, 'connection')
        self.assertEqual(db.workbench_requests(task_id)[0]['state'], 'uncertain')
        with self.assertRaisesRegex(ValueError, 'expired'):
            db.answer_workbench_request(task_id, key, answer)

    def test_desktop_capability_catalog_uses_only_recent_reports(self):
        self.assertFalse(model_capabilities.catalog('desktop-test')['available'])
        db.save_model_capabilities('desktop-test', 'codex', [{'id': 'local-model', 'name': 'Local', 'efforts': ['low'], 'default_effort': 'low'}])
        self.assertTrue(model_capabilities.catalog('desktop-test')['available'])
        with db.connect() as conn:
            conn.execute('UPDATE model_capabilities SET checked_at=? WHERE machine=?', (db.now()-86401, 'desktop-test'))
        self.assertFalse(model_capabilities.catalog('desktop-test')['available'])

    def test_terminal_takeover_blocks_web_until_explicit_return(self):
        stage = self.decision(provider='agy')
        task_id = stage['task_id']
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET thread_agy='session' WHERE id=?", (task_id,))
        with self.assertRaisesRegex(ValueError, 'Stop the workbench'):
            db.reserve_workbench_terminal(task_id)
        workbench.control(self.id, 'stop')
        db.reserve_workbench_terminal(task_id)
        self.assertEqual(workflows.project(self.id)['workbench']['state'], 'terminal')
        with self.assertRaisesRegex(ValueError, 'Return terminal'):
            workbench.control(self.id, 'resume')
        with self.assertRaisesRegex(ValueError, 'stopped'):
            db.workbench_input(task_id, 'Cannot race terminal', 'terminal')
        self.assertIsNotNone(db.one('SELECT * FROM workspace_locks WHERE task_id=?', (task_id,)))
        db.return_workbench_terminal(task_id)
        self.assertIsNone(db.one('SELECT * FROM workspace_locks WHERE task_id=?', (task_id,)))
        self.assertEqual(workflows.project(self.id)['decisions'][-1]['action'], 'terminal_return')

    def test_acp_named_options_validate_native_question_shape(self):
        import antigravity
        params = {'mode': 'form', 'requestedSchema': {'type': 'object', 'properties': {
            'q1': {'type': 'string', 'oneOf': [{'const': '1', 'title': 'ALPHA'}, {'const': '2', 'title': 'BETA'}]}}}}
        antigravity.validate_answer('elicitation/create', params, {'action': 'accept', 'content': {'q1': '1'}})
        with self.assertRaisesRegex(ValueError, 'requested fields'):
            antigravity.validate_answer('elicitation/create', params, {'action': 'accept', 'content': {'q1': 'ALPHA'}})

    def test_codex_null_tool_output_accepts_streamed_delta(self):
        task_id = self.coordinator
        db.conversation_item(task_id, 'thread', 'turn', {'id': 'cmd', 'type': 'commandExecution', 'aggregatedOutput': None})
        db.conversation_item(task_id, 'thread', 'turn', {'id': 'cmd', 'type': 'commandExecution'}, delta='output', field='aggregatedOutput')
        item = db.one("SELECT payload FROM conversation_items WHERE task_id=? AND item_id='cmd'", (task_id,))
        self.assertEqual(json.loads(item['payload'])['aggregatedOutput'], 'output')

    def test_queued_interactive_followup_is_not_misclassified_as_failed(self):
        stage = self.decision()
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET status='waiting_input' WHERE id=?", (stage['task_id'],))
        db.finish_workbench_turn(stage['task_id'], True)
        db.collect_coordinated_results()
        self.assertEqual(workflows.project(self.id)['stages'][-1]['state'], 'running')

    def test_agy_keeps_pipe_for_queued_followup_and_records_delivery(self):
        bin_dir = Path(self.tmp.name) / 'bin'
        bin_dir.mkdir()
        script = bin_dir / 'agy'
        script.write_text('''#!/usr/bin/env python3
import sys,json
options=[{'id':key,'currentValue':values[0],'options':[{'value':v} for v in values]} for key,values in [('model',['verified']),('thought_level',['medium']),('mode',['default','plan'])]]
for line in sys.stdin:
 v=json.loads(line);method=v.get('method');params=v.get('params',{});result={}
 if method=='initialize':result={'protocolVersion':1,'agentCapabilities':{'loadSession':True}}
 elif method in ('session/new','session/load'):result={'sessionId':'test-agy','configOptions':options}
 elif method=='session/set_config_option':
  for o in options:
   if o['id']==params['configId']:o['currentValue']=params['value']
  result={'configOptions':options}
 elif method=='session/prompt':
  for kind,content in [('user_message_chunk','input'),('agent_message_chunk','answer')]:
   print(json.dumps({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':'test-agy','update':{'sessionUpdate':kind,'content':{'type':'text','text':content}}}}),flush=True)
  result={'stopReason':'end_turn'}
 if 'id' in v:print(json.dumps({'jsonrpc':'2.0','id':v['id'],'result':result}),flush=True)
''')
        script.chmod(0o755)
        stage = self.decision(provider='agy')
        task_id = stage['task_id']
        db.workbench_input(task_id, 'Follow up', 'follow')
        with db.connect() as c:
            c.execute("UPDATE tasks SET status='running',lease_owner=?,lease_until=? WHERE id=?", ('runner:'+task_id, db.now()+60, task_id))
        with mock.patch.dict(os.environ, {'PATH': str(bin_dir) + os.pathsep + os.environ['PATH']}):
            text, thread = runner.run_ai(task_id, 'agy', 'First question', self.tmp.name)
        self.assertEqual(text, 'answer\n\nanswer')
        self.assertEqual(thread, 'test-agy')
        self.assertEqual(db.one('SELECT state FROM workbench_inputs')['state'], 'resolved')


if __name__ == '__main__':
    unittest.main()
