import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import db
import mobile_push


class MobilePushTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in [('DATA_DIR', Path(self.tmp.name)), ('DB_PATH', Path(self.tmp.name)/'test.sqlite3')]:
            patcher = patch.object(db, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        db.init()
        db.register_mobile_push('test-token', 'session', db.now()+3600)

    def test_dedup_new_question_and_retry(self):
        requests = [{'id': 'q1', 'task_id': 't1', 'state': 'pending'}]
        sender = Mock()
        with patch.object(db, 'mobile_attention_requests', return_value=requests):
            mobile_push.deliver_once(sender)
            mobile_push.deliver_once(sender)
            self.assertEqual(sender.call_count, 1)
            requests[0]['id'] = 'q2'
            sender.side_effect = RuntimeError('offline')
            mobile_push.deliver_once(sender)
            sender.side_effect = None
            mobile_push.deliver_once(sender)
            self.assertEqual(sender.call_count, 3)

    def test_expiry_and_logout(self):
        db.register_mobile_push('expired', 'old', db.now()-1)
        self.assertEqual(len(db.mobile_push_devices()), 1)
        db.remove_mobile_push('session')
        self.assertEqual(db.mobile_push_devices(), [])

    def test_invalid_token_removed(self):
        class UnregisteredError(Exception): pass
        with patch.object(db, 'mobile_attention_requests', return_value=[{'id':'q','task_id':'t','state':'pending'}]):
            mobile_push.deliver_once(Mock(side_effect=UnregisteredError()))
        self.assertEqual(db.mobile_push_devices(), [])

    def test_registration_requires_session_and_logout_removes_device(self):
        import server
        from fastapi.testclient import TestClient
        from jose import jwt
        client = TestClient(server.app)
        payload = {'token': 'a-valid-device-token-123456789'}
        self.assertEqual(client.post('/ai/api/mobile/push', json=payload).status_code, 401)
        with patch.object(server, 'JWT_SECRET', 'isolated-test-secret'):
            cookie = jwt.encode({'sub': str(server.OWNER_ID), 'username': 'yh', 'exp': db.now()+3600},
                                'isolated-test-secret', algorithm='HS256')
            client.cookies.set('ai_session', cookie)
            headers = {'Origin': 'http://testserver'}
            self.assertEqual(client.post('/ai/api/mobile/push', json=payload, headers=headers).status_code, 200)
            self.assertEqual(len(db.mobile_push_devices()), 2)
            self.assertEqual(client.post('/ai/api/logout', headers=headers).status_code, 200)
            self.assertEqual(len(db.mobile_push_devices()), 1)

    def test_firebase_client_config_excluded_from_backup(self):
        import backup
        self.assertIn('google-services.json', backup.SKIP_NAMES)
