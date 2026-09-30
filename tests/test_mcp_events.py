"""Webhook lifecycle, exact signatures, destination protection and new RPCs."""
import base64
import hashlib
import hmac
import json
import socket
import unittest
from unittest import mock

import db
import mcp_events
from tests import test_mcp as helpers


class EventTests(unittest.TestCase):
    setUp = helpers.McpTests.setUp
    tearDown = helpers.McpTests.tearDown
    register = helpers.McpTests.register
    authorize = helpers.McpTests.authorize
    tokens = helpers.McpTests.tokens

    def rpc(self, token, method, params=None):
        headers = {'MCP-Protocol-Version': '2026-07-28'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        return self.client.post('/ai/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}})

    def subscription(self, token, project_id=None, name='project.stage_completed', secret=None):
        secret = secret or 'whsec_' + base64.b64encode(b'x' * 32).decode()
        params = {'name': name, 'arguments': {'project_id': project_id} if project_id else {},
                  'delivery': {'mode': 'webhook', 'url': 'https://example.com/callback', 'secret': secret}}
        def echo(url, body, headers):
            self.assertEqual(headers['Content-Type'], 'application/json')
            return 200, json.dumps({'challenge': json.loads(body)['challenge']}).encode()
        with mock.patch.object(mcp_events, 'webhook_post', side_effect=echo) as post:
            response = self.rpc(token, 'events/subscribe', params)
        return response.json(), params, post.call_count

    def test_new_protocol_and_shared_tool_registry(self):
        self.assertEqual(self.rpc(None, 'server/discover').status_code, 401)
        tokens, _ = self.tokens()
        token = tokens['access_token']
        discovery = self.rpc(token, 'server/discover').json()['result']
        self.assertEqual(discovery['supportedVersions'], ['2026-07-28'])
        self.assertIn('events', discovery['capabilities'])
        definitions = self.rpc(token, 'events/list').json()['result']['events']
        self.assertEqual(len(definitions), 3)
        tools = self.rpc(token, 'tools/list').json()['result']['tools']
        self.assertEqual(len(tools), 40)
        result = self.rpc(token, 'tools/call', {'name': 'list_projects'}).json()['result']
        self.assertFalse(result['isError'])
        self.assertEqual(result['structuredContent']['items'], [])
        result = self.rpc(token, 'tools/call', {'name': 'create_coordinated_project', 'arguments': {'body': {'title': '研究', 'idea': '查資料後實作', 'acceptance': 'Tests pass'}}}).json()['result']
        self.assertFalse(result['isError'], result)
        project = result['structuredContent']
        self.assertEqual(project['workflow_mode'], 'chatgpt')
        self.assertEqual(project['coordination']['policies']['research']['providers'], ['agy'])
        self.subscription(token, project['id'])
        result = self.rpc(token, 'tools/call', {'name': 'coordinate_project', 'arguments': {'project_id': project['id'], 'body': {'action': 'start', 'operation_key': 'start', 'expected_version': 1, 'autonomous_authorized': True, 'machine': 'vps', 'cwd': self.temp.name}}}).json()['result']
        self.assertFalse(result['isError'], result)
        read_tokens, _ = self.tokens('ai.read')
        denied = self.rpc(read_tokens['access_token'], 'tools/call', {'name': 'create_coordinated_project', 'arguments': {'body': {'title': 'x', 'idea': 'x', 'acceptance': 'x'}}}).json()['result']
        self.assertTrue(denied['isError'])

    def test_subscribe_refresh_rotation_unsubscribe_restart_and_revoke(self):
        tokens, _ = self.tokens()
        token = tokens['access_token']
        first, params, calls = self.subscription(token)
        self.assertEqual(calls, 1)
        sub_id = first['result']['id']
        db.init()  # Stored subscriptions survive reopening the schema.
        second, _, calls = self.subscription(token)
        self.assertEqual(calls, 0)
        self.assertEqual(second['result']['id'], sub_id)
        rotated, _, calls = self.subscription(token, secret='whsec_' + base64.b64encode(b'y' * 32).decode())
        self.assertEqual(rotated['result']['id'], sub_id)
        sub = db.active_subscription(sub_id)
        self.assertIsNotNone(sub['old_secret'])
        self.assertEqual(len(mcp_events.signed_headers(sub, 'evt', b'{}')['webhook-signature'].split()), 2)
        self.assertEqual(self.rpc(token, 'events/unsubscribe', params).json()['result'], {})
        self.assertIsNone(db.active_subscription(sub_id))
        self.subscription(token)
        self.client.post('/ai/oauth/revoke', data={'token': tokens['refresh_token']})
        self.assertIsNone(db.active_subscription(sub_id))
        self.assertIsNone(self.rpc(token, 'events/subscribe', params).json().get('result'))

    def test_filters_outbox_retry_signature_and_stop(self):
        tokens, _ = self.tokens()
        token = tokens['access_token']
        with db.connect() as conn:
            conn.execute('INSERT INTO projects(id,title,idea,created_at,updated_at) VALUES(?,?,?,?,?)', ('p', 'Project', 'goal', db.now(), db.now()))
            conn.execute('INSERT INTO projects(id,title,idea,created_at,updated_at) VALUES(?,?,?,?,?)', ('other', 'Other', 'goal', db.now(), db.now()))
        first, _, _ = self.subscription(token, 'p')
        with db.connect() as conn:
            db.emit_project_event(conn, 'other', 'project.stage_completed')
            event_id = db.emit_project_event(conn, 'p', 'project.stage_completed', 's', 'Done')
        self.assertEqual(len(db.many('SELECT * FROM mcp_outbox')), 1)
        with mock.patch.object(mcp_events, 'webhook_post', return_value=(503, b'')) as post:
            self.assertTrue(mcp_events.deliver_one())
        headers = post.call_args.args[2]
        body = post.call_args.args[1]
        message = event_id.encode() + b'.' + headers['webhook-timestamp'].encode() + b'.' + body
        expected = base64.b64encode(hmac.new(b'x' * 32, message, hashlib.sha256).digest()).decode()
        self.assertEqual(headers['webhook-signature'], 'v1,' + expected)
        self.assertEqual(headers['webhook-id'], json.loads(body)['eventId'])
        self.assertEqual(db.one('SELECT state FROM mcp_outbox')['state'], 'pending')
        with db.connect() as conn:
            conn.execute('UPDATE mcp_outbox SET due_at=0')
        with mock.patch.object(mcp_events, 'webhook_post', return_value=(410, b'')) as post:
            mcp_events.deliver_one()
        self.assertEqual(post.call_args.args[2]['webhook-id'], event_id)
        self.assertIsNone(db.active_subscription(first['result']['id']))
        self.assertFalse(mcp_events.deliver_one())

    def test_expiration_and_lease_recovery(self):
        tokens, _ = self.tokens()
        first, _, _ = self.subscription(tokens['access_token'])
        with db.connect() as conn:
            conn.execute('INSERT INTO projects(id,title,idea,created_at,updated_at) VALUES(?,?,?,?,?)', ('p', 'Project', 'goal', db.now(), db.now()))
            db.emit_project_event(conn, 'p', 'project.stage_completed')
        claimed = db.claim_webhook()
        with db.connect() as conn:
            conn.execute('UPDATE mcp_outbox SET lease_until=0')
        recovered = db.claim_webhook()
        self.assertNotEqual(claimed['lease_token'], recovered['lease_token'])
        db.finish_webhook(claimed, 200)
        self.assertEqual(db.one('SELECT state FROM mcp_outbox')['state'], 'sending')
        with db.connect() as conn:
            conn.execute('UPDATE mcp_subscriptions SET expires_at=0')
        self.assertIsNone(db.claim_webhook())
        self.assertEqual(db.one('SELECT state FROM mcp_outbox')['state'], 'stopped')

    def test_callback_verification_and_invalid_inputs(self):
        tokens, _ = self.tokens()
        _, params, _ = self.subscription(tokens['access_token'])
        params['delivery']['url'] = 'https://different.example/callback'
        with mock.patch.object(mcp_events, 'webhook_post', return_value=(200, b'{"challenge":"wrong"}')):
            error = self.rpc(tokens['access_token'], 'events/subscribe', params).json()['error']
        self.assertEqual(error['code'], -32015)
        self.assertEqual(error['data']['reason'], 'challenge_failed')
        params['delivery']['secret'] = 'invalid'
        self.assertEqual(self.rpc(tokens['access_token'], 'events/subscribe', params).json()['error']['code'], -32602)
        for url in ['http://example.com', 'https://user:pass@example.com', 'https://example.com:8443/', 'https://example.com/#fragment']:
            with self.assertRaises(mcp_events.CallbackError):
                mcp_events.destination(url)
        for ip in ['127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', '::ffff:127.0.0.1']:
            addresses = [(socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))]
            with mock.patch.object(socket, 'getaddrinfo', return_value=addresses), mock.patch.object(socket, 'socket') as opened:
                with self.assertRaises(mcp_events.CallbackError):
                    mcp_events.PinnedHTTPSConnection('example.com').connect()
                opened.assert_not_called()

    def test_pinned_connection_uses_verified_ip_and_original_tls_hostname(self):
        context = mock.Mock()
        raw = mock.Mock()
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]
        with mock.patch.object(socket, 'getaddrinfo', return_value=addresses), mock.patch.object(socket, 'socket', return_value=raw):
            connection = mcp_events.PinnedHTTPSConnection('callback.example', context=context)
            connection.connect()
        raw.connect.assert_called_once_with(('8.8.8.8', 443))
        context.wrap_socket.assert_called_once_with(raw, server_hostname='callback.example')


    def test_existing_oauth_grants_migrate_without_undoing_revocation(self):
        tokens, form = self.tokens()
        with db.connect() as conn:
            conn.execute('DELETE FROM oauth_event_grants')
        db.init()
        grant = db.one('SELECT * FROM oauth_event_grants WHERE client_id=?', (form['client_id'],))
        self.assertEqual(grant['revoked'], 0)
        self.assertIn('ai.read', grant['scope'])
        self.subscription(tokens['access_token'])
        self.client.post('/ai/oauth/revoke', data={'token': tokens['access_token']})
        db.init()
        self.assertEqual(db.one('SELECT revoked FROM oauth_event_grants WHERE client_id=?', (form['client_id'],))['revoked'], 1)
