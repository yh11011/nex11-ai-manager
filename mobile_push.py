"""FCM delivery, isolated from task execution. Never changes task lifecycle."""
import asyncio
import json
import logging
import os

import db

logger = logging.getLogger(__name__)


def configured():
    return bool(os.environ.get('AI_MANAGER_FIREBASE_CREDENTIALS'))


def attention_events(requests):
    grouped = {}
    for request in requests:
        grouped.setdefault(request['task_id'], []).append((request['id'], request['state']))
    return {task_id: json.dumps(sorted(items)) for task_id, items in grouped.items()}


def send(token, task_id):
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
        notification=messaging.Notification(title='AI 任務需要你處理', body='點擊查看問題或送達狀態，回答後讓任務接續。'),
        data={'extra_task_id': task_id},
        android=messaging.AndroidConfig(priority='high', ttl=300,
            notification=messaging.AndroidNotification(channel_id='ai_questions', tag=task_id)),
    ), app=app)


def deliver_once(sender=send):
    events = attention_events(db.mobile_attention_requests())
    for device in db.mobile_push_devices():
        previous = json.loads(device['signatures'])
        saved = {key: value for key, value in previous.items() if key in events}
        for task_id, signature in events.items():
            if previous.get(task_id) == signature:
                continue
            try:
                sender(device['token'], task_id)
            except Exception as exc:
                if type(exc).__name__ == 'UnregisteredError':
                    db.delete_mobile_push_token(device['token'])
                    break
                # Do not log tokens, credentials or task content.
                logger.warning('Mobile push delivery failed (%s)', type(exc).__name__)
            else:
                saved[task_id] = signature
        db.save_mobile_push_state(device['token'], saved)


async def delivery_loop():
    while True:
        if configured():
            try:
                await asyncio.to_thread(deliver_once)
            except Exception as exc:
                logger.warning('Mobile push scan failed (%s)', type(exc).__name__)
        await asyncio.sleep(5)
