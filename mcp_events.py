"""MCP webhook subscriptions and Standard Webhooks delivery, without AI API calls."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import secrets
import socket
import ssl
from datetime import datetime, timezone
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool

import db

EVENT_NAMES = {
    'project.stage_completed': 'A ChatGPT-coordinated project stage finished. Read get_project, evaluate the result and select verified models/effort before dispatching the next stage under the saved authorization.',
    'project.needs_attention': 'A ChatGPT-coordinated project needs attention. Read current state before a bounded retry or asking the user.',
    'project.completed': 'The ChatGPT-coordinated project passed review and completed. Read the results and report them; autonomous completion is not human acceptance.'
}


class CallbackError(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__('Callback verification failed')


def definitions():
    fields = {'project_id': {'type': 'string'}, 'title': {'type': 'string'},
              'status': {'type': 'string'}, 'version': {'type': 'integer'},
              'stage_id': {'type': ['string', 'null']}, 'summary': {'type': 'string'}, 'url': {'type': 'string'}}
    return {'events': [{'name': name, 'description': description, 'delivery': ['webhook'],
                       'inputSchema': {'type': 'object', 'properties': {'project_id': {'type': 'string', 'description': 'Omit to watch all current and future projects.'}}, 'additionalProperties': False},
                       'payloadSchema': {'type': 'object', 'properties': fields, 'required': list(fields), 'additionalProperties': False}}
                      for name, description in EVENT_NAMES.items()]}


def signing_key(secret):
    try:
        if not isinstance(secret, str) or not secret.startswith('whsec_'):
            raise ValueError()
        key = base64.b64decode(secret[6:], validate=True)
        if not 24 <= len(key) <= 64:
            raise ValueError()
        return key
    except (ValueError, TypeError):
        raise ValueError('Signing secret must be whsec_ followed by base64 of 24–64 bytes') from None


def signed_headers(subscription, event_id, body, timestamp=None):
    timestamp = db.now() if timestamp is None else timestamp
    message = event_id.encode() + b'.' + str(timestamp).encode() + b'.' + body
    keys = [subscription['secret']]
    if subscription.get('old_secret') and (subscription.get('rotation_until') or 0) > db.now():
        keys.append(subscription['old_secret'])
    signatures = ['v1,' + base64.b64encode(hmac.new(signing_key(key), message, hashlib.sha256).digest()).decode() for key in keys]
    return {'Content-Type': 'application/json', 'webhook-id': event_id,
            'webhook-timestamp': str(timestamp), 'webhook-signature': ' '.join(signatures),
            'X-MCP-Subscription-Id': subscription['id']}


def destination(url):
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in url):
        raise CallbackError('invalid_url')
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError()
        port = parsed.port or 443
        if port != 443:
            raise ValueError()
    except ValueError:
        raise CallbackError('invalid_url') from None
    return parsed


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Resolve once, reject every non-public address, then connect to a checked IP."""
    def connect(self):
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not addresses:
            raise CallbackError('invalid_address')
        for _, _, _, _, address in addresses:
            ip = ipaddress.ip_address(address[0])
            mapped = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) else None
            if not ip.is_global or mapped and not mapped.is_global:
                raise CallbackError('private_address')
        family, socktype, proto, _, address = addresses[0]
        raw = socket.socket(family, socktype, proto)
        raw.settimeout(self.timeout)
        try:
            raw.connect(address)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def webhook_post(url, body, headers):
    if len(body) > 262144:
        raise CallbackError('payload_too_large')
    parsed = destination(url)
    connection = PinnedHTTPSConnection(parsed.hostname, parsed.port or 443, timeout=10, context=ssl.create_default_context())
    try:
        path = parsed.path or '/'
        if parsed.query:
            path += '?' + parsed.query
        connection.request('POST', path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(65537)
    finally:
        connection.close()


def validate_params(params, require_secret):
    if not isinstance(params, dict) or params.get('name') not in EVENT_NAMES:
        raise ValueError('Unknown event')
    arguments = params.get('arguments', {})
    if not isinstance(arguments, dict) or set(arguments) - {'project_id'}:
        raise ValueError('Only project_id is supported as a filter')
    if 'project_id' in arguments and (not isinstance(arguments['project_id'], str) or not db.project_exists(arguments['project_id'])):
        raise ValueError('Unknown project')
    delivery = params.get('delivery', {})
    if not isinstance(delivery, dict) or delivery.get('mode') != 'webhook':
        raise ValueError('Only webhook delivery is supported')
    destination(delivery.get('url'))
    if require_secret:
        signing_key(delivery.get('secret'))
    return arguments, delivery


def subscribe(principal, params):
    arguments, delivery = validate_params(params, True)
    if params.get('cursor') is not None:
        raise ValueError('These events do not support replay; cursor must be null')
    ttl = params.get('ttlMs', 86400000)
    if ttl is None:
        ttl = 86400000
    if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl <= 0:
        raise ValueError('ttlMs must be positive')
    expiration = db.now() + max(60, min(ttl // 1000, 7 * 86400))
    sub_id = db.subscription_identity(*principal, params['name'], arguments, delivery['url'])
    cached = db.verified_callback(principal, delivery['url'], delivery['secret'])
    if not cached:
        challenge = secrets.token_urlsafe(32)
        body = json.dumps({'type': 'verification', 'challenge': challenge}, separators=(',', ':')).encode()
        sub = {'id': sub_id, 'secret': delivery['secret']}
        try:
            status, reply = webhook_post(delivery['url'], body, signed_headers(sub, 'msg_verification_' + secrets.token_hex(16), body))
            echoed = json.loads(reply).get('challenge')
            if not 200 <= status < 300 or not isinstance(echoed, str) or not secrets.compare_digest(challenge, echoed):
                raise CallbackError('challenge_failed')
        except CallbackError:
            raise
        except (TimeoutError, socket.timeout):
            raise CallbackError('timeout') from None
        except Exception:
            raise CallbackError('challenge_failed') from None
    db.save_subscription(sub_id, principal, params, expiration, cached['verified_at'] if cached else None)
    return {'id': sub_id, 'refreshBefore': datetime.fromtimestamp(expiration, timezone.utc).isoformat(), 'cursor': None, 'truncated': False}


def unsubscribe(principal, params):
    arguments, delivery = validate_params(params, False)
    db.stop_subscription(db.subscription_identity(*principal, params['name'], arguments, delivery['url']), principal)
    return {}


def deliver_one():
    delivery = db.claim_webhook()
    if not delivery:
        return False
    subscription = db.active_subscription(delivery['subscription_id'])
    if not subscription:
        db.finish_webhook(delivery, 410)
        return True
    try:
        body = delivery['body'].encode()
        status, _ = webhook_post(subscription['url'], body, signed_headers(subscription, delivery['event_id'], body))
        db.finish_webhook(delivery, status)
    except Exception as exc:
        # Keep URLs, callback bodies and secrets out of diagnostics.
        db.finish_webhook(delivery, error=exc.reason if isinstance(exc, CallbackError) else type(exc).__name__)
    return True


async def delivery_loop():
    while True:
        try:
            worked = await run_in_threadpool(deliver_one)
        except Exception:
            worked = False
        await asyncio.sleep(0.1 if worked else 2)
