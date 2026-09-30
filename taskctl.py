"""Human management CLI. Works on Ubuntu and Windows with Python 3.10+."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import webbrowser

from client import config, request, save


def main():
    p = argparse.ArgumentParser(prog="taskctl", description="Codex / Antigravity task manager")
    p.add_argument("--url", help="Server origin, e.g. https://nex11.me")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("login")
    create = sub.add_parser("create")
    create.add_argument("title")
    create.add_argument("prompt")
    create.add_argument("--machine", default="vps")
    create.add_argument("--ai", choices=["codex", "agy", "both"], default="codex")
    create.add_argument("--codex-model", help="Codex model ID, e.g. gpt-6-sol")
    create.add_argument("--codex-effort", choices=["none", "low", "medium", "high", "xhigh", "max"])
    create.add_argument("--agy-model", help="Antigravity model ID")
    create.add_argument("--agy-effort", choices=["low", "medium", "high", "max"])
    create.add_argument("--cwd", required=True)
    create.add_argument("--discussion", action="store_true")
    create.add_argument("--review", action="store_true")
    create.add_argument("--no-backup", action="store_true", help="For research-only tasks without file changes")
    sub.add_parser("list")
    sub.add_parser("machines")
    add_machine = sub.add_parser("add-machine")
    add_machine.add_argument("name")
    disable_machine = sub.add_parser("disable-machine")
    disable_machine.add_argument("name")
    for name in ("show", "events", "cancel", "resume", "approve"):
        command = sub.add_parser(name)
        command.add_argument("id")
    comment = sub.add_parser("comment")
    comment.add_argument("id")
    comment.add_argument("text")
    args = p.parse_args()
    base = args.url or os.environ.get("AI_MANAGER_URL") or config().get("url", "https://nex11.me")
    if args.command == "login":
        auth = request("POST", "/ai/api/device/start", {}, base=base)
        url = base.rstrip("/") + "/ai/#devices"
        print(f"在已登入的網頁開啟 {url}，輸入驗證碼 {auth['code']}")
        webbrowser.open(url)
        for _ in range(120):
            time.sleep(5)
            state = request("POST", f"/ai/api/device/{auth['code']}/status",
                            {"token": auth["token"]}, base=base)
            if state["approved"]:
                cfg = config()
                cfg.update({"url": base, "token": auth["token"]})
                save(cfg)
                print("CLI 已登入")
                return
        raise RuntimeError("驗證碼已過期")
    if args.command == "create":
        result = request("POST", "/ai/api/tasks", {"title": args.title, "prompt": args.prompt,
            "machine": args.machine, "provider": args.ai, "cwd": args.cwd,
            "codex_model": args.codex_model, "codex_effort": args.codex_effort,
            "agy_model": args.agy_model, "agy_effort": args.agy_effort,
            "discussion": args.discussion or args.ai == "both", "review": args.review,
            "backup": not args.no_backup}, base=base)
    elif args.command == "list":
        result = request("GET", "/ai/api/tasks", base=base)
    elif args.command == "machines":
        result = request("GET", "/ai/api/machines", base=base)
    elif args.command == "add-machine":
        result = request("POST", "/ai/api/machines", {"name": args.name}, base=base)
    elif args.command == "disable-machine":
        result = request("POST", f"/ai/api/machines/{args.name}/disable", {}, base=base)
    elif args.command in {"show", "events"}:
        result = request("GET", f"/ai/api/tasks/{args.id}" + ("/events" if args.command == "events" else ""), base=base)
    elif args.command in {"cancel", "resume", "approve"}:
        result = request("POST", f"/ai/api/tasks/{args.id}/{args.command}", {}, base=base)
    else:
        result = request("POST", f"/ai/api/tasks/{args.id}/comments", {"text": args.text}, base=base)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, KeyboardInterrupt) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
