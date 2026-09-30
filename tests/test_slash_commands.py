import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
import db
import conversations as chat
import slash_commands as commands


class SlashCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.tmp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.task = db.create_task('Follow up', 'Investigate login', 'vps', 'codex', self.tmp.name,
                                   backup=False, interactive=True)
        self.controller = chat.Controller(self.task['id'])
        self.controller.task['thread_codex'] = 'thread-1'
        self.controller.execution_model = 'test-model'
        self.controller.rpc = mock.Mock()
        chat.set_state(self.task['id'], state='open', runtime_state='idle', controller_protocol=3)

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old
        self.tmp.cleanup()

    def test_parser_arguments_unknown_and_regular_slashes(self):
        self.assertEqual(commands.parse('/plan')[1], '')
        self.assertEqual(commands.parse('/plan 重構登入流程')[1], '重構登入流程')
        for text in ('https://example.com/', '檢查 /tmp/repo', '/tmp/repo', '// comment', ' /plan literal', 'code a/b'):
            self.assertIsNone(commands.parse(text), text)
        for text in ('/foo', '/foo argument', '/'):
            with self.assertRaises(HTTPException) as error:
                commands.parse(text)
            self.assertEqual(error.exception.status_code, 400)
            self.assertIn('/plan', error.exception.detail)

    @mock.patch('conversations.start_terminal')
    def test_native_plan_persists_until_default_without_prompt_rules(self, terminal):
        c, task_id = self.controller, self.task['id']
        c.rpc.call.return_value = {'turn': {'id': 'first'}}
        c.dispatch()
        c.finalize({'id': 'first', 'status': 'completed', 'items': [
            {'id': 'first-answer', 'type': 'agentMessage', 'text': 'First result'}]})
        plan = chat.enqueue(task_id, '/plan 重構登入流程', 'plan-1')
        self.assertEqual(chat.enqueue(task_id, '/plan 重構登入流程', 'plan-1'), plan)
        self.assertEqual((plan['command'], plan['plan_only']), ('plan', 1))
        with db.connect() as conn:
            conn.execute('UPDATE tasks SET review=1,backup=1 WHERE id=?', (task_id,))
        c.rpc.call.return_value = {'turn': {'id': 'plan-round'}}
        c.dispatch()
        method, params = c.rpc.call.call_args.args
        self.assertEqual(method, 'turn/start')
        self.assertNotIn('sandboxPolicy', params)
        self.assertEqual(params['collaborationMode']['mode'], 'plan')
        self.assertNotIn('PLAN ONLY', params['input'][0]['text'])
        self.assertNotIn('/plan 重構登入流程', params['input'][0]['text'])
        self.assertEqual(chat.row(task_id)['turn_plan_only'], 1)
        with mock.patch('backup.snapshot') as backup, mock.patch('runner.run_ai') as review:
            c.finalize({'id': 'plan-round', 'status': 'completed', 'items': [
                {'id': 'plan-answer', 'type': 'plan', 'text': 'Planning result'}]})
            backup.assert_not_called()
            review.assert_not_called()
        self.assertEqual(db.one('SELECT output FROM tasks WHERE id=?', (task_id,))['output'], 'Planning result')
        self.assertEqual(chat.row(task_id)['runtime_state'], 'idle')
        chat.enqueue(task_id, 'Now answer a question only', 'ordinary')
        c.rpc.call.return_value = {'turn': {'id': 'next'}}
        c.dispatch()
        params = c.rpc.call.call_args.args[1]
        self.assertEqual(params['collaborationMode']['mode'], 'plan')
        c.finalize({'id': 'next', 'status': 'completed', 'items': []})
        chat.enqueue(task_id, '/default', 'switch-default')
        c.dispatch()
        self.assertEqual(c.rpc.call.call_args.args[0], 'thread/settings/update')
        self.assertEqual(c.rpc.call.call_args.args[1]['collaborationMode']['mode'], 'default')
        self.assertEqual(chat.row(task_id)['turn_plan_only'], 0)

    def test_active_round_plan_waits_and_bare_plan_only_switches_mode(self):
        c, task_id = self.controller, self.task['id']
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        chat.set_state(task_id, runtime_state='running', turn_id='working')
        msg = chat.enqueue(task_id, '/plan', 'bare-plan')
        c.dispatch()
        c.rpc.call.assert_not_called()
        self.assertEqual(db.one('SELECT state FROM conversation_messages WHERE id=?', (msg['id'],))['state'], 'queued')
        chat.set_state(task_id, runtime_state='idle', turn_id=None)
        c.rpc.call.return_value = {'turn': {'id': 'plan'}}
        with mock.patch('conversations.start_terminal'):
            c.dispatch()
        self.assertEqual(c.rpc.call.call_args.args[0], 'thread/settings/update')
        self.assertNotIn('input', c.rpc.call.call_args.args[1])

    def test_status_help_confirmation_and_availability(self):
        context = commands.task_context(self.task['id'])
        count = len(db.many('SELECT * FROM conversation_messages'))
        status = commands.dispatch('/status', context='conversation', task=context)
        self.assertEqual(status['status'], 'queued')
        self.assertIn('/plan', commands.dispatch('/help', context='conversation', task=context)['message'])
        self.assertEqual(len(db.many('SELECT * FROM conversation_messages')), count)
        gate = commands.Command('stop', '停止工作', ('conversation',), lambda *a, **k: {'ok': True}, requires_confirmation=True)
        with mock.patch.dict(commands.COMMANDS, {'stop': gate}):
            with self.assertRaises(HTTPException) as error:
                commands.dispatch('/stop', context='conversation', task=context)
            self.assertTrue(error.exception.detail['confirmation_required'])
            self.assertEqual(commands.dispatch('/stop', context='conversation', task=context, confirmed=True), {'ok': True})
        for context_data in ({'provider': 'agy'}, {'provider': 'codex', 'interactive': False},
                             {'provider': 'codex', 'interactive': True, 'conversation_state': 'open', 'controller_protocol': 0}):
            self.assertFalse(commands.catalog('conversation', context_data)[0]['available'])

    def test_creation_modes_and_unknown_create_has_no_side_effects(self):
        planned = db.create_task('Planning', '/plan 整理股票代理文件', 'vps', 'codex', self.tmp.name,
                                 review=True, backup=True, interactive=True)
        self.assertEqual((planned['prompt'], planned['plan_only'], planned['backup'], planned['review']),
                         ('整理股票代理文件', 1, 0, 0))
        count = len(db.many('SELECT * FROM tasks'))
        for prompt in ('/plan', '/foo argument', '/status'):
            with self.assertRaises(HTTPException):
                db.create_task('Bad', prompt, 'vps', 'codex', self.tmp.name)
        self.assertEqual(len(db.many('SELECT * FROM tasks')), count)
        db.init()
        self.assertEqual(chat.row(self.task['id'])['controller_protocol'], 3)
