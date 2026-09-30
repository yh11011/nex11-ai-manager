"""Native mode routing and lifecycle regressions; isolated DB and mock RPC."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
import conversations as chat
import db


class NativeModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old
        self.temp.cleanup()

    def controller(self, mode='goal'):
        task = db.create_task('Test ' + mode, 'Verify outcome', 'vps', 'codex', self.temp.name,
                              codex_mode=mode, interactive=True, backup=False)
        c = chat.Controller(task['id'])
        c.task['thread_codex'] = 'thread-native'
        c.execution_model = 'native-model'
        c.rpc = mock.Mock()
        chat.set_state(task['id'], state='open', runtime_state='idle', controller_protocol=3)
        return c

    def test_legacy_default_and_native_validation(self):
        old = db.create_task('Old', 'Normal', 'vps', 'codex', self.temp.name, backup=False)
        self.assertEqual(old['codex_mode'], 'direct')
        for options in ({'interactive': False}, {'machine': 'windows'}, {'provider': 'agy'}, {'discussion': True}):
            kwargs = {'machine': 'vps', 'provider': 'codex', 'interactive': True, **options}
            with self.assertRaises(HTTPException):
                db.create_task('Bad', 'Goal', cwd=self.temp.name, codex_mode='goal', **kwargs)
        db.init()
        self.assertEqual(db.one('SELECT codex_mode FROM tasks')['codex_mode'], 'direct')

    def test_migration_preserves_old_tasks_and_explicit_plan(self):
        normal = db.create_task('Normal', 'Inspect', 'vps', 'codex', self.temp.name, interactive=True)
        plan = db.create_task('Plan', 'Inspect', 'vps', 'codex', self.temp.name, interactive=True, codex_mode='plan')
        with db.connect() as conn:
            conn.execute('ALTER TABLE tasks DROP COLUMN codex_mode')
            conn.execute('ALTER TABLE conversations DROP COLUMN native_mode')
            conn.execute('ALTER TABLE conversations DROP COLUMN goal_json')
        db.init()
        db.init()
        self.assertEqual(db.one('SELECT codex_mode FROM tasks WHERE id=?', (normal['id'],))['codex_mode'], 'direct')
        self.assertEqual(db.one('SELECT codex_mode FROM tasks WHERE id=?', (plan['id'],))['codex_mode'], 'plan')
        self.assertEqual(chat.row(plan['id'])['native_mode'], 'plan')

    @mock.patch('conversations.launch')
    @mock.patch('conversations.command')
    @mock.patch('conversations.active', return_value=True)
    def test_only_idle_old_controller_is_upgraded(self, active, command, launch):
        idle = self.controller('direct')
        running = self.controller('direct')
        chat.set_state(idle.task_id, controller_protocol=2)
        chat.set_state(running.task_id, controller_protocol=2, runtime_state='running', turn_id='active')
        chat.sweep()
        command.assert_called_once_with(['systemctl', '--user', 'stop', chat.unit(idle.task_id, 'controller')])
        launch.assert_called_once_with(idle.task_id)

    @mock.patch('conversations.start_terminal')
    def test_goal_get_clear_resume_use_native_methods(self, terminal):
        c = self.controller('direct')
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        for text, expected in (('/goal', 'thread/goal/get'), ('/goal clear', 'thread/goal/clear'),
                               ('/goal resume', 'thread/goal/set')):
            chat.enqueue(c.task_id, text, text)
            c.rpc.call.return_value = {'goal': {'objective': 'Verify', 'status': 'active'}} if text.endswith('resume') else {'goal': None}
            c.dispatch()
            self.assertEqual(c.rpc.call.call_args.args[0], expected)
        self.assertEqual(c.rpc.call.call_args.args[1]['status'], 'active')
        self.assertNotIn('turn/start', [x.args[0] for x in c.rpc.call.call_args_list])

    @mock.patch('conversations.start_terminal')
    def test_goal_activation_is_rpc_only_and_exact_objective(self, terminal):
        c = self.controller()
        goal = {'objective': 'Verify outcome', 'status': 'active', 'tokensUsed': 0}
        c.rpc.call.return_value = {'goal': goal}
        c.dispatch()
        self.assertEqual([x.args[0] for x in c.rpc.call.call_args_list],
                         ['thread/settings/update', 'thread/goal/set'])
        self.assertEqual(c.rpc.call.call_args.args[1],
                         {'threadId': 'thread-native', 'objective': 'Verify outcome', 'status': 'active'})
        self.assertEqual(json.loads(chat.row(c.task_id)['goal_json']), goal)
        self.assertEqual(db.one('SELECT state FROM conversation_messages')['state'], 'submitted')
        self.assertEqual(db.one('SELECT task_id FROM workspace_locks')['task_id'], c.task_id)

    def test_goal_pause_can_dispatch_during_running_turn(self):
        c = self.controller()
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        chat.set_state(c.task_id, runtime_state='running', turn_id='native-turn')
        chat.enqueue(c.task_id, '/goal pause', 'pause')
        c.rpc.call.return_value = {'goal': {'objective': 'Verify outcome', 'status': 'paused'}}
        c.dispatch()
        self.assertEqual(c.rpc.call.call_args.args, ('thread/goal/set', {'threadId': 'thread-native', 'status': 'paused'}))
        self.assertEqual(chat.row(c.task_id)['turn_id'], 'native-turn')

    def test_native_continuation_during_finalize_is_not_reset_or_released(self):
        c = self.controller()
        chat.set_state(c.task_id, runtime_state='finalizing', turn_id='first')
        with db.connect() as conn:
            db.acquire_workspace(conn, c.task_id, self.temp.name)

        def rpc(method, params):
            if method == 'thread/goal/get':
                c.notify({'method': 'turn/started', 'params': {'threadId': 'thread-native', 'turn': {'id': 'continuation'}}})
                return {'goal': {'objective': 'Verify outcome', 'status': 'active'}}
            return {'thread': {'status': {'type': 'active'}}}

        c.rpc.call.side_effect = rpc
        c.finalize({'id': 'first', 'status': 'completed', 'items': []})
        self.assertEqual((chat.row(c.task_id)['runtime_state'], chat.row(c.task_id)['turn_id']), ('running', 'continuation'))
        self.assertIsNotNone(db.one('SELECT task_id FROM workspace_locks'))
        self.assertNotIn('turn/start', [x.args[0] for x in c.rpc.call.call_args_list])

    def test_tui_mode_and_goal_events_preserved(self):
        c = self.controller('direct')
        c.notify({'method': 'thread/settings/updated', 'params': {'threadId': 'thread-native',
                  'threadSettings': {'model': 'changed-model', 'collaborationMode': {'mode': 'plan'}}}})
        self.assertEqual(chat.row(c.task_id)['native_mode'], 'plan')
        self.assertEqual(c.execution_model, 'changed-model')
        goal = {'objective': 'Exact native objective', 'status': 'budgetLimited', 'tokensUsed': 23}
        c.notify({'method': 'thread/goal/updated', 'params': {'threadId': 'thread-native', 'goal': goal}})
        self.assertEqual(json.loads(chat.row(c.task_id)['goal_json']), goal)
        c.notify({'method': 'thread/goal/cleared', 'params': {'threadId': 'thread-native'}})
        self.assertIsNone(chat.row(c.task_id)['goal_json'])

    def test_tui_pausing_idle_goal_releases_workspace(self):
        c = self.controller()
        with db.connect() as conn:
            db.acquire_workspace(conn, c.task_id, self.temp.name)
        c.save_goal({'objective': 'Verify outcome', 'status': 'active'})
        self.assertEqual(db.one('SELECT status FROM tasks')['status'], 'running')
        c.save_goal({'objective': 'Verify outcome', 'status': 'paused'})
        self.assertEqual(db.one('SELECT status FROM tasks')['status'], 'waiting_input')
        self.assertIsNone(db.one('SELECT task_id FROM workspace_locks'))

    def test_uncertain_goal_is_reconciled_without_reactivation(self):
        c = self.controller()
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitting'")
        c.rpc.call.side_effect = [
            {'thread': {'id': 'thread-native', 'turns': [{'id': 'goal-turn', 'status': 'inProgress', 'items': []}]}},
            {'goal': {'objective': 'Verify outcome', 'status': 'active'}}]
        c.reconcile_history()
        self.assertEqual(db.one('SELECT state FROM conversation_messages')['state'], 'submitted')
        self.assertEqual([x.args[0] for x in c.rpc.call.call_args_list], ['thread/read', 'thread/goal/get'])
