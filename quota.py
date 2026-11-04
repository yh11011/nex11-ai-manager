"""Read Codex's own ChatGPT rate-limit report through its local app-server."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time


def request(method, params=None, timeout=12):
    from cli_paths import resolve
    proc = subprocess.Popen(resolve([os.environ.get("AI_MANAGER_CODEX_BIN") or "codex", "app-server", "--listen", "stdio://"]),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, bufsize=1)
    messages = queue.Queue()

    def reader():
        for line in proc.stdout:
            try:
                messages.put(json.loads(line))
            except ValueError:
                continue

    threading.Thread(target=reader, daemon=True).start()
    try:
        deadline = time.monotonic() + timeout

        def send(item):
            proc.stdin.write(json.dumps(item) + "\n")
            proc.stdin.flush()

        def receive(request_id):
            while time.monotonic() < deadline:
                try:
                    message = messages.get(timeout=max(.1, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if message.get("id") == request_id:
                    if "error" in message:
                        raise RuntimeError(str(message["error"]))
                    return message.get("result", {})
            raise TimeoutError(f"Codex {method} query timed out")

        send({"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "ai_manager", "title": "AI Manager", "version": "0.1.0"}}})
        receive(1)
        send({"method": "initialized", "params": {}})
        send({"id": 2, "method": method, "params": params or {}})
        return receive(2)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


def read(timeout=12):
    return request("account/rateLimits/read", timeout=timeout)


def models(timeout=12):
    items = []
    cursor = None
    seen = set()
    deadline = time.monotonic() + timeout
    while True:
        params = {"limit": 100, "includeHidden": False}
        if cursor:
            params["cursor"] = cursor
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Codex model/list query timed out")
        result = request("model/list", params, timeout=remaining)
        items.extend(result.get("data") or [])
        cursor = result.get("nextCursor")
        if not cursor:
            return items
        if cursor in seen:
            raise RuntimeError("Codex model/list returned a repeated cursor")
        seen.add(cursor)


def next_reset(report):
    limits = report.get("rateLimitsByLimitId") or {"default": report.get("rateLimits") or {}}
    candidates = []
    for bucket in limits.values():
        for name in ("primary", "secondary"):
            window = bucket.get(name) or {}
            when = window.get("resetsAt")
            if when and window.get("usedPercent", 0) >= 99 and when > time.time():
                candidates.append(int(when))
    return min(candidates) if candidates else None
