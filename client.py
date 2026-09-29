"""Shared HTTP client for the management CLI and Windows companion."""
from __future__ import annotations

import json
import os
import stat
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home() / ".config")) / "ai-manager"
CONFIG_FILE = CONFIG_DIR / "client.json"


def config():
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {"url": os.environ.get("AI_MANAGER_URL", "https://nex11.me")}


def save(values):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(values, ensure_ascii=False, indent=2))
    try:
        CONFIG_FILE.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def request(method, path, body=None, token=None, base=None):
    cfg = config()
    base = base or os.environ.get("AI_MANAGER_URL") or cfg.get("url", "https://nex11.me")
    token = token or cfg.get("token", "")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(base.rstrip("/") + path, data=data,
                                                           headers=headers, method=method), timeout=30) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:1500]
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
