import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db
import conversations as chat
import conversation_hook


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.tmp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.cwd = db.DATA_DIR / 'workspace'
        self.cwd.mkdir()

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old
        self.tmp.cleanup()

    def task(self, cwd=None, interactive=True):
        return db.create_task('T', 'Original', 'vps', 'codex', str(cwd or self.cwd), backup=False,
                              interactive=interactive)

    def controller(self, task):
        controller = chat.Controller(task['id'])
        controller.task['thread_codex'] = 'thread-1'
        with db.connect() as conn:
            conn.execute('UPDATE tasks SET thread_codex=? WHERE id=?', ('thread-1', task['id']))
        chat.set_state(task['id'], state='open', runtime_state='idle', controller_protocol=2)
        controller.rpc = mock.Mock()
        controller.execution_model = 'test-model'
        return controller

    @mock.patch('conversations.command')
    @mock.patch('conversations.active', return_value=False)
    def test_pinned_conversation_cli_is_forwarded_to_controller(self, active, command):
        with mock.patch.dict('os.environ', {'AI_MANAGER_CODEX_BIN': '/isolated/codex'}):
            self.assertEqual(chat.codex_binary(), '/isolated/codex')
            chat.launch(self.task()['id'])
        self.assertIn('--setenv=AI_MANAGER_CODEX_BIN=/isolated/codex', command.call_args.args[0])

    def test_initial_message_and_batch_claim_are_separate(self):
        task = self.task()
        self.assertEqual(chat.row(task['id'])['state'], 'opening')
        self.assertIsNone(db.claim('vps', 'runner'))
        self.assertEqual(db.many('SELECT text FROM conversation_messages')[0]['text'], 'Original')
        batch = self.task(interactive=False)
        self.assertEqual(db.claim('vps', 'runner')['id'], batch['id'])

    def test_message_idempotency_and_close_gate(self):
        task = self.task()
        first = chat.enqueue(task['id'], ' Follow up ', 'id-1')
        self.assertEqual(first, chat.enqueue(task['id'], 'Follow up', 'id-1'))
        with self.assertRaises(ValueError):
            chat.enqueue(task['id'], 'Other text', 'id-1')
        chat.control(task['id'], 'close')
        self.assertEqual(first, chat.enqueue(task['id'], 'Follow up', 'id-1'))
        with self.assertRaises(ValueError):
            chat.enqueue(task['id'], 'Next', 'id-2')
        with self.assertRaises(ValueError):
            chat.enqueue(task['id'], ' ', 'empty')

    def test_workspace_lock_canonical_nested_and_parallel(self):
        first = self.task(interactive=False)
        db.claim('vps', 'one')
        child = self.cwd / 'nested'
        child.mkdir()
        link = db.DATA_DIR / 'alias'
        link.symlink_to(self.cwd)
        blocked = self.task(child, interactive=False)
        alias = self.task(link, interactive=False)
        other_dir = db.DATA_DIR / 'other'
        other_dir.mkdir()
        other = self.task(other_dir, interactive=False)
        self.assertEqual(db.claim('vps', 'two')['id'], other['id'])
        self.assertIsNone(db.claim('vps', 'three'))
        db.finish(first['id'], 'one', 'delivered')
        self.assertEqual(db.claim('vps', 'three')['id'], blocked['id'])
        self.assertTrue(db.overlap(link, child))

    @mock.patch('conversations.start_terminal')
    def test_active_message_steers_same_turn(self, terminal):
        task = self.task()
        controller = self.controller(task)
        chat.set_state(task['id'], runtime_state='running', turn_id='turn-1')
        controller.rpc.call.return_value = {'turnId': 'turn-1'}
        controller.dispatch()
        method, params = controller.rpc.call.call_args.args
        self.assertEqual(method, 'turn/steer')
        self.assertEqual(params['expectedTurnId'], 'turn-1')
        self.assertEqual(chat.row(task['id'])['turn_id'], 'turn-1')
        self.assertEqual(db.one('SELECT state FROM conversation_messages')['state'], 'submitted')
        self.assertEqual(db.one('SELECT dispatch_kind FROM conversation_messages')['dispatch_kind'], 'steer')

    @mock.patch('conversations.start_terminal')
    def test_idle_message_starts_new_turn_and_holds_lock(self, terminal):
        task = self.task()
        controller = self.controller(task)
        controller.rpc.call.return_value = {'turn': {'id': 'turn-2'}}
        controller.dispatch()
        self.assertEqual(controller.rpc.call.call_args.args[0], 'turn/start')
        self.assertEqual(db.one('SELECT dispatch_kind FROM conversation_messages')['dispatch_kind'], 'start')
        self.assertEqual(chat.row(task['id'])['turn_id'], 'turn-2')
        self.assertEqual(db.one('SELECT task_id FROM workspace_locks')['task_id'], task['id'])

    def test_turn_end_race_requeues_without_double_start(self):
        task = self.task()
        controller = self.controller(task)
        chat.set_state(task['id'], runtime_state='running', turn_id='ended')
        controller.rpc.call.side_effect = [chat.RpcError('no active turn'), {'thread': {'status': {'type': 'idle'}}}]
        controller.dispatch()
        self.assertEqual(db.one('SELECT state FROM conversation_messages')['state'], 'queued')
        self.assertEqual([c.args[0] for c in controller.rpc.call.call_args_list], ['turn/steer', 'thread/read'])

    def test_transport_failure_does_not_blindly_resend(self):
        task = self.task()
        controller = self.controller(task)
        controller.rpc.call.side_effect = TimeoutError('connection lost')
        with self.assertRaises(TimeoutError):
            controller.dispatch()
        self.assertEqual(db.one('SELECT state FROM conversation_messages')['state'], 'submitting')
        controller.dispatch()
        self.assertEqual(controller.rpc.call.call_count, 1)

    def test_reconcile_uncertain_message_from_persisted_marker(self):
        task = self.task()
        controller = self.controller(task)
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='uncertain'")
        turn = {'id': 'turn-1', 'status': 'completed', 'items': [{'id': 'item-1', 'type': 'userMessage', 'content': [{'type': 'text', 'text': '[AI Manager message initial]\nOriginal'}]}]}
        controller.rpc.call.return_value = {'thread': {'id': 'thread-1', 'turns': [turn]}}
        controller.reconcile_history()
        message = db.one("SELECT * FROM conversation_messages WHERE client_id='initial'")
        self.assertEqual((message['state'], message['turn_id']), ('submitted', 'turn-1'))

    @mock.patch('conversations.stop_runtime')
    def test_close_isolated_and_preserves_history(self, stop):
        task = self.task()
        other = self.task()
        controller = self.controller(task)
        chat.set_state(task['id'], runtime_state='running', turn_id='turn-1')
        chat.control(task['id'], 'close')
        controller.close()
        stop.assert_called_once_with(task['id'])
        self.assertEqual(chat.row(task['id'])['state'], 'closed')
        self.assertEqual(chat.row(other['id'])['state'], 'opening')
        self.assertEqual(db.one('SELECT status FROM tasks WHERE id=?', (task['id'],))['status'], 'canceled')
        self.assertEqual(db.one('SELECT state FROM conversation_messages WHERE task_id=?', (task['id'],))['state'], 'canceled')
        self.assertEqual(chat.control(task['id'], 'close')['state'], 'closed')

    @mock.patch('conversations.start_terminal')
    def test_completed_followup_results_and_third_round(self, terminal):
        task = self.task()
        controller = self.controller(task)
        for number in (1, 2, 3):
            turn_id = f'round-{number}'
            if number > 1:
                chat.enqueue(task['id'], f'Follow up {number}', f'follow-{number}')
            controller.rpc.call.return_value = {'turn': {'id': turn_id}}
            controller.dispatch()
            self.assertEqual(chat.row(task['id'])['runtime_state'], 'running')
            # Final completion provides the item even when item/completed was lost.
            turn = {'id': turn_id, 'status': 'completed', 'items': [
                {'id': f'answer-{number}', 'type': 'agentMessage', 'text': f'Answer {number}'}]}
            controller.finalize(turn)
            params = {'threadId': 'thread-1', 'turnId': turn_id, 'item': {
                'id': f'progress-{number}', 'type': 'agentMessage', 'text': '[進度:驗證] 完成'}}
            controller.notify({'method': 'item/completed', 'params': params})
            self.assertEqual(db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output'], f'Answer {number}')
            self.assertEqual(chat.row(task['id'])['runtime_state'], 'idle')
            self.assertEqual(db.one('SELECT status FROM tasks WHERE id=?', (task['id'],))['status'], 'waiting_input')
            with mock.patch('conversations.terminal_alive', return_value=True):
                history = chat.detail(task['id'])['messages']
            self.assertEqual(len([m for m in history if m['text'] == f'Answer {number}']), 1)

    def test_final_backup_is_recorded_and_failure_keeps_recovery_lock(self):
        task = self.task()
        controller = self.controller(task)
        with db.connect() as conn:
            conn.execute('UPDATE tasks SET backup=1 WHERE id=?', (task['id'],))
            db.acquire_workspace(conn, task['id'], task['cwd'])
        with mock.patch('backup.snapshot', return_value=('https://github.com/example/backup', [], 3)):
            controller.finalize({'id': 'round-1', 'status': 'completed'})
        self.assertEqual(db.one('SELECT github_url FROM tasks')['github_url'], 'https://github.com/example/backup')
        self.assertEqual(db.one("SELECT kind FROM events WHERE kind='backup'")['kind'], 'backup')
        with db.connect() as conn:
            db.acquire_workspace(conn, task['id'], task['cwd'])
        with mock.patch('backup.snapshot', side_effect=RuntimeError('backup failed')):
            with self.assertRaisesRegex(RuntimeError, 'backup failed'):
                controller.finalize({'id': 'round-2', 'status': 'completed'})
        self.assertEqual(chat.row(task['id'])['runtime_state'], 'finalize_failed')
        self.assertEqual(db.one('SELECT status FROM tasks')['status'], 'paused')
        self.assertIsNotNone(db.one('SELECT * FROM workspace_locks'))

    def test_round_completion_keeps_conversation_open(self):
        task = self.task()
        controller = self.controller(task)
        with db.connect() as conn:
            db.acquire_workspace(conn, task['id'], task['cwd'])
        controller.finalize({'id': 'round', 'status': 'completed'})
        self.assertEqual(chat.row(task['id'])['state'], 'open')
        self.assertEqual(chat.row(task['id'])['runtime_state'], 'idle')
        self.assertEqual(db.one('SELECT status FROM tasks')['status'], 'waiting_input')
        self.assertIsNone(db.one('SELECT * FROM workspace_locks'))

    def test_terminal_hook_acquires_same_lock_and_blocks_closed(self):
        task = self.task()
        self.controller(task)
        event = json.dumps({'session_id': 'thread-1', 'turn_id': 'terminal-turn'})
        with mock.patch('sys.stdin', io.StringIO(event)), mock.patch('sys.stdout', new_callable=io.StringIO) as out:
            conversation_hook.main()
            self.assertEqual(out.getvalue(), '')
        self.assertEqual(db.one('SELECT turn_id FROM workspace_locks')['turn_id'], 'terminal-turn')
        chat.control(task['id'], 'close')
        with mock.patch('sys.stdin', io.StringIO(event)), mock.patch('sys.stdout', new_callable=io.StringIO) as out:
            conversation_hook.main()
            self.assertEqual(json.loads(out.getvalue())['decision'], 'block')

    def test_assistant_and_terminal_messages_are_deduplicated(self):
        task = self.task()
        controller = self.controller(task)
        params = {'threadId': 'thread-1', 'turnId': 'round', 'item': {'id': 'a', 'type': 'agentMessage', 'text': '[進度:驗證] 測試完成\nOK'}}
        controller.notify({'method': 'item/completed', 'params': params})
        controller.notify({'method': 'item/completed', 'params': params})
        self.assertEqual(len(db.many("SELECT * FROM conversation_messages WHERE role='assistant'")), 1)
        self.assertEqual(len(db.many("SELECT * FROM events WHERE kind='progress'")), 1)
        self.assertEqual(db.one('SELECT output FROM tasks')['output'], 'OK')

    def test_reconnected_controller_keeps_progress_deduplication(self):
        task = self.task()
        controller = self.controller(task)
        event = {'method': 'item/completed', 'params': {'threadId': 'thread-1', 'turnId': 'round',
                 'item': {'id': 'progress', 'type': 'agentMessage', 'text': '[進度:驗證] 測試完成'}}}
        controller.notify(event)
        reconnected = chat.Controller(task['id'])
        reconnected.notify(event)
        self.assertEqual(db.progress_messages(task['id']), ['驗證：測試完成'])

    def test_review_does_not_replace_conversation_thread(self):
        task = self.task()
        controller = self.controller(task)
        with db.connect() as conn:
            conn.execute('UPDATE tasks SET review=1 WHERE id=?', (task['id'],))
        with mock.patch('runner.run_ai', return_value=('Reviewed', 'review-thread')) as review:
            controller.finalize({'id': 'round', 'status': 'completed'})
        self.assertTrue(review.call_args.kwargs['conversation_review'])
        self.assertEqual(db.one('SELECT thread_codex FROM tasks')['thread_codex'], 'thread-1')
