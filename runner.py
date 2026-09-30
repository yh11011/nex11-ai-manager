"""Execute one durable task; scheduler runs this in an independent systemd unit."""
from __future__ import annotations

import json
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import db
import quota
import backup
import environment

QUOTA_WORDS = ("rate limit", "rate_limit", "usage limit", "quota exceeded", "额度", "額度")
CODEX_ITEM_LABELS = {
    "command_execution": "執行命令", "file_change": "修改檔案", "mcp_tool_call": "呼叫工具",
    "web_search": "搜尋網路", "plan": "更新計畫",
}


def codex_progress(item):
    kind = item.get("type")
    if kind == "turn.started":
        return "Codex 回合開始"
    if kind not in {"item.started", "item.completed"}:
        return None
    detail = item.get("item") or {}
    label = CODEX_ITEM_LABELS.get(detail.get("type"))
    if not label:
        return None
    if kind == "item.started":
        return label + "中"
    status = detail.get("status")
    return label + (f"完成（{status}）" if status and status != "completed" else "完成")


def append(task_id: str, kind: str, message: str):
    db.event(task_id, kind, message)


def updated(task_id: str, **fields):
    for _ in range(5):
        row = db.one("SELECT version FROM tasks WHERE id=?", (task_id,))
        try:
            return db.update(task_id, row["version"], **fields)
        except ValueError:
            time.sleep(.05)
    raise RuntimeError("Task state changed repeatedly")


def cli_command(provider: str, cwd: str, thread_id: str | None,
                model: str | None = None, effort: str | None = None):
    if provider == "codex":
        if thread_id:
            command = ["codex", "exec", "resume", "--json", "--dangerously-bypass-approvals-and-sandbox"]
        else:
            command = ["codex", "exec", "--json", "--dangerously-bypass-approvals-and-sandbox",
                       "--skip-git-repo-check", "-C", cwd]
        if model:
            command += ["--model", model]
        if effort:
            command += ["--config", f'model_reasoning_effort="{effort}"']
        if thread_id:
            command += [thread_id]
        command += ["-"]
        return command
    command = ["agy", "--input-format", "stream-json", "--output-format", "stream-json",
               "--dangerously-skip-permissions"]
    if model:
        command += ["--model", model]
    if effort:
        command += ["--effort", effort]
    if thread_id:
        command += ["--conversation", thread_id]
    return command


def run_ai(task_id: str, provider: str, prompt: str, cwd: str, thread_id: str | None = None):
    settings = db.one("SELECT codex_model,codex_effort,agy_model,agy_effort FROM tasks WHERE id=?", (task_id,))
    command = cli_command(provider, cwd, thread_id,
                          settings[f"{provider}_model"], settings[f"{provider}_effort"])
    if not shutil.which(command[0]):
        raise RuntimeError(f"{command[0]} is not installed")
    append(task_id, "start", f"啟動 {provider}；工作目錄：{cwd}")
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    payload = prompt if provider == "codex" else json.dumps(
        {"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    proc.stdin.write(payload)
    proc.stdin.close()
    lines: queue.Queue[tuple[str, str]] = queue.Queue()

    def read_pipe(pipe, name):
        for line in pipe:
            lines.put((name, line))
        lines.put((name, ""))

    threading.Thread(target=read_pipe, args=(proc.stdout, "stdout"), daemon=True).start()
    threading.Thread(target=read_pipe, args=(proc.stderr, "stderr"), daemon=True).start()
    closed = set()
    text_parts = []
    errors = []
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
                append(task_id, "diagnostic", line.rstrip())
            else:
                try:
                    item = json.loads(line)
                    if provider == "codex":
                        progress_message = codex_progress(item)
                        if progress_message:
                            append(task_id, "progress", progress_message)
                        if item.get("type") == "thread.started":
                            thread_id = item.get("thread_id") or thread_id
                            if thread_id:
                                updated(task_id, thread_codex=thread_id)
                        if item.get("type") == "item.completed" and item.get("item", {}).get("type") == "agent_message":
                            text_parts.append(item["item"].get("text", ""))
                        if item.get("type") == "turn.failed":
                            failed = True
                            errors.append(json.dumps(item.get("error", item), ensure_ascii=False))
                    else:
                        thread_id = item.get("conversation_id") or item.get("result", {}).get("conversation_id") or thread_id
                        if thread_id:
                            updated(task_id, thread_agy=thread_id)
                        if item.get("event") == "result":
                            result = item["result"]
                            text_parts.append(result.get("response", ""))
                            if result.get("status") != "SUCCESS":
                                failed = True
                                errors.append(result.get("error") or result.get("status", "Unknown error"))
                    if item.get("type") in {"turn.completed", "turn.failed"} or item.get("event") == "result":
                        append(task_id, "result", json.dumps(item, ensure_ascii=False)[:40000])
                except (json.JSONDecodeError, KeyError, TypeError):
                    append(task_id, "raw", line.rstrip())
        if time.time() - last_heartbeat > 15:
            if not db.heartbeat(task_id, f"runner:{task_id}"):
                proc.terminate()
                raise RuntimeError("Task canceled or lease lost")
            last_heartbeat = time.time()
            row = db.one("SELECT status,version FROM tasks WHERE id=?", (task_id,))
            if row["status"] == "canceled":
                proc.terminate()
                raise RuntimeError("Task canceled")
    code = proc.wait()
    proc.stdout.close()
    proc.stderr.close()
    output = "\n".join(part for part in text_parts if part)
    error = "".join(errors)[-12000:]
    if code != 0 or failed:
        raise RuntimeError(error or f"{provider} exited with code {code}")
    return output, thread_id


def task_prompt(task_id: str, base: str, extra: str = ""):
    row = db.one("SELECT cwd,plan_only FROM tasks WHERE id=?", (task_id,))
    shared = environment.manifest(row["cwd"])
    rule_paths = ", ".join(rule["path"] for rule in shared["rules"]) or "none"
    skill_names = ", ".join(skill["name"] for skill in shared["skills"]) or "none"
    comments = db.many("SELECT message FROM events WHERE task_id=? AND kind='comment' ORDER BY id", (task_id,))
    latest = "\n".join(json.loads(row["message"])["text"] for row in comments)
    return (f"Task ID: {task_id}\nOriginal request:\n{base}\n\n"
            f"Later user updates:\n{latest or '(none)'}\n\nShared AGENTS.md rules: {rule_paths}\n"
            f"Shared project skills: {skill_names}\n{extra}\n"
            "Before acting, inspect the actual state and avoid repeating completed external operations. "
            "Record what was verified and what remains unfinished in your final answer."
            + (" Do not modify files or perform external write operations." if row["plan_only"] else ""))


def execute(task_id: str, owner: str | None = None):
    owner = owner or f"runner:{task_id}"
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task or task["status"] != "running":
        return
    cwd = task["cwd"]
    if not Path(cwd).is_dir():
        db.finish(task_id, owner, "failed", error=f"Directory missing: {cwd}")
        return
    try:
        phase = task["phase"]
        if phase == "work":
            append(task_id, "environment", json.dumps(environment.manifest(cwd), ensure_ascii=False))
        if task["backup"] and phase == "work" and not task["github_url"]:
            url, skipped, count = backup.snapshot(task_id, cwd, "before")
            updated(task_id, github_url=url)
            append(task_id, "backup", f"工作前備份：{url}；{count} 個檔案；排除 {len(skipped)} 個")
            if skipped:
                append(task_id, "backup_excluded", "\n".join(skipped[:1000]))
        prompt = task_prompt(task_id, task["prompt"])
        if task["discussion"] and phase == "work":
            codex_plan, _ = run_ai(task_id, "codex", prompt + "\nAnalyze and plan only. Do not edit files.",
                                    cwd, task["thread_codex"])
            updated(task_id, output=codex_plan, phase="agy_plan")
            phase = "agy_plan"
        if task["discussion"] and phase == "agy_plan":
            task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
            agy_plan, _ = run_ai(task_id, "agy", task_prompt(task_id, task["prompt"]) +
                                 "\nAnalyze independently and plan only. Do not edit files.",
                                 cwd, task["thread_agy"])
            updated(task_id, output=task["output"] + "\n\nAntigravity independent analysis:\n" + agy_plan,
                    phase="codex_compare")
            phase = "codex_compare"
        if task["discussion"] and phase == "codex_compare":
            task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
            compare, _ = run_ai(task_id, "codex", task_prompt(task_id, task["prompt"]) +
                                "\nRead both independent analyses. If they agree, find missing assumptions. "
                                "If they differ, state testable points and evidence needed. Plan only; do not edit.\n"
                                + task["output"], cwd, task["thread_codex"])
            updated(task_id, output=task["output"] + "\n\nCodex response:\n" + compare,
                    phase="agy_response")
            phase = "agy_response"
        if task["discussion"] and phase == "agy_response":
            task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
            response, _ = run_ai(task_id, "agy", task_prompt(task_id, task["prompt"]) +
                                 "\nRead Codex's critique. Respond to gaps or disagreement using evidence. "
                                 "State uncertainty. Plan only; do not edit.\n" + task["output"],
                                 cwd, task["thread_agy"])
            updated(task_id, output=task["output"] + "\n\nAntigravity response:\n" + response,
                    phase="synthesis")
            phase = "synthesis"
        if task["discussion"] and phase == "synthesis":
            task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
            final_instruction = ("Produce the final feasible plan only; do not edit files." if task["plan_only"] else
                                 "Then execute the task, verify it, and explain remaining uncertainty.")
            synthesis, _ = run_ai(task_id, "codex", task_prompt(task_id, task["prompt"]) + "\nCompare both analyses. "
                                  "Where they agree, check gaps. Where they differ, use evidence. "
                                  + final_instruction + "\n"
                                  f"Discussion:\n{task['output']}", cwd, task["thread_codex"])
            updated(task_id, output=task["output"] + "\n\nDecision and execution:\n" + synthesis,
                    phase="review")
            phase = "review"
        if not task["discussion"] and phase == "work":
            provider = "agy" if task["provider"] == "agy" else "codex"
            thread = task["thread_agy"] if provider == "agy" else task["thread_codex"]
            result, _ = run_ai(task_id, provider, prompt, cwd, thread)
            updated(task_id, output=result, phase="review")
            phase = "review"
        task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if task["review"] and phase == "review":
            review, _ = run_ai(task_id, "codex", task_prompt(task_id, task["prompt"],
                               "Review the actual result and changes. Do not modify files. "
                               f"Worker report:\n{task['output']}"), cwd, None)
            updated(task_id, output=task["output"] + "\n\nCodex review:\n" + review, phase="done")
        task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if task["backup"] and phase in {"review", "done", "backup_after"}:
            try:
                url, skipped, count = backup.snapshot(task_id, cwd, "after")
                append(task_id, "backup", f"工作後備份：{url}；{count} 個檔案；排除 {len(skipped)} 個")
                if skipped:
                    append(task_id, "backup_excluded", "\n".join(skipped[:1000]))
            except Exception as exc:
                db.finish(task_id, owner, "upload_pending", task["output"], error=str(exc),
                          resume_at=db.now() + 300, phase="backup_after")
                append(task_id, "upload_pending", str(exc))
                return
        status = "waiting_review" if task["review"] else "delivered"
        db.finish(task_id, owner, status, task["output"], phase="done")
        append(task_id, "finished", f"任務已交付：{status}")
    except Exception as exc:
        message = str(exc)
        append(task_id, "error", message)
        if any(word in message.lower() for word in QUOTA_WORDS):
            reset = None
            try:
                reset = quota.next_reset(quota.read())
            except Exception:
                pass
            db.finish(task_id, owner, "waiting_quota", error=message,
                      resume_at=reset or db.now() + 300)
        else:
            try:
                db.finish(task_id, owner, "paused", error=message)
            except ValueError:
                pass


if __name__ == "__main__":
    execute(sys.argv[1])
