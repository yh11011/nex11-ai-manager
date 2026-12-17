"""FCM delivery, isolated from task execution. Never changes task lifecycle."""
import asyncio
import hashlib
import logging
import os

import db

logger = logging.getLogger(__name__)


def configured():
    return bool(os.environ.get('AI_MANAGER_FIREBASE_CREDENTIALS'))


def send(token, task_id, event_id=None, subscription_id=None):
    import firebase_admin
    from firebase_admin import credentials, messaging
    try:
        app = firebase_admin.get_app('mobile')
    except ValueError:
        app = firebase_admin.initialize_app(credentials.Certificate(
            os.environ['AI_MANAGER_FIREBASE_CREDENTIALS']), options={'httpTimeout': 10}, name='mobile')
    # Generic text keeps task content off lock screens and outside Firebase.
    messaging.send(messaging.Message(
        token=token,
        data={'extra_task_id': task_id, 'event_id': event_id or task_id, 'subscription_id': subscription_id or ''},
        android=messaging.AndroidConfig(priority='high', ttl=300),
    ), app=app)


def deliver_once(sender=send):
    events = db.mobile_attention_items()
    for device in db.mobile_push_devices():
        for event in events:
            if not db.mobile_delivery_due(device['token'], event['event_id']):
                continue
            if not db.one('SELECT token FROM mobile_push_devices WHERE token=? AND session_hash=? AND expires_at>?',
                          (device['token'], device['session_hash'], db.now())):
                break
            try:
                sender(device['token'], event['task_id'], event['event_id'],
                       hashlib.sha256((device['session_hash'] + device['token']).encode()).hexdigest())
            except Exception as exc:
                if type(exc).__name__ == 'UnregisteredError':
                    db.delete_mobile_push_token(device['token'])
                    break
                logger.warning('Mobile push delivery failed (%s)', type(exc).__name__)
                db.mobile_delivery_result(device['token'], event['event_id'], False)
            else:
                db.mobile_delivery_result(device['token'], event['event_id'], True)


async def delivery_loop():
    while True:
        if configured():
            try:
                await asyncio.to_thread(deliver_once)
            except Exception as exc:
                logger.warning('Mobile push scan failed (%s)', type(exc).__name__)
        await asyncio.sleep(5)
