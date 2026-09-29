"""Read Codex's own ChatGPT rate-limit report through its local app-server."""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time


def read(timeout=12):
    proc = subprocess.Popen(["codex", "app-server", "--listen", "stdio://"],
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
        requests = [
            {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "ai_manager", "title": "AI Manager", "version": "0.1.0"}}},
            {"method": "initialized", "params": {}},
            {"id": 2, "method": "account/rateLimits/read", "params": {}},
        ]
        for item in requests:
            proc.stdin.write(json.dumps(item) + "\n")
        proc.stdin.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                message = messages.get(timeout=max(.1, deadline - time.monotonic()))
            except queue.Empty:
                break
            if message.get("id") == 2:
                if "error" in message:
                    raise RuntimeError(str(message["error"]))
                return message.get("result", {})
        raise TimeoutError("Codex quota query timed out")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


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
