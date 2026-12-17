"""Codex streaming, request replies, and next-turn settings; no live AI or production data."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
import conversations as chat
import db
os.environ.setdefault('JWT_SECRET_KEY', 'test-only-secret')
import server
import httpx


class ChatStreamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.task = db.create_task('Chat', 'Inspect', 'vps', 'codex', self.temp.name, interactive=True, backup=False)
        self.id = self.task['id']
        timeout_patch = mock.patch.object(chat, 'SETTINGS_CONFIRM_TIMEOUT', .01)
        timeout_patch.start();self.addCleanup(timeout_patch.stop)
        self.controller = chat.Controller(self.id)
        self.controller.task['thread_codex'] = 'thread-chat'
        self.controller.execution_model = 'model-a'
        self.controller.rpc = mock.Mock(connection_id='connection-a')
        chat.set_state(self.id, state='open', runtime_state='running', turn_id='turn-a')
        self.client = TestClient(server.app)
        self.overrides = dict(server.app.dependency_overrides)
        server.app.dependency_overrides[server.owner] = lambda: 'test'

    def tearDown(self):
        server.app.dependency_overrides.clear()
        server.app.dependency_overrides.update(self.overrides)
        self.client.close()
        db.DATA_DIR, db.DB_PATH = self.old
        self.temp.cleanup()

    def notify(self, method, **params):
        self.controller.notify({'method': method, 'params': {'threadId': 'thread-chat', 'turnId': 'turn-a', **params}})

    def request(self, method='item/tool/requestUserInput', **params):
        event = {'id': 'rpc-request', 'method': method, 'params': {
            'threadId': 'thread-chat', 'turnId': 'turn-a', 'itemId': 'question-a',
            'questions': [{'id': 'direction', 'header': '方向', 'question': '選擇方向', 'options': [{'label': 'A', 'description': '方案 A'}]}], **params}}
        self.assertTrue(self.controller.request(event, 'connection-a'))
        return db.one('SELECT * FROM conversation_requests')['id']

    def test_mobile_answer_version_and_delivery_evidence(self):
        request_id = self.request()
        version = db.conversation_snapshot(self.id)['requests'][0]['version']
        result = {'answers': {'direction': {'answers': ['A']}}}
        with self.assertRaisesRegex(ValueError, '內容已變更'):
            db.answer_conversation_request(self.id, request_id, result, expected_version='0' * 64)
        db.answer_conversation_request(self.id, request_id, result, expected_version=version)
        receipt = db.mobile_answer_receipt(self.id, request_id)
        self.assertTrue(receipt['server_received'])
        self.assertFalse(receipt['agent_received'])
        self.assertFalse(receipt['resumed'])
        self.controller.respond_requests()
        self.assertFalse(db.mobile_answer_receipt(self.id, request_id)['agent_received'])
        with db.connect() as conn:
            db.conversation_request_update(conn, request_id, 'resolved')
        self.assertTrue(db.mobile_answer_receipt(self.id, request_id)['agent_received'])
        self.notify('item/started', item={'id': 'after-answer', 'type': 'agentMessage', 'text': 'Continuing'})
        self.assertTrue(db.mobile_answer_receipt(self.id, request_id)['resumed'])
        # Identical response replay stays idempotent even after processing.
        db.answer_conversation_request(self.id, request_id, result, expected_version=version)

    def test_deltas_snapshot_final_correction_and_deduplication(self):
        self.notify('item/started', item={'id': 'answer-a', 'type': 'agentMessage', 'text': ''})
        self.notify('item/agentMessage/delta', itemId='answer-a', delta='即時')
        first = db.conversation_snapshot(self.id)
        self.assertEqual(first['items'][0]['item']['text'], '即時')
        self.notify('item/agentMessage/delta', itemId='answer-a', delta='回覆')
        replay = db.conversation_replay(self.id, first['cursor'])
        self.assertEqual([x['payload']['delta'] for x in replay], ['回覆'])
        self.notify('item/completed', item={'id': 'answer-a', 'type': 'agentMessage', 'text': '正式回覆'})
        cursor = db.conversation_snapshot(self.id)['cursor']
        self.notify('item/completed', item={'id': 'answer-a', 'type': 'agentMessage', 'text': '正式回覆'})
        self.notify('item/agentMessage/delta', itemId='answer-a', delta='不應追加')
        final = db.conversation_snapshot(self.id)
        self.assertEqual(final['cursor'], cursor)
        self.assertEqual(final['items'][0]['item']['text'], '正式回覆')
        self.assertTrue(final['items'][0]['item']['_complete'])
        self.assertEqual(len(db.many("SELECT * FROM conversation_messages WHERE role='assistant'")), 1)

    def test_command_output_diff_and_thread_isolation(self):
        self.notify('item/commandExecution/outputDelta', itemId='cmd-a', delta='stdout\n')
        self.notify('item/completed', item={'id': 'cmd-a', 'type': 'commandExecution', 'command': 'pytest', 'status': 'completed'})
        self.notify('turn/diff/updated', diff='diff --git a/file b/file')
        snapshot = db.conversation_snapshot(self.id)
        self.assertEqual(snapshot['items'][0]['item']['aggregatedOutput'], 'stdout\n')
        self.assertEqual(snapshot['items'][1]['item']['type'], 'turnDiff')
        self.controller.notify({'method': 'item/agentMessage/delta', 'params': {'threadId': 'other', 'itemId': 'wrong', 'delta': 'private'}})
        self.assertEqual(db.conversation_snapshot(self.id)['cursor'], snapshot['cursor'])

    def test_interruption_preserves_partial_text_and_expires_prompt(self):
        request = self.request()
        self.notify('item/agentMessage/delta', itemId='answer-a', delta='尚未完成')
        self.notify('turn/completed', turn={'id': 'turn-a', 'status': 'interrupted'})
        item = db.conversation_snapshot(self.id)['items'][0]['item']
        self.assertEqual(item['text'], '尚未完成')
        self.assertEqual(item['status'], 'interrupted')
        self.assertTrue(item['_complete'])
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'expired')
        with self.assertRaises(ValueError):
            chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['A']}}})

    def test_request_answer_is_idempotent_and_delivered_once(self):
        request = self.request()
        answer = {'answers': {'direction': {'answers': ['自己的回答']}}}
        self.assertEqual(chat.answer_request(self.id, request, answer)['state'], 'answered')
        self.assertEqual(chat.answer_request(self.id, request, answer)['state'], 'answered')
        self.controller.respond_requests()
        self.controller.respond_requests()
        self.controller.rpc.ws.send.assert_called_once()
        self.assertEqual(json.loads(self.controller.rpc.ws.send.call_args.args[0]), {'id': 'rpc-request', 'result': answer})
        self.assertIsNone(db.one('SELECT response FROM conversation_requests')['response'])
        self.notify('serverRequest/resolved', requestId='rpc-request')
        self.assertEqual(chat.answer_request(self.id, request, answer)['state'], 'resolved')
        with self.assertRaises(ValueError):
            chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['B']}}})
        snapshot = db.conversation_snapshot(self.id)
        self.assertNotIn('response', snapshot['requests'][0])
        self.assertNotIn('response_hash', snapshot['requests'][0])
        self.assertNotIn('自己的回答', json.dumps(db.conversation_replay(self.id, 0), ensure_ascii=False))

    def test_answer_resolution_cannot_be_overwritten_by_send_completion(self):
        request = self.request()
        chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['A']}}})
        self.controller.rpc.ws.send.side_effect = lambda _: self.notify('serverRequest/resolved', requestId='rpc-request')
        self.controller.respond_requests()
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'resolved')
        states = [e['payload']['request']['state'] for e in db.conversation_replay(self.id, 0)
                  if e['payload']['type'] == 'request']
        self.assertEqual(states, ['pending', 'answered', 'sending', 'resolved'])
        self.assertIsNone(db.one('SELECT response FROM conversation_requests')['response'])

    def test_expired_answer_cannot_return_to_sent(self):
        request = self.request()
        chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['A']}}})
        self.controller.rpc.ws.send.side_effect = lambda _: db.expire_conversation_requests(self.id)
        self.controller.respond_requests()
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'expired')

    def test_attention_counts_and_uncertain_answer_survive_disconnect(self):
        request = self.request()
        get_task = lambda: db.one(db.TASK_REVIEW_SELECT + ' WHERE tasks.id=?', (self.id,))
        self.assertEqual(get_task()['pending_request_count'], 1)
        chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['A']}}})
        self.controller.rpc.ws.send.side_effect = OSError('disconnect')
        with self.assertRaises(OSError):
            self.controller.respond_requests()
        db.expire_conversation_requests(self.id)
        self.assertEqual(get_task()['pending_request_count'], 0)
        self.assertEqual(get_task()['uncertain_request_count'], 1)
        self.notify('serverRequest/resolved', requestId='rpc-request')
        self.assertEqual(get_task()['uncertain_request_count'], 0)

    def test_message_delivery_evidence_and_snapshot_revision(self):
        start = db.conversation_snapshot(self.id)['cursor']
        message = chat.enqueue(self.id, '追加要求', 'delivery-proof')
        with db.connect() as conn:
            db.conversation_message_update(conn, message['id'], 'submitting', dispatch_kind='steer')
            db.conversation_message_update(conn, message['id'], 'submitted', turn_id='turn-a')
        snapshot = db.conversation_snapshot(self.id)
        saved = next(m for m in snapshot['messages'] if m['id'] == message['id'])
        self.assertEqual(saved['dispatch_kind'], 'steer')
        self.assertEqual(saved['turn_id'], 'turn-a')
        self.assertIsNotNone(saved['accepted_at'])
        events = [e['payload']['message'] for e in db.conversation_replay(self.id, start)
                  if e['payload']['type'] == 'message']
        self.assertEqual([m['state'] for m in events], ['queued', 'submitting', 'submitted'])
        self.assertEqual(events[-1], saved)
        self.assertEqual(db.conversation_stream_state(self.id)['cursor'], snapshot['cursor'])
        chat.set_state(self.id, runtime_state='idle')
        self.assertGreater(db.conversation_snapshot(self.id)['cursor'], snapshot['cursor'])
        self.assertEqual(chat.enqueue(self.id, '追加要求', 'delivery-proof')['id'], message['id'])
        with db.connect() as conn:
            db.conversation_message_update(conn, message['id'], 'uncertain')
        self.assertEqual(db.one(db.TASK_REVIEW_SELECT + ' WHERE tasks.id=?', (self.id,))['uncertain_message_count'], 1)

    def test_missing_answers_and_expired_terminal_resolution(self):
        request = self.request()
        for bad in ({}, {'answers': {}}, {'answers': {'direction': {'answers': []}}}):
            with self.assertRaises(ValueError):
                chat.answer_request(self.id, request, bad)
        self.notify('serverRequest/resolved', requestId='rpc-request')
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'resolved')
        with self.assertRaises(ValueError):
            chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['A']}}})

    def test_transport_uncertainty_is_not_replayed(self):
        request = self.request()
        chat.answer_request(self.id, request, {'answers': {'direction': {'answers': ['A']}}})
        self.controller.rpc.ws.send.side_effect = OSError('lost connection')
        with self.assertRaises(OSError):
            self.controller.respond_requests()
        self.controller.respond_requests()
        self.assertEqual(self.controller.rpc.ws.send.call_count, 1)
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'uncertain')
        self.assertIsNone(db.one('SELECT response FROM conversation_requests')['response'])

    def test_unrecognized_and_other_thread_requests_are_not_accepted(self):
        self.assertFalse(self.controller.request({'id': 1, 'method': 'unknown', 'params': {'threadId': 'thread-chat'}}, 'a'))
        self.assertFalse(self.controller.request({'id': 2, 'method': 'item/tool/requestUserInput', 'params': {'threadId': 'other'}}, 'a'))
        rpc = chat.Rpc.__new__(chat.Rpc)
        rpc.ws = mock.Mock()
        rpc.request = None
        rpc.handle({'id': 1, 'method': 'unknown'})
        self.assertIn('error', json.loads(rpc.ws.send.call_args.args[0]))

    def test_rpc_request_and_response_ids_can_collide(self):
        rpc = chat.Rpc.__new__(chat.Rpc)
        rpc.serial = 0
        rpc.ws = mock.Mock()
        rpc.notify = mock.Mock()
        rpc.request = mock.Mock(return_value=True)
        rpc.connection_id = 'a'
        rpc.ws.recv.side_effect = [json.dumps({'id': 1, 'method': 'item/tool/requestUserInput', 'params': {}}), json.dumps({'id': 1, 'result': {'ok': True}})]
        self.assertEqual(rpc.call('thread/read', {}), {'ok': True})
        rpc.request.assert_called_once()

    def test_permission_grant_cannot_expand_requested_permissions(self):
        request = self.request('item/permissions/requestApproval', permissions={'network': {'enabled': True}})
        chat.answer_request(self.id, request, {'decision': 'accept', 'permissions': {'fileSystem': {'write': ['/']}}})
        self.controller.respond_requests()
        result = json.loads(self.controller.rpc.ws.send.call_args.args[0])['result']
        self.assertEqual(result, {'permissions': {'network': {'enabled': True}}, 'scope': 'turn'})

    def test_approval_decisions_respect_server_choices(self):
        request = self.request('item/commandExecution/requestApproval', command='echo test', availableDecisions=['accept', 'decline'])
        with self.assertRaises(ValueError):
            chat.answer_request(self.id, request, {'decision': 'acceptForSession'})
        chat.answer_request(self.id, request, {'decision': 'accept'})
        self.controller.respond_requests()
        self.assertEqual(json.loads(self.controller.rpc.ws.send.call_args.args[0])['result'], {'decision': 'accept'})

    def test_mcp_form_types_required_and_enum(self):
        request = self.request('mcpServer/elicitation/request', mode='form', requestedSchema={
            'type': 'object', 'required': ['number', 'choice'], 'properties': {
                'number': {'type': 'integer', 'minimum': 1}, 'choice': {'type': 'string', 'enum': ['one', 'two']}}})
        for content in ({}, {'number': True, 'choice': 'one'}, {'number': 0, 'choice': 'one'}, {'number': 1, 'choice': 'bad'}):
            with self.assertRaises(ValueError):
                chat.answer_request(self.id, request, {'action': 'accept', 'content': content})
        self.assertEqual(chat.answer_request(self.id, request, {'action': 'accept', 'content': {'number': 2, 'choice': 'one'}})['state'], 'answered')

    def confirm_settings_rpc(self, method, params):
        if method == 'thread/settings/update':
            self.notify('thread/settings/updated', threadSettings={
                'model': params['model'], 'effort': params.get('effort'),
                'collaborationMode': params['collaborationMode']})
        return {}

    def test_settings_wait_for_idle_and_update_next_turn(self):
        settings = {'model': 'model-b', 'effort': 'high', 'mode': 'plan'}
        chat.queue_settings(self.id, settings)
        self.controller.apply_pending_settings()
        self.controller.rpc.call.assert_not_called()
        chat.set_state(self.id, runtime_state='idle')
        self.controller.rpc.call.side_effect = self.confirm_settings_rpc
        self.controller.apply_pending_settings()
        self.assertEqual(self.controller.rpc.call.call_args.args[0], 'thread/settings/update')
        self.assertEqual(self.controller.mode_settings('plan')['settings']['model'], 'model-b')
        self.assertEqual(self.controller.mode_settings('plan')['settings']['reasoning_effort'], 'high')
        current = chat.row(self.id)
        self.assertIsNone(current['pending_settings_json'])
        self.assertEqual({k: json.loads(current['applied_settings_json'])[k] for k in settings}, settings)
        self.assertEqual(json.loads(current['applied_settings_json'])['source'], 'codex')
        self.assertEqual(current['native_mode'], 'plan')

    def test_newer_queued_settings_survive_rpc_race(self):
        chat.set_state(self.id, runtime_state='idle')
        first = {'model': 'model-a', 'effort': 'low', 'mode': 'direct'}
        newer = {'model': 'model-b', 'effort': 'high', 'mode': 'plan'}
        chat.queue_settings(self.id, first)
        self.controller.rpc.call.side_effect = lambda *args: chat.queue_settings(self.id, newer)
        self.controller.apply_pending_settings()
        self.assertEqual({k: json.loads(chat.row(self.id)['pending_settings_json'])[k] for k in newer}, newer)

    def test_rejected_settings_preserve_working_conversation(self):
        chat.set_state(self.id, runtime_state='idle')
        chat.queue_settings(self.id, {'model': 'unavailable', 'effort': 'high', 'mode': 'plan'})
        self.controller.rpc.call.side_effect = chat.RpcError('model unavailable')
        self.controller.apply_pending_settings()
        self.assertEqual(self.controller.execution_model, 'model-a')
        self.assertEqual(chat.row(self.id)['state'], 'open')
        self.assertIsNotNone(chat.row(self.id)['pending_settings_json'])
        self.assertEqual(chat.row(self.id)['settings_status'], 'failed')
        self.controller.rpc.call.reset_mock()
        self.controller.dispatch()
        self.controller.rpc.call.assert_not_called()
        self.assertIn('設定未確認', db.conversation_replay(self.id, 0)[-1]['payload']['error'])

    def test_acknowledgement_without_model_confirmation_blocks_dispatch(self):
        chat.set_state(self.id, runtime_state='idle')
        chat.queue_settings(self.id, {'model': 'model-b', 'effort': 'high', 'mode': 'direct'})
        self.controller.rpc.call.return_value = {}
        self.controller.apply_pending_settings()
        self.assertEqual(chat.row(self.id)['settings_status'], 'failed')
        self.assertEqual(self.controller.execution_model, 'model-a')
        self.controller.rpc.call.reset_mock()
        self.controller.dispatch()
        self.controller.rpc.call.assert_not_called()

    def test_delayed_confirmation_and_retry(self):
        chat.set_state(self.id, runtime_state='idle')
        settings = {'model': 'model-b', 'effort': 'high', 'mode': 'direct'}
        chat.queue_settings(self.id, settings)
        self.controller.rpc.call.side_effect = chat.RpcError('model busy')
        self.controller.apply_pending_settings()
        chat.queue_settings(self.id, settings)
        self.controller.rpc.call.side_effect = None
        self.controller.rpc.poll.side_effect = lambda: self.notify('thread/settings/updated', threadSettings={
            'model': 'model-b', 'effort': 'high', 'collaborationMode': {'mode': 'default'}})
        self.controller.apply_pending_settings()
        self.assertEqual(chat.row(self.id)['settings_status'], 'applied')
        self.assertEqual(db.one('SELECT codex_model FROM tasks WHERE id=?', (self.id,))['codex_model'], 'model-b')

    def test_next_turn_selection_does_not_steer_message_into_old_model(self):
        chat.queue_settings(self.id, {'model': 'model-b', 'mode': 'direct', 'effort': 'low'})
        self.controller.apply_pending_settings()
        self.controller.dispatch()
        self.controller.rpc.call.assert_not_called()
        self.assertEqual(db.one('SELECT state FROM conversation_messages')['state'], 'queued')

    def test_immediate_switch_interrupts_once_and_resumes_after_confirmation(self):
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        chat.queue_settings(self.id, {'model': 'model-b', 'mode': 'direct', 'effort': 'low', 'apply_when': 'immediate'})
        self.controller.apply_pending_settings()
        self.controller.apply_pending_settings()
        self.assertEqual([c.args[0] for c in self.controller.rpc.call.call_args_list], ['turn/interrupt'])
        self.assertEqual(chat.row(self.id)['settings_status'], 'interrupting')
        chat.set_state(self.id, runtime_state='idle')
        self.controller.rpc.call.side_effect = self.confirm_settings_rpc
        self.controller.apply_pending_settings()
        queued = db.many("SELECT * FROM conversation_messages WHERE state='queued'")
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]['client_id'], 'model-switch:turn-a')
        self.assertEqual(chat.row(self.id)['settings_status'], 'applied')
        self.controller.apply_pending_settings()
        self.assertEqual(len(db.many("SELECT * FROM conversation_messages WHERE state='queued'")), 1)

    def test_manual_stop_cancels_switch_auto_resume(self):
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        chat.queue_settings(self.id, {'model': 'model-b', 'mode': 'direct', 'effort': 'low', 'apply_when': 'immediate'})
        with mock.patch('db.cancel_desktop_jobs'):
            chat.control(self.id, 'interrupt')
        chat.set_state(self.id, runtime_state='idle')
        self.controller.rpc.call.side_effect = self.confirm_settings_rpc
        self.controller.apply_pending_settings()
        self.assertEqual(db.many("SELECT * FROM conversation_messages WHERE state='queued'"), [])

    def test_new_selection_same_values_cannot_be_cleared_by_old_ack(self):
        settings = {'model': 'model-b', 'mode': 'direct', 'effort': 'low'}
        chat.queue_settings(self.id, settings)
        old = chat.row(self.id)['pending_settings_json']
        chat.queue_settings(self.id, settings)
        db.accept_conversation_settings(self.id, old, settings)
        self.assertIsNotNone(chat.row(self.id)['pending_settings_json'])
        self.assertNotEqual(chat.row(self.id)['pending_settings_json'], old)

    def test_goal_switch_preserves_objective_and_native_resume(self):
        goal = {'status': 'paused', 'objective': 'Original objective'}
        chat.set_state(self.id, native_mode='goal', goal_json=json.dumps(goal))
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        chat.queue_settings(self.id, {'model': 'model-b', 'effort': 'low', 'mode': 'goal', 'apply_when': 'immediate'})
        self.controller.apply_pending_settings()
        chat.set_state(self.id, runtime_state='idle')
        self.controller.rpc.call.side_effect = self.confirm_settings_rpc
        self.controller.apply_pending_settings()
        queued = db.one("SELECT text,command FROM conversation_messages WHERE state='queued'")
        self.assertEqual(queued, {'text': '/goal resume', 'command': 'goal'})
        self.notify('thread/settings/updated', threadSettings={'model': 'model-b', 'effort': 'low',
                    'collaborationMode': {'mode': 'default'}})
        self.assertEqual(chat.row(self.id)['native_mode'], 'goal')
        self.assertEqual(json.loads(chat.row(self.id)['goal_json'])['objective'], 'Original objective')

    def test_switch_preference_api_and_skill_snapshot_replay(self):
        self.assertEqual(self.client.get('/ai/api/preferences').json()['model_switch_default'], 'next_turn')
        self.assertEqual(self.client.put('/ai/api/preferences', json={'model_switch_default': 'immediate'}).status_code, 200)
        result = chat.queue_settings(self.id, {'model': 'model-b', 'effort': 'low', 'mode': 'direct'})
        self.assertEqual(result['pending_settings']['apply_when'], 'immediate')
        item = {'id': 'skill-read', 'type': 'commandExecution', 'status': 'completed', 'exitCode': 0,
                'commandActions': [{'type': 'read', 'path': '/skills/demo/SKILL.md'}]}
        self.notify('item/completed', item=item)
        snapshot = db.conversation_snapshot(self.id)
        self.assertEqual(snapshot['skills'][0]['name'], 'demo')
        self.assertEqual(snapshot['model_switch_default'], 'immediate')
        event = next(e['payload'] for e in db.conversation_replay(self.id, 0) if e['payload']['type']=='skill_usage')
        self.assertEqual(event['skills'][0]['item_id'], 'skill-read')
        self.notify('item/completed', item=item)
        self.assertEqual(len(db.conversation_snapshot(self.id)['skills']), 1)

    def test_switching_away_from_active_goal_pauses_it(self):
        chat.set_state(self.id, runtime_state='idle', goal_json=json.dumps({'status': 'active'}))
        chat.queue_settings(self.id, {'model': 'model-a', 'effort': 'low', 'mode': 'direct'})
        self.controller.apply_pending_settings()
        self.assertEqual([call.args[0] for call in self.controller.rpc.call.call_args_list],
                         ['thread/goal/set', 'thread/settings/update'])
        self.assertEqual(self.controller.rpc.call.call_args_list[0].args[1]['status'], 'paused')

    def test_work_plan_and_tool_progress_survive_snapshot(self):
        self.notify('turn/plan/updated', plan=[{'step': '驗證', 'status': 'inProgress'}])
        self.notify('item/mcpToolCall/progress', itemId='tool-a', message='讀取中')
        snapshot = db.conversation_snapshot(self.id)
        self.assertEqual(snapshot['items'][0]['item']['plan'][0]['step'], '驗證')
        self.assertEqual(snapshot['items'][1]['item']['aggregatedOutput'], '讀取中\n')

    def test_reconnect_active_message_keeps_streaming_without_reexecuting(self):
        self.controller.rpc.call.return_value = {'thread': {'id': 'thread-chat', 'turns': [
            {'id': 'turn-a', 'status': 'inProgress', 'items': [{'id': 'active', 'type': 'agentMessage', 'text': '第一段'}]}]}}
        self.controller.reconcile_history()
        self.notify('item/agentMessage/delta', itemId='active', delta='第二段')
        item = db.conversation_snapshot(self.id)['items'][0]['item']
        self.assertEqual(item['text'], '第一段第二段')
        self.assertFalse(item['_complete'])
        self.assertNotIn('turn/start', [call.args[0] for call in self.controller.rpc.call.call_args_list])

    @mock.patch('conversations.terminal_alive', return_value=False)
    def test_api_auth_validation_and_snapshot(self, terminal):
        request = self.request()
        path = f'/ai/api/tasks/{self.id}/conversation'
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertIn('cursor', response.json())
        self.assertIn('requests', response.json())
        body = {'result': {'answers': {'direction': {'answers': ['A']}}}}
        self.assertEqual(self.client.post(path + '/requests/' + request + '/answer', json=body).status_code, 200)
        self.assertEqual(self.client.post(path + '/requests/not-found/answer', json=body).status_code, 404)
        self.assertEqual(self.client.put(path + '/settings', json={'mode': 'invalid'}).status_code, 422)
        with mock.patch('server.codex_models', return_value={'available': True, 'models': [{'id': 'model-a', 'efforts': ['low']}]}):
            self.assertEqual(self.client.put(path + '/settings', json={'model': 'model-a', 'effort': 'high'}).status_code, 400)
            self.assertEqual(self.client.put(path + '/settings', json={'model': 'model-a', 'effort': 'low'}).status_code, 200)
        server.app.dependency_overrides.pop(server.owner)
        self.assertEqual(self.client.get(path + '/stream').status_code, 401)
        self.assertEqual(self.client.post(path + '/requests/' + request + '/answer', json=body).status_code, 401)
        self.assertEqual(self.client.put(path + '/settings', json={}).status_code, 401)

    def test_sse_snapshot_replay_and_disconnect(self):
        self.notify('item/agentMessage/delta', itemId='answer-a', delta='第一段')
        async def run():
            request = mock.AsyncMock()
            request.is_disconnected.side_effect = [False, True]
            stream = server.conversation_stream(self.id, 0, request)
            snapshot = await anext(stream)
            self.assertIn('event: snapshot', snapshot)
            saved = json.loads(snapshot.split('data: ')[1])
            self.notify('item/agentMessage/delta', itemId='answer-a', delta='第二段')
            delta = await anext(stream)
            self.assertIn('event: update', delta)
            self.assertIn('第二段', delta)
            self.assertGreater(int(delta.splitlines()[0].split(': ')[1]), saved['cursor'])
            await stream.aclose()
            request.is_disconnected.side_effect = [False, True]
            replay = server.conversation_stream(self.id, saved['cursor'], request)
            self.assertIn('第二段', await anext(replay))
            await replay.aclose()
        asyncio.run(run())

    def test_sse_database_wait_does_not_block_health_requests(self):
        for target, cursor in (('db.conversation_snapshot', 0),
                               ('db.conversation_replay', db.conversation_snapshot(self.id)['cursor']),
                               ('server.conversation_stream_state', db.conversation_snapshot(self.id)['cursor'])):
            with self.subTest(target=target):
                started, release = threading.Event(), threading.Event()
                health_during_wait = []
                original = {'db.conversation_snapshot': db.conversation_snapshot,
                            'db.conversation_replay': db.conversation_replay,
                            'server.conversation_stream_state': server.conversation_stream_state}[target]

                def waiting_read(*args):
                    started.set()
                    health_during_wait.append(release.wait(2))
                    return original(*args)

                async def run():
                    request = mock.AsyncMock()
                    request.is_disconnected.return_value = False
                    stream = server.conversation_stream(self.id, cursor, request)
                    pending = asyncio.create_task(anext(stream))
                    try:
                        self.assertTrue(await asyncio.to_thread(started.wait, 3))
                        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                                                     base_url='http://testserver') as client:
                            response = await client.get('/ai/api/health')
                        self.assertEqual(response.json(), {'status': 'ok'})
                        release.set()
                        self.assertIn('data: ', await asyncio.wait_for(pending, 3))
                        self.assertEqual(health_during_wait, [True])
                    finally:
                        release.set()
                        await pending
                        await stream.aclose()

                with mock.patch(target, side_effect=waiting_read):
                    asyncio.run(run())

    def test_sse_revalidates_authentication_outside_event_loop(self):
        async def run():
            loop_thread = threading.get_ident()
            request = mock.AsyncMock()
            request.is_disconnected.return_value = False

            def revoked(_request):
                self.assertNotEqual(threading.get_ident(), loop_thread)
                raise server.HTTPException(401, 'Revoked')

            with mock.patch.object(server, 'time') as clock, mock.patch.object(server, 'owner', side_effect=revoked):
                clock.monotonic.side_effect = [0, 16]
                stream = server.conversation_stream(self.id, db.conversation_snapshot(self.id)['cursor'], request)
                try:
                    self.assertIn('"type": "state"', await anext(stream))
                    self.assertIn('event: auth-expired', await anext(stream))
                    with self.assertRaises(StopAsyncIteration):
                        await anext(stream)
                finally:
                    await stream.aclose()
        asyncio.run(run())

    def test_expire_only_matching_connection_and_additive_migration(self):
        self.request()
        chat.expire_requests(self.id, connection_id='other')
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'pending')
        chat.expire_requests(self.id, connection_id='connection-a')
        self.assertEqual(db.one('SELECT state FROM conversation_requests')['state'], 'expired')
        with db.connect() as conn:
            conn.execute('DROP TRIGGER conversation_message_insert_event')
            conn.execute('DROP TRIGGER conversation_message_update_event')
            conn.execute('ALTER TABLE conversation_messages DROP COLUMN dispatch_kind')
            conn.execute('ALTER TABLE conversation_messages DROP COLUMN accepted_at')
        db.init()
        message = db.one('SELECT * FROM conversation_messages')
        self.assertIsNone(message['dispatch_kind'])
        self.assertIsNone(message['accepted_at'])
        self.assertEqual(message['text'], 'Inspect')
        self.assertEqual(len(db.many('SELECT * FROM conversation_requests')), 1)
        self.assertEqual(db.one('SELECT * FROM tasks')['id'], self.id)

    def test_actual_http_stream_flush_and_last_event_id(self):
        with db.connect() as conn:
            conn.execute('INSERT INTO cli_tokens(token_hash,created_at) VALUES (?,?)',
                         (server.digest('isolated-stream-token'), db.now()))
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', str(port)],
                                   cwd=Path(__file__).resolve().parents[1],
                                   env={**os.environ, 'AI_MANAGER_DATA': self.temp.name},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}', timeout=5,
                              headers={'Authorization': 'Bearer isolated-stream-token'}) as client:
                for _ in range(50):
                    try:
                        if client.get('/ai/api/me').status_code == 200:
                            break
                    except httpx.ConnectError:
                        time.sleep(.1)
                else:
                    self.fail('Isolated HTTP server did not start')
                path = f'/ai/api/tasks/{self.id}/conversation/stream'
                with client.stream('GET', path) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers['x-accel-buffering'], 'no')
                    lines = response.iter_lines()
                    self.assertEqual(next(lines), 'event: snapshot')
                    snapshot = json.loads(next(lines).removeprefix('data: '))
                    self.notify('item/agentMessage/delta', itemId='network-item', delta='HTTP_STREAM_OK')
                    received = []
                    for line in lines:
                        received.append(line)
                        if 'HTTP_STREAM_OK' in line:
                            break
                    self.assertTrue(any(line.startswith('id: ') for line in received))
                cursor = db.conversation_snapshot(self.id)['cursor']
                self.notify('item/agentMessage/delta', itemId='network-item', delta='RECONNECT_OK')
                with client.stream('GET', path + '?after=' + str(snapshot['cursor']),
                                   headers={'Last-Event-ID': str(cursor)}) as response:
                    lines = response.iter_lines()
                    self.assertGreater(int(next(lines).removeprefix('id: ')), cursor)
                    self.assertEqual(next(lines), 'event: update')
                    data = next(lines)
                    self.assertIn('RECONNECT_OK', data)
                    self.assertNotIn('HTTP_STREAM_OK', data)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
