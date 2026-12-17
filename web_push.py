"""VAPID Web Push notifications for mobile/desktop PWA."""
from __future__ import annotations

import base64
import json
import os
import threading
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import db

_vapid_lock = threading.Lock()
VAPID_SUBJECT = os.environ.get("AI_MANAGER_VAPID_SUBJECT", "mailto:admin@nex11.me")


def _vapid_path() -> Path:
    return Path(db.DATA_DIR) / "vapid.json"


def _generate_vapid_keys() -> dict:
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    public_b64 = base64.urlsafe_b64encode(public_raw).rstrip(b"=").decode("ascii")
    return {"public_key": public_b64, "private_pem": private_pem}


def get_vapid_keys() -> dict:
    with _vapid_lock:
        path = _vapid_path()
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("public_key") and data.get("private_pem"):
                return data
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        keys = _generate_vapid_keys()
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(keys, ensure_ascii=False, indent=2).encode("utf-8"))
        finally:
            os.close(fd)
        return keys


def public_key() -> str:
    return get_vapid_keys()["public_key"]


def send_one(subscription: dict, payload: dict) -> tuple[bool, str | None, bool]:
    """Send one push notification. Returns (ok, error_message, expired)."""
    try:
        from pywebpush import WebPushException, webpush
    except ImportError as exc:
        return False, f"pywebpush unavailable: {exc}", False

    keys = get_vapid_keys()
    sub_info = {
        "endpoint": subscription["endpoint"],
        "keys": {
            "p256dh": subscription["p256dh"],
            "auth": subscription["auth"],
        },
    }
    try:
        webpush(
            subscription_info=sub_info,
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=keys["private_pem"],
            vapid_claims={"sub": VAPID_SUBJECT},
            ttl=3600,
        )
        return True, None, False
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        expired = status in {404, 410}
        return False, f"HTTP {status}: {exc}" if status else str(exc), expired
    except Exception as exc:
        return False, str(exc), False


def deliver_all(title: str, body: str, url: str = "/ai/", tag: str = "ai-manager") -> dict:
    subs = db.list_web_push_subscriptions()
    if not subs:
        return {"sent": 0, "failed": 0, "removed": 0}
    payload = {
        "title": title,
        "body": body,
        "url": url,
        "tag": tag,
    }
    sent = failed = removed = 0
    for sub in subs:
        ok, err, expired = send_one(sub, payload)
        if ok:
            sent += 1
            db.mark_web_push_result(sub["endpoint"], True)
        elif expired:
            removed += 1
            db.delete_web_push_subscription(sub["endpoint"])
        else:
            failed += 1
            db.mark_web_push_result(sub["endpoint"], False, err)
    return {"sent": sent, "failed": failed, "removed": removed}


def notify_all(title: str, body: str, url: str = "/ai/", tag: str = "ai-manager"):
    """Fire-and-forget push notification delivery in a background thread."""
    if not db.list_web_push_subscriptions():
        return
    threading.Thread(
        target=deliver_all,
        args=(title, body, url, tag),
        daemon=True,
    ).start()
