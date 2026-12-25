"""Execute one durable task; scheduler runs this in an independent systemd unit."""
from __future__ import annotations

import json
import os
import signal
import queue
import re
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
PROGRESS_INSTRUCTION = """
Report task progress in Traditional Chinese as standalone assistant messages, using:
[進度:計畫] concise description
[進度:實作] concise description
[進度:驗證] concise description
[進度:部署] concise description
Report at stage changes and meaningful milestones (decisions, completed features,
verification results, blockers), not for individual commands or tool calls.
Use only stages actually performed; never claim verification or deployment succeeded
without evidence. Planning-only and read-only instructions still take precedence.
Keep each report to one short line. Put reports in progress messages before continuing
work, not just in the final answer. Do not repeat unchanged progress.
"""
PROGRESS_PATTERN = re.compile(r"^\[進度:(計畫|實作|驗證|部署)\][ \t]*(\S[^\r\n]*)$", re.MULTILINE)


def codex_progress(item):
    """Only explicit assistant progress is meaningful; tools do not imply a stage."""
    if item.get("type") != "item.completed":
        return None
    detail = item.get("item") or {}
    if detail.get("type") != "agent_message":
        return None
    return detail.get("text", "")


class TaskProgress:
    def __init__(self, emit):
        self.emit = emit
        self.seen = set()

    def report(self, text):
        if not isinstance(text, str):
            return
        for match in PROGRESS_PATTERN.finditer(text):
            message = f"{match[1]}：{match[2].strip()[:500]}"
            if message not in self.seen:
                self.emit(message)
                self.seen.add(message)

    def consume(self, item, provider):
        if provider == "codex":
            self.report(codex_progress(item))
        elif item.get("event") == "result":
            self.report((item.get("result") or {}).get("response"))
        elif item.get("event") == "assistant" or item.get("type") == "assistant":
            content = (item.get("message") or {}).get("content", "")
            if isinstance(content, list):
                content = "\n".join(block.get("text", "") for block in content
                                    if isinstance(block, dict) and block.get("type") == "text")
            self.report(content)


def clean_output(text):
    return PROGRESS_PATTERN.sub("", text).strip()


def append(task_id: str, kind: str, message: str):
    db.event(task_id, kind, message)
    print(f"[{kind}] {message}", flush=True)


def stop_ai(pid):
    if not pid:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=5)
        except Exception:
            pass
        return
    try:
        os.killpg(pid, signal.SIGTERM)
        time.sleep(.2)
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def updated(task_id: str, **fields):
    for _ in range(5):
        row = db.one("SELECT version FROM tasks WHERE id=?", (task_id,))
        try:
            return db.update(task_id, row["version"], **fields)
        except ValueError:
            time.sleep(.05)
    raise RuntimeError("Task state changed repeatedly")


def cli_command(provider: str, cwd: str, thread_id: str | None,
                model: str | None = None, effort: str | None = None, *, plan_only=False):
    if provider == "codex":
        if thread_id:
            command = ["codex", "exec", "resume", "--json", "--dangerously-bypass-approvals-and-sandbox"]
        else:
            command = ["codex", "exec", "--json", "--dangerously-bypass-approvals-and-sandbox",
                       "--skip-git-repo-check", "-C", cwd]
        if plan_only:
            command.remove('--dangerously-bypass-approvals-and-sandbox')
            # resume lacks --sandbox; the config override applies to resumed sessions too.
            command += ['--config', 'sandbox_mode="read-only"', '--config', 'approval_policy="never"']
        if model:
            command += ["--model", model]
        if effort:
            command += ["--config", f'model_reasoning_effort="{effort}"']
        if thread_id:
            command += [thread_id]
        command += ["-"]
        from cli_paths import resolve
        return resolve(command)
    command = ["agy", "--input-format", "stream-json", "--output-format", "stream-json",
               "--dangerously-skip-permissions"]
    if plan_only:
        command.remove("--dangerously-skip-permissions")
        command += ["--mode", "plan", "--sandbox"]
    if model:
        command += ["--model", model]
    if effort:
        command += ["--effort", effort]
    if thread_id:
        command += ["--conversation", thread_id]
    from cli_paths import resolve
    return resolve(command)


def run_ai(task_id: str, provider: str, prompt: str, cwd: str, thread_id: str | None = None, *, conversation_review=False):
    settings = db.one(
        "SELECT codex_model,codex_effort,agy_model,agy_effort,plan_only,agy_engine,agy_add_dirs_json,agy_agent FROM tasks WHERE id=?",
        (task_id,),
    )
    step = db.plan_step_for_task(task_id)
    if provider == 'agy' and (step or db.workbench_for_task(task_id)):
        import antigravity
        plan = db.one("SELECT id,title,cwd,sync_branch,hub_project_mode FROM plans WHERE id=?", (step["plan_id"],)) if step else None
        sync_branch = (plan.get("sync_branch") or "").strip() if plan else ""
        parsed_slash = antigravity.split_leading_slash_command(prompt)
        is_control_slash = bool(parsed_slash and parsed_slash[0] in antigravity.CONTROL_ONLY_SLASH_COMMANDS)
        effective_prompt = prompt
        if sync_branch and not settings["plan_only"] and not is_control_slash:
            import git_sync
            pre = git_sync.prepare_sync_state(cwd, sync_branch, plan["id"])
            db.update_plan_step_sync(task_id, sync_head_before=pre.get("head_sha"), sync_status=pre.get("status"))
            append(task_id, "git_sync", f"前置同步：{pre.get('status')}（分支 {sync_branch}）")
            if pre.get("needs_ai_merge"):
                effective_prompt = antigravity.prepend_context_preserving_slash(
                    prompt, git_sync.build_pre_merge_prompt(pre)
                )
        req_engine = (settings.get("agy_engine") or "auto").strip().lower()
        try:
            req_add_dirs = json.loads(settings["agy_add_dirs_json"]) if settings.get("agy_add_dirs_json") else []
        except ValueError:
            req_add_dirs = []
        req_agent = (settings.get("agy_agent") or "").strip() or None
        acp_reasons: list[str] = []
        if parsed_slash:
            acp_reasons.append(f"前導斜槓指令 /{parsed_slash[0]}")
        if req_add_dirs:
            acp_reasons.append(f"多目錄存取 add_dirs({len(req_add_dirs)})")
        if req_agent:
            acp_reasons.append(f"指定代理 agent={req_agent}")

        if req_engine == "hub" and acp_reasons:
            raise RuntimeError(f"步驟指定 engine=hub，但 {', '.join(acp_reasons)} 僅支援 agy acp 執行")

        use_hub = False
        if step and not db.workbench_for_task(task_id):
            import antigravity_hub
            mode = antigravity_hub.hub_mode()
            if req_engine == "acp":
                if mode == "only":
                    raise RuntimeError("步驟指定 engine=acp，但目前 AI_MANAGER_HUB_BRIDGE=only")
                if thread_id and antigravity_hub.is_available() and antigravity_hub.has_conversation(thread_id):
                    raise RuntimeError(f"既有對話 {thread_id} 位於 Antigravity Hub，無法切換為 engine=acp 續接")
                append(task_id, "hub_fallback", "步驟顯式指定 engine=acp，改走 agy acp 原生引擎執行")
            elif mode != "off":
                if acp_reasons:
                    reason_text = "、".join(acp_reasons)
                    if mode == "only":
                        raise RuntimeError(
                            f"{reason_text} 僅支援 agy acp 執行（Antigravity Hub 不支援此功能，且目前 AI_MANAGER_HUB_BRIDGE=only）"
                        )
                    if thread_id and antigravity_hub.is_available() and antigravity_hub.has_conversation(thread_id):
                        raise RuntimeError(
                            f"既有對話 {thread_id} 位於 Antigravity Hub，無法啟用 {reason_text}；請改用新步驟或關閉 Hub 橋接走 agy acp"
                        )
                    append(
                        task_id,
                        "hub_fallback",
                        f"步驟包含 {reason_text}，自動改走 agy acp 執行",
                    )
                elif settings["plan_only"] and antigravity_hub.strict_plan_sandbox():
                    if mode == "only" or req_engine == "hub":
                        raise RuntimeError("唯讀規劃步驟已啟用嚴格沙盒（AI_MANAGER_HUB_STRICT_SANDBOX=1），無法走 Hub 模式")
                    append(task_id, "hub_fallback", "唯讀規劃步驟啟用嚴格沙盒，改以 agy acp --sandbox 執行")
                elif antigravity_hub.is_available():
                    if thread_id:
                        try:
                            exists_in_hub = antigravity_hub.has_conversation(thread_id)
                        except Exception as exc:
                            if mode == "only" or req_engine == "hub":
                                raise
                            append(task_id, "hub_fallback", f"檢查 Antigravity Hub 對話狀態失敗（{exc}），改以 agy acp 續接")
                            exists_in_hub = False
                        if not exists_in_hub:
                            if mode == "only" or req_engine == "hub":
                                raise RuntimeError(f"既有對話 {thread_id} 不存在於 Antigravity Hub")
                            append(task_id, "hub_fallback", f"既有對話 {thread_id} 不在 Antigravity Hub 中，改以 agy acp 續接")
                        else:
                            use_hub = True
                    else:
                        use_hub = True
                elif mode == "only" or req_engine == "hub":
                    raise RuntimeError("Antigravity Hub Bridge 未連線，無法依要求以 Hub 執行")
                else:
                    append(task_id, "hub_fallback", "Antigravity Hub Bridge 未連線，自動回退至 agy acp 執行")
            elif req_engine == "hub":
                raise RuntimeError("步驟指定 engine=hub，但目前 AI_MANAGER_HUB_BRIDGE=off")
        if use_hub:
            import antigravity_hub
            output, session_id = antigravity_hub.run(task_id, effective_prompt, cwd, thread_id, settings, plan=plan, step=step)
        else:
            output, session_id = antigravity.run(task_id, effective_prompt, cwd, thread_id, settings)
        if sync_branch and not settings["plan_only"] and not is_control_slash:
            import git_sync
            msg = f"ai-sync: [{plan['title']}] step {step['seq']} {step['title']}"
            post = git_sync.commit_and_push_sync(cwd, sync_branch, msg)
            db.update_plan_step_sync(task_id, sync_head_after=post.get("head_sha"), sync_status=post.get("status"))
            append(task_id, "git_sync", f"完成同步：{post.get('status')}（HEAD {(post.get('head_sha') or '')[:7]}）")
        return output, session_id
    command = cli_command(provider, cwd, thread_id,
                          settings[f"{provider}_model"], settings[f"{provider}_effort"], plan_only=bool(settings["plan_only"]))
    if not shutil.which(command[0]):
        raise RuntimeError(f"{command[0]} is not installed")
    append(task_id, "start", f"啟動 {provider}；工作目錄：{cwd}")
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1, start_new_session=True)
    try:
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET ai_pid=? WHERE id=?", (proc.pid, task_id))
        prompt += PROGRESS_INSTRUCTION
        reporter = TaskProgress(lambda message: append(task_id, "progress", message))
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
                print(line.rstrip(), flush=True)
                if stream == "stderr":
                    errors.append(line)
                    append(task_id, "diagnostic", line.rstrip())
                else:
                    try:
                        item = json.loads(line)
                        reporter.consume(item, provider)
                        if provider == "codex":
                            if item.get("type") == "thread.started":
                                thread_id = item.get("thread_id") or thread_id
                                if thread_id and not conversation_review:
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
                if conversation_review:
                    state = db.one("SELECT state FROM conversations WHERE task_id=?", (task_id,))
                    alive = state is not None and state["state"] == "open"
                else:
                    alive = db.heartbeat(task_id, f"runner:{task_id}")
                if not alive:
                    stop_ai(proc.pid)
                    proc.wait(timeout=5)
                    raise RuntimeError("Task canceled or lease lost")
                last_heartbeat = time.time()
            row = db.one("SELECT status FROM tasks WHERE id=?", (task_id,))
            if row["status"] == "canceled":
                stop_ai(proc.pid)
                proc.wait(timeout=5)
                raise RuntimeError("Task canceled")
        code = proc.wait()
        proc.stdout.close()
        proc.stderr.close()
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET ai_pid=NULL WHERE id=? AND ai_pid=?", (task_id, proc.pid))
        output = "\n".join(part for part in text_parts if part)
        error = "".join(errors)[-12000:]
        if code != 0 or failed:
            raise RuntimeError(error or f"{provider} exited with code {code}")
        return clean_output(output), thread_id
    finally:
        if proc.poll() is None:
            stop_ai(proc.pid)
            proc.wait(timeout=5)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if not pipe.closed:
                pipe.close()
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET ai_pid=NULL WHERE id=? AND ai_pid=?", (task_id, proc.pid))


def task_prompt(task_id: str, base: str, extra: str = ""):
    row = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    shared = environment.manifest(row["execution_cwd"] or row["cwd"])
    from workspaces import instruction
    from desktop_dispatch import instruction as desktop_instruction
    rule_paths = ", ".join(rule["path"] for rule in shared["rules"]) or "none"
    skill_names = ", ".join(skill["name"] for skill in shared["skills"]) or "none"
    comments = db.many("SELECT message FROM events WHERE task_id=? AND kind='comment' ORDER BY id", (task_id,))
    latest = "\n".join(json.loads(row["message"])["text"] for row in comments)
    if row["provider"] == "agy":
        import antigravity
        parsed_slash = antigravity.split_leading_slash_command(base)
        if parsed_slash:
            if parsed_slash[0] in antigravity.CONTROL_ONLY_SLASH_COMMANDS:
                return base.strip()
            meta = (f"Task ID: {task_id}\n"
                    f"Later user updates:\n{latest or '(none)'}\n\nShared AGENTS.md rules: {rule_paths}\n"
                    f"Shared project skills: {skill_names}\n{extra}\n"
                    "Before acting, inspect the actual state and avoid repeating completed external operations. "
                    "Record what was verified and what remains unfinished in your final answer."
                    + instruction(row)
                    + desktop_instruction(row)
                    + (" Do not modify files or perform external write operations." if row["plan_only"] and row['codex_mode'] == 'direct' else ""))
            return antigravity.prepend_context_preserving_slash(base, meta)
    return (f"Task ID: {task_id}\nOriginal request:\n{base}\n\n"
            f"Later user updates:\n{latest or '(none)'}\n\nShared AGENTS.md rules: {rule_paths}\n"
            f"Shared project skills: {skill_names}\n{extra}\n"
            "Before acting, inspect the actual state and avoid repeating completed external operations. "
            "Record what was verified and what remains unfinished in your final answer."
            + instruction(row)
            + desktop_instruction(row)
            + (" Do not modify files or perform external write operations." if row["plan_only"] and row['codex_mode'] == 'direct' else ""))


def execute(task_id: str, owner: str | None = None):
    owner = owner or f"runner:{task_id}"
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task or task["status"] != "running":
        return
    cwd = task["execution_cwd"] or task["cwd"]
    if not Path(cwd).is_dir():
        db.finish(task_id, owner, "failed", error=f"Directory missing: {cwd}")
        return
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET worker_pid=?,runtime_finished_at=NULL WHERE id=?", (os.getpid(), task_id))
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
        stop_ai(db.one("SELECT ai_pid FROM tasks WHERE id=?", (task_id,))["ai_pid"])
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
    finally:
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET worker_pid=NULL,ai_pid=NULL,runtime_finished_at=?,lease_owner=CASE WHEN status='canceled' THEN NULL ELSE lease_owner END,lease_until=CASE WHEN status='canceled' THEN NULL ELSE lease_until END WHERE id=?", (db.now(), task_id))
            conn.execute("DELETE FROM workspace_locks WHERE task_id=?", (task_id,))


if __name__ == "__main__":
    db.init()
    if sys.argv[1] == "--pane":
        task_id = sys.argv[2]
        log_dir = db.DATA_DIR / "terminals"
        log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        class Tee:
            def __init__(self, stream, log):
                self.stream, self.log = stream, log
            def write(self, value):
                self.stream.write(value)
                self.log.write(value)
            def flush(self):
                self.stream.flush()
                self.log.flush()
        with (log_dir / f"{task_id}.log").open("a", buffering=1) as log:
            sys.stdout = Tee(sys.stdout, log)
            print(f"Task {task_id}: runner PID {os.getpid()}", flush=True)
            execute(task_id)
            print("Task execution ended; output retained for SSH inspection.", flush=True)
    else:
        from terminals import batch, running
        task_id = sys.argv[1]
        try:
            batch(task_id)
        except Exception as exc:
            append(task_id, "launch_error", str(exc))
            if not running(task_id):
                try:
                    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
                    db.finish(task_id, f"runner:{task_id}", "paused", task["output"], error=str(exc))
                except ValueError:
                    pass
            raise
