"""Windows companion: starts at user login and polls the VPS for assigned work."""
from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

from client import CONFIG_DIR, config, request, save
from runner import cli_command, TaskProgress, PROGRESS_INSTRUCTION, clean_output
import antigravity
import backup
import environment
import git_sync

_ACTIVE_TASK_ID: str | None = None


def api(method, path, body=None):
    cfg = config()
    return request(method, path, body, token=cfg["machine_token"], base=cfg["url"])


def event(task_id, kind, message):
    api("POST", f"/ai/api/agent/tasks/{task_id}/events", {"kind": kind, "message": message[:40000]})


def progress(task_id, **fields):
    api("POST", f"/ai/api/agent/tasks/{task_id}/progress", fields)


def run_one(task, provider, prompt, thread=None):
    task_id = task["id"]
    cwd = task["cwd"]
    command = cli_command(provider, cwd, thread,
                          task.get(f"{provider}_model"), task.get(f"{provider}_effort"), plan_only=bool(task.get("plan_only")))
    event(task_id, "start", f"啟動 {provider}；工作目錄：{cwd}")
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    prompt += PROGRESS_INSTRUCTION
    reporter = TaskProgress(lambda message: event(task_id, "progress", message))
    payload = prompt if provider == "codex" else json.dumps(
        {"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    proc.stdin.write(payload)
    proc.stdin.close()
    lines = queue.Queue()

    def reader(pipe, name):
        for line in pipe:
            lines.put((name, line))
        lines.put((name, ""))

    threading.Thread(target=reader, args=(proc.stdout, "stdout"), daemon=True).start()
    threading.Thread(target=reader, args=(proc.stderr, "stderr"), daemon=True).start()
    closed, output, errors = set(), [], []
    failed = False
    last_heartbeat = 0
    while len(closed) < 2 or proc.poll() is None:
        try:
            stream, line = lines.get(timeout=1)
        except queue.Empty:
            stream, line = None, None
        if line == "":
            closed.add(stream)
        elif line:
            if stream == "stderr":
                errors.append(line)
                event(task_id, "diagnostic", line.rstrip())
            else:
                try:
                    item = json.loads(line)
                    reporter.consume(item, provider)
                    if provider == "codex":
                        thread = item.get("thread_id") or thread
                        if item.get("type") == "item.completed" and item.get("item", {}).get("type") == "agent_message":
                            output.append(item["item"].get("text", ""))
                        if item.get("type") == "turn.failed":
                            failed = True
                            errors.append(json.dumps(item.get("error", item), ensure_ascii=False))
                    else:
                        thread = item.get("conversation_id") or item.get("result", {}).get("conversation_id") or thread
                        if item.get("event") == "result":
                            output.append(item["result"].get("response", ""))
                            if item["result"].get("status") != "SUCCESS":
                                failed = True
                                errors.append(item["result"].get("error", "Unknown error"))
                    if thread:
                        progress(task_id, **{f"thread_{provider}": thread})
                    if item.get("type") in {"turn.completed", "turn.failed"} or item.get("event") == "result":
                        event(task_id, "result", json.dumps(item, ensure_ascii=False)[:40000])
                except (ValueError, TypeError, KeyError):
                    event(task_id, "raw", line.rstrip())
        if time.time() - last_heartbeat > 15:
            state = api("GET", f"/ai/api/agent/tasks/{task_id}")
            if state["status"] != "running":
                proc.terminate()
                raise RuntimeError("Task canceled")
            event(task_id, "heartbeat", "")
            last_heartbeat = time.time()
    code = proc.wait()
    proc.stdout.close()
    proc.stderr.close()
    if code != 0 or failed:
        raise RuntimeError("".join(errors)[-5000:] or f"{provider} exited with code {code}")
    return clean_output("\n".join(output)), thread


def perform(task):
    global _ACTIVE_TASK_ID
    task_id = task["id"]
    _ACTIVE_TASK_ID = task_id
    try:
        _perform_inner(task)
    finally:
        _ACTIVE_TASK_ID = None


def _perform_inner(task):
    task_id = task["id"]
    cwd = task["cwd"]
    if not Path(cwd).is_dir():
        raise RuntimeError(f"Directory missing: {cwd}")
    if task.get("provider") == "agy" and task.get("plan_id"):
        sync_branch = (task.get("sync_branch") or "").strip()
        effective_prompt = task["prompt"]
        is_control_slash = antigravity.is_control_slash_command(effective_prompt)
        if sync_branch and not is_control_slash:
            pre = git_sync.prepare_sync_state(cwd, sync_branch, task["plan_id"])
            api("POST", f"/ai/api/agent/tasks/{task_id}/sync", {
                "sync_head_before": pre.get("head_sha"),
                "sync_status": pre.get("status"),
            })
            event(task_id, "git_sync", f"前置同步：{pre.get('status')}（分支 {sync_branch}）")
            if pre.get("needs_ai_merge"):
                effective_prompt = antigravity.prepend_context_preserving_slash(
                    effective_prompt, git_sync.build_pre_merge_prompt(pre)
                )
        settings = {
            "agy_model": task.get("agy_model"),
            "agy_effort": task.get("agy_effort"),
            "plan_only": bool(task.get("plan_only")),
        }
        backend = antigravity.RemoteACPBackend(task_id, api)
        output, session_id = antigravity.run(task_id, effective_prompt, cwd, task.get("thread_agy"), settings, backend=backend)
        if session_id:
            progress(task_id, thread_agy=session_id)
        if sync_branch and not settings["plan_only"] and not is_control_slash:
            label = f"ai-sync: [{task.get('plan_title') or task['plan_id']}] step {task.get('step_seq') or ''} {task.get('step_title') or ''}".strip()
            post = git_sync.commit_and_push_sync(cwd, sync_branch, label)
            api("POST", f"/ai/api/agent/tasks/{task_id}/sync", {
                "sync_head_after": post.get("head_sha"),
                "sync_status": post.get("status"),
            })
            event(task_id, "git_sync", f"完成同步：{post.get('status')}（HEAD {(post.get('head_sha') or '')[:7]}）")
        api("POST", f"/ai/api/agent/tasks/{task_id}/finish",
            {"status": "delivered", "output": output, "phase": "done"})
        return
    if task["phase"] == "work":
        event(task_id, "environment", json.dumps(environment.manifest(cwd), ensure_ascii=False))
    if task["backup"] and task["phase"] == "work" and not task["github_url"]:
        url, skipped, count = backup.snapshot(task_id, cwd, "before")
        progress(task_id, github_url=url)
        event(task_id, "backup", f"工作前備份：{url}；{count} 個檔案；排除 {len(skipped)} 個")
        if skipped:
            event(task_id, "backup_excluded", "\n".join(skipped[:1000]))
    comments = api("GET", f"/ai/api/agent/tasks/{task_id}/comments")
    changes = "\n".join(json.loads(e["message"])["text"] for e in comments)
    shared = environment.manifest(cwd)
    rule_paths = ", ".join(rule["path"] for rule in shared["rules"]) or "none"
    skill_names = ", ".join(skill["name"] for skill in shared["skills"]) or "none"
    prompt = (f"Task ID: {task_id}\n{task['prompt']}\nLater user updates:\n{changes or '(none)'}\n"
              f"Shared AGENTS.md rules: {rule_paths}\nShared project skills: {skill_names}\n"
              "Inspect actual state before acting. Avoid repeating external operations.")
    if task.get("plan_only"):
        prompt += " Do not modify files or perform external write operations."
    phase = task["phase"]
    output = task["output"]
    if task["discussion"] and phase == "work":
        result, _ = run_one(task, "codex", prompt + "\nPlan only; do not modify files.", task["thread_codex"])
        output = result
        progress(task_id, output=output, phase="agy_plan")
        phase = "agy_plan"
    if task["discussion"] and phase == "agy_plan":
        result, _ = run_one(task, "agy", prompt + "\nAnalyze independently. Plan only; do not modify files.",
                            task["thread_agy"])
        output += "\n\nAntigravity independent analysis:\n" + result
        progress(task_id, output=output, phase="codex_compare")
        phase = "codex_compare"
    if task["discussion"] and phase == "codex_compare":
        result, _ = run_one(task, "codex", prompt + "\nRead both analyses. If they agree, find gaps. "
                            "If they differ, state testable points. Plan only; do not edit.\n" + output,
                            task["thread_codex"])
        output += "\n\nCodex response:\n" + result
        progress(task_id, output=output, phase="agy_response")
        phase = "agy_response"
    if task["discussion"] and phase == "agy_response":
        result, _ = run_one(task, "agy", prompt + "\nRespond to Codex's critique using evidence. "
                            "State uncertainty. Plan only; do not edit.\n" + output, task["thread_agy"])
        output += "\n\nAntigravity response:\n" + result
        progress(task_id, output=output, phase="synthesis")
        phase = "synthesis"
    if task["discussion"] and phase == "synthesis":
        final_instruction = ("Produce the final feasible plan only; do not edit files." if task.get("plan_only") else
                             "Then execute and test.")
        result, _ = run_one(task, "codex", prompt + "\nCompare both views, verify disagreements, "
                            + final_instruction + " Discussion:\n" + output, task["thread_codex"])
        output += "\n\nDecision and execution:\n" + result
        progress(task_id, output=output, phase="review")
        phase = "review"
    if not task["discussion"] and phase == "work":
        provider = "agy" if task["provider"] == "agy" else "codex"
        result, _ = run_one(task, provider, prompt, task[f"thread_{provider}"])
        output = result
        progress(task_id, output=output, phase="review")
        phase = "review"
    if task["review"] and phase == "review":
        review, _ = run_one(task, "codex", prompt + "\nReview actual changes; do not edit. Report:\n" + output)
        output += "\n\nCodex review:\n" + review
    if task["backup"]:
        try:
            url, skipped, count = backup.snapshot(task_id, cwd, "after")
            event(task_id, "backup", f"工作後備份：{url}；{count} 個檔案；排除 {len(skipped)} 個")
            if skipped:
                event(task_id, "backup_excluded", "\n".join(skipped[:1000]))
        except Exception as exc:
            api("POST", f"/ai/api/agent/tasks/{task_id}/finish",
                {"status": "upload_pending", "output": output, "error": str(exc),
                 "resume_at": int(time.time()) + 300, "phase": "backup_after"})
            return
    api("POST", f"/ai/api/agent/tasks/{task_id}/finish",
        {"status": "waiting_review" if task["review"] else "delivered", "output": output, "phase": "done"})


def send_heartbeat(cfg: dict):
    roots = cfg.get("workspace_roots") or []
    tools = git_sync.check_tools()
    workspaces = git_sync.scan_workspaces(roots) if roots else []
    api("POST", "/ai/api/agent/heartbeat", {
        "platform": tools.get("platform", ""),
        "tools": tools,
        "workspace_roots": roots,
        "workspaces": workspaces,
        "active_task_id": _ACTIVE_TASK_ID,
    })


def _heartbeat_loop():
    while True:
        try:
            send_heartbeat(config())
        except Exception as exc:
            print(f"Heartbeat error: {exc}", file=sys.stderr)
        time.sleep(15)


def main():
    parser = argparse.ArgumentParser(description="AI Manager machine companion")
    parser.add_argument("--name", help="Machine name, e.g. windows")
    parser.add_argument("--token", help="Pairing token from taskctl add-machine")
    parser.add_argument("--url", help="Server origin")
    parser.add_argument("--roots", help="Comma-separated workspace root directories to scan for Git repos")
    parser.add_argument("--check", action="store_true", help="Print local tool health and discovered workspaces, then exit")
    parser.add_argument("--configure-only", action="store_true")
    args = parser.parse_args()
    cfg = config()
    if args.name:
        cfg["machine_name"] = args.name
    if args.token:
        cfg["machine_token"] = args.token
    if args.url:
        cfg["url"] = args.url
    if args.roots is not None:
        cfg["workspace_roots"] = [item.strip() for item in args.roots.split(",") if item.strip()]
    if args.check:
        report = {
            "machine": cfg.get("machine_name"),
            "workspace_roots": cfg.get("workspace_roots") or [],
            "health": git_sync.check_tools(),
            "workspaces": git_sync.scan_workspaces(cfg.get("workspace_roots") or []),
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    if not cfg.get("machine_token") or not cfg.get("machine_name"):
        parser.error("First start requires --name and --token")
    save(cfg)
    if args.configure_only:
        return
    sys.stderr = open(CONFIG_DIR / "agent.log", "a", encoding="utf-8", buffering=1)
    threading.Thread(target=_heartbeat_loop, daemon=True).start()
    while True:
        try:
            task = api("POST", "/ai/api/agent/claim", {})
            if task:
                try:
                    perform(task)
                except Exception as exc:
                    message = str(exc)
                    try:
                        api("POST", f"/ai/api/agent/tasks/{task['id']}/finish",
                            {"status": "waiting_quota" if "quota" in message.lower() or "rate limit" in message.lower() else "paused",
                             "error": message, "resume_at": int(time.time()) + 300})
                    except Exception:
                        print(f"Task {task['id']}: {message}", file=sys.stderr)
        except Exception as exc:
            print(f"Agent connection: {exc}", file=sys.stderr)
        time.sleep(5)


if __name__ == "__main__":
    main()
