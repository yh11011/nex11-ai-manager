"""Multi-step plan execution and automatic handoff engine for Antigravity."""
from __future__ import annotations

import secrets
from pathlib import Path

import db
import model_capabilities

MAX_STEPS_PER_PLAN = 30
MAX_HANDOFF_TOTAL_CHARS = 24000
MAX_STEP_SUMMARY_CHARS = 4000
VALID_MODES = {"execute", "plan"}
VALID_DIFFICULTIES = {"simple", "moderate", "complex"}


def _notify(title: str, body: str, url: str, tag: str):
    try:
        import web_push
        web_push.notify_all(title=title, body=body, url=url, tag=tag)
    except Exception:
        pass


def summarize_handoff(output: str | None) -> str:
    text = (output or "").strip()
    if not text:
        return "(無文字輸出)"
    if len(text) <= MAX_STEP_SUMMARY_CHARS:
        return text
    head = text[:1600].rstrip()
    tail = text[-(MAX_STEP_SUMMARY_CHARS - 1700):].lstrip()
    return f"{head}\n\n...（中間略去 {len(text) - len(head) - len(tail)} 字元）...\n\n{tail}"


def _validate_cwd(cwd: str) -> str:
    raw = (cwd or "").strip()
    if not raw:
        raise ValueError("cwd is required")
    path = Path(raw).resolve()
    if not path.is_dir():
        raise ValueError(f"Workspace directory does not exist: {raw}")
    return str(path)


def _normalize_step(step: dict) -> dict:
    title = (step.get("title") or "").strip()
    instruction = (step.get("instruction") or "").strip()
    if not title:
        raise ValueError("Each step requires a non-empty title")
    if not instruction:
        raise ValueError(f'Step "{title}" requires a non-empty instruction')
    model = (step.get("model") or "").strip()
    if not model:
        raise ValueError(f'Step "{title}" requires an Antigravity model ID (call list_models first)')
    effort = (step.get("effort") or "").strip() or None
    model_id, resolved_effort = model_capabilities.resolve_agy_selection(model, effort)
    mode = (step.get("mode") or "execute").strip().lower()
    if mode not in VALID_MODES:
        raise ValueError(f'Invalid mode "{mode}"; expected execute or plan')
    difficulty = (step.get("difficulty") or "moderate").strip().lower()
    if difficulty not in VALID_DIFFICULTIES:
        raise ValueError(f'Invalid difficulty "{difficulty}"; expected simple, moderate, or complex')
    reason = (step.get("reason") or "").strip()[:500]
    return {
        "title": title[:160],
        "instruction": instruction,
        "model": model_id,
        "effort": resolved_effort,
        "mode": mode,
        "difficulty": difficulty,
        "reason": reason,
    }


def create_plan(title: str, goal: str, cwd: str, steps: list[dict], created_by: str = "mcp") -> dict:
    clean_title = (title or "").strip()[:160]
    clean_goal = (goal or "").strip()
    if not clean_title:
        raise ValueError("Plan title is required")
    if not clean_goal:
        raise ValueError("Plan goal is required")
    if not steps or not isinstance(steps, list):
        raise ValueError("At least one step is required")
    if len(steps) > MAX_STEPS_PER_PLAN:
        raise ValueError(f"At most {MAX_STEPS_PER_PLAN} steps are allowed per plan")
    resolved_cwd = _validate_cwd(cwd)
    normalized = [_normalize_step(item) for item in steps]

    plan_id = secrets.token_hex(8)
    ts = db.now()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO plans(id,title,goal,cwd,status,created_by,created_at,updated_at,version) "
            "VALUES(?,?,?,?,'queued',?,?,?,1)",
            (plan_id, clean_title, clean_goal, resolved_cwd, created_by, ts, ts),
        )
        for idx, item in enumerate(normalized, start=1):
            step_id = secrets.token_hex(8)
            conn.execute(
                "INSERT INTO plan_steps(id,plan_id,seq,title,instruction,model,effort,mode,difficulty,reason,status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?)",
                (step_id, plan_id, idx, item["title"], item["instruction"], item["model"],
                 item["effort"], item["mode"], item["difficulty"], item["reason"], ts),
            )
    advance_plan(plan_id)
    return get_plan(plan_id)


def list_plans(limit: int = 100) -> list[dict]:
    plans = db.many(
        "SELECT * FROM plans ORDER BY CASE status WHEN 'waiting_input' THEN 0 WHEN 'running' THEN 1 "
        "WHEN 'queued' THEN 2 WHEN 'failed' THEN 3 ELSE 4 END, updated_at DESC LIMIT ?",
        (min(max(limit, 1), 200),),
    )
    if not plans:
        return []
    plan_ids = [p["id"] for p in plans]
    placeholders = ",".join("?" * len(plan_ids))
    steps = db.many(
        f"SELECT id,plan_id,seq,title,model,effort,mode,difficulty,status,task_id,started_at,finished_at "
        f"FROM plan_steps WHERE plan_id IN ({placeholders}) ORDER BY seq",
        tuple(plan_ids),
    )
    by_plan: dict[str, list[dict]] = {pid: [] for pid in plan_ids}
    for step in steps:
        by_plan[step["plan_id"]].append(step)
    pending_reqs = db.pending_acp_requests()
    pending_by_task: dict[str, int] = {}
    for req in pending_reqs:
        pending_by_task[req["task_id"]] = pending_by_task.get(req["task_id"], 0) + 1

    result = []
    for plan in plans:
        p_steps = by_plan.get(plan["id"], [])
        done_count = sum(1 for s in p_steps if s["status"] == "completed")
        active_step = next((s for s in p_steps if s["status"] in {"waiting_input", "running", "queued"}), None)
        pending_count = sum(pending_by_task.get(s["task_id"], 0) for s in p_steps if s["task_id"])
        result.append({
            **plan,
            "step_count": len(p_steps),
            "completed_steps": done_count,
            "pending_requests": pending_count,
            "current_step": {
                "id": active_step["id"],
                "seq": active_step["seq"],
                "title": active_step["title"],
                "model": active_step["model"],
                "status": active_step["status"],
            } if active_step else None,
        })
    return result


def get_plan(plan_id: str, *, include_output: bool = True) -> dict | None:
    plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not plan:
        return None
    steps = db.many("SELECT * FROM plan_steps WHERE plan_id=? ORDER BY seq", (plan_id,))
    enriched_steps = []
    pending_total = 0
    for step in steps:
        item = dict(step)
        if not include_output:
            item.pop("output", None)
        task_id = item.get("task_id")
        if task_id:
            task = db.one("SELECT status,output,error,thread_agy,queue_reason,updated_at FROM tasks WHERE id=?", (task_id,))
            if task:
                if include_output and task["output"]:
                    item["output"] = task["output"]
                if task["thread_agy"] and not item.get("session_id"):
                    item["session_id"] = task["thread_agy"]
                item["task_status"] = task["status"]
                item["queue_reason"] = task["queue_reason"]
            requests = db.acp_requests_for_task(task_id)
            item["acp_requests"] = requests
            pending_total += sum(1 for r in requests if r["state"] == "pending")
            item["acp_inputs"] = db.list_acp_inputs(task_id)
        else:
            item["acp_requests"] = []
            item["acp_inputs"] = []
        enriched_steps.append(item)
    return {
        **plan,
        "steps": enriched_steps,
        "step_count": len(enriched_steps),
        "completed_steps": sum(1 for s in enriched_steps if s["status"] == "completed"),
        "pending_requests": pending_total,
    }


def get_step_output(plan_id: str, step_id: str, event_limit: int = 200) -> dict | None:
    step = db.one("SELECT * FROM plan_steps WHERE plan_id=? AND id=?", (plan_id, step_id))
    if not step:
        return None
    task_id = step.get("task_id")
    events = []
    output = step.get("output") or ""
    if task_id:
        task = db.one("SELECT status,output,error,thread_agy FROM tasks WHERE id=?", (task_id,))
        if task and task["output"]:
            output = task["output"]
        events = db.many(
            "SELECT id,kind,message,created_at FROM events WHERE task_id=? ORDER BY id DESC LIMIT ?",
            (task_id, min(max(event_limit, 1), 500)),
        )
        events.reverse()
    return {
        "plan_id": plan_id,
        "step_id": step_id,
        "seq": step["seq"],
        "title": step["title"],
        "model": step["model"],
        "effort": step["effort"],
        "mode": step["mode"],
        "status": step["status"],
        "task_id": task_id,
        "session_id": step.get("session_id"),
        "output": output,
        "error": step.get("error"),
        "events": events,
        "acp_requests": db.acp_requests_for_task(task_id) if task_id else [],
    }


def build_step_prompt(plan: dict, step: dict, prior_steps: list[dict], total_steps: int) -> str:
    sections = [
        f"# 計畫：{plan['title']}",
        f"## 總目標\n{plan['goal']}",
    ]
    completed = [s for s in prior_steps if s["seq"] < step["seq"] and s["status"] == "completed"]
    if completed:
        handoff_parts = []
        budget = MAX_HANDOFF_TOTAL_CHARS
        for prev in completed:
            summary = (prev.get("handoff_summary") or summarize_handoff(prev.get("output"))).strip()
            block = f"### 步驟 {prev['seq']}：{prev['title']}（模型：{prev['model']}）\n{summary}"
            if len(block) > budget:
                block = block[:max(budget - 40, 200)] + "\n...(已截斷)"
            handoff_parts.append(block)
            budget -= len(block)
            if budget <= 200:
                break
        sections.append("## 前序步驟交接成果\n" + "\n\n".join(handoff_parts))
    mode_note = "（本步驟為唯讀規劃／分析模式，禁止修改檔案）" if step["mode"] == "plan" else ""
    sections.append(
        f"## 目前執行步驟（第 {step['seq']} / {total_steps} 步）：{step['title']} {mode_note}\n"
        f"{step['instruction']}"
    )
    sections.append(
        "## 交接要求\n完成本步驟後，請在結尾簡明列出：1) 完成的具體變更或結論 2) 驗證結果 3) 下一步需要注意的事項。"
    )
    return "\n\n".join(sections)


def _launch_step_task(plan: dict, step: dict, all_steps: list[dict], *, prompt_override: str | None = None,
                      resume_session: str | None = None) -> str:
    prompt = prompt_override or build_step_prompt(plan, step, all_steps, len(all_steps))
    task = db.create_task(
        title=f"[{plan['title']}] {step['seq']}. {step['title']}",
        prompt=prompt,
        machine="vps",
        provider="agy",
        cwd=plan["cwd"],
        discussion=False,
        review=False,
        backup=(step["mode"] != "plan"),
        agy_model=step["model"],
        agy_effort=step["effort"],
        plan_only=(step["mode"] == "plan"),
        interactive=False,
    )
    if resume_session:
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET thread_agy=? WHERE id=?", (resume_session, task["id"]))
    ts = db.now()
    with db.connect() as conn:
        conn.execute(
            "UPDATE plan_steps SET task_id=?,status='running',error=NULL,started_at=COALESCE(started_at,?),finished_at=NULL "
            "WHERE id=?",
            (task["id"], ts, step["id"]),
        )
        conn.execute(
            "UPDATE plans SET status='running',error=NULL,updated_at=?,version=version+1 WHERE id=?",
            (ts, plan["id"]),
        )
    return task["id"]


def advance_plan(plan_id: str) -> dict | None:
    plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not plan or plan["status"] in {"canceled", "completed"}:
        return plan
    steps = db.many("SELECT * FROM plan_steps WHERE plan_id=? ORDER BY seq", (plan_id,))
    if not steps:
        return plan

    ts = db.now()
    active = next((s for s in steps if s["status"] in {"running", "waiting_input"}), None)
    if active and active.get("task_id"):
        task = db.one("SELECT * FROM tasks WHERE id=?", (active["task_id"],))
        if task:
            pending = db.pending_acp_requests(task["id"])
            live_output = task.get("output") or active.get("output")
            session_id = task.get("thread_agy") or active.get("session_id")

            if task["status"] in {"queued", "running"}:
                new_step_status = "waiting_input" if pending else "running"
                new_plan_status = "waiting_input" if pending else "running"
                changed_to_waiting = (active["status"] != "waiting_input" and new_step_status == "waiting_input")
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE plan_steps SET status=?,output=?,session_id=? WHERE id=?",
                        (new_step_status, live_output, session_id, active["id"]),
                    )
                    if plan["status"] != new_plan_status:
                        conn.execute(
                            "UPDATE plans SET status=?,updated_at=?,version=version+1 WHERE id=?",
                            (new_plan_status, ts, plan_id),
                        )
                if changed_to_waiting:
                    req = pending[0]
                    kind_label = "需要權限確認" if req["method"] == "session/request_permission" else "需要回答問題"
                    _notify(
                        title=f"AI Manager：{kind_label}",
                        body=f"{plan['title']} — 步驟 {active['seq']}：{active['title']}",
                        url=f"/ai/?plan={plan_id}&step={active['id']}",
                        tag=f"acp-{req['id']}",
                    )
                return db.one("SELECT * FROM plans WHERE id=?", (plan_id,))

            if task["status"] in {"delivered", "waiting_review"}:
                summary = summarize_handoff(live_output)
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE plan_steps SET status='completed',output=?,session_id=?,handoff_summary=?,error=NULL,finished_at=? "
                        "WHERE id=?",
                        (live_output, session_id, summary, ts, active["id"]),
                    )
                    conn.execute(
                        "UPDATE plans SET status='running',updated_at=?,version=version+1 WHERE id=?",
                        (ts, plan_id),
                    )
                # Refresh steps and fall through to launch the next queued step immediately.
                steps = db.many("SELECT * FROM plan_steps WHERE plan_id=? ORDER BY seq", (plan_id,))
                plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
                active = None
            elif task["status"] == "canceled":
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE plan_steps SET status='canceled',output=?,session_id=?,error=?,finished_at=? WHERE id=?",
                        (live_output, session_id, task.get("error") or "已取消", ts, active["id"]),
                    )
                    conn.execute(
                        "UPDATE plan_steps SET status='canceled' WHERE plan_id=? AND status='queued'",
                        (plan_id,),
                    )
                    conn.execute(
                        "UPDATE plans SET status='canceled',error=?,updated_at=?,version=version+1 WHERE id=?",
                        (task.get("error") or "已取消", ts, plan_id),
                    )
                return db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
            else:
                # failed / paused / waiting_quota
                err = task.get("error") or f"步驟終止（狀態：{task['status']}）"
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE plan_steps SET status='failed',output=?,session_id=?,error=?,finished_at=? WHERE id=?",
                        (live_output, session_id, err, ts, active["id"]),
                    )
                    conn.execute(
                        "UPDATE plans SET status='failed',error=?,updated_at=?,version=version+1 WHERE id=?",
                        (err, ts, plan_id),
                    )
                _notify(
                    title="AI Manager：步驟執行失敗",
                    body=f"{plan['title']} — 步驟 {active['seq']}：{active['title']}",
                    url=f"/ai/?plan={plan_id}&step={active['id']}",
                    tag=f"plan-fail-{plan_id}-{active['id']}",
                )
                return db.one("SELECT * FROM plans WHERE id=?", (plan_id,))

    if active or plan["status"] not in {"queued", "running"}:
        return plan

    next_step = next((s for s in steps if s["status"] == "queued"), None)
    if next_step:
        _launch_step_task(plan, next_step, steps)
        return db.one("SELECT * FROM plans WHERE id=?", (plan_id,))

    if all(s["status"] == "completed" for s in steps):
        with db.connect() as conn:
            conn.execute(
                "UPDATE plans SET status='completed',error=NULL,completed_at=?,updated_at=?,version=version+1 WHERE id=?",
                (ts, ts, plan_id),
            )
        _notify(
            title="AI Manager：計畫已完成",
            body=f"{plan['title']}（共 {len(steps)} 個步驟全部完成）",
            url=f"/ai/?plan={plan_id}",
            tag=f"plan-done-{plan_id}",
        )
    return db.one("SELECT * FROM plans WHERE id=?", (plan_id,))


def advance_plans():
    rows = db.many("SELECT id FROM plans WHERE status IN ('queued','running','waiting_input')")
    for row in rows:
        try:
            advance_plan(row["id"])
        except Exception:
            pass


def append_steps(plan_id: str, steps: list[dict]) -> dict:
    plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not plan:
        raise ValueError("Plan not found")
    if plan["status"] == "canceled":
        raise ValueError("Cannot append steps to a canceled plan")
    if not steps or not isinstance(steps, list):
        raise ValueError("At least one step is required")
    existing = db.many("SELECT seq FROM plan_steps WHERE plan_id=? ORDER BY seq", (plan_id,))
    if len(existing) + len(steps) > MAX_STEPS_PER_PLAN:
        raise ValueError(f"Total steps cannot exceed {MAX_STEPS_PER_PLAN}")
    normalized = [_normalize_step(item) for item in steps]
    next_seq = (existing[-1]["seq"] if existing else 0) + 1
    ts = db.now()
    with db.connect() as conn:
        for offset, item in enumerate(normalized):
            conn.execute(
                "INSERT INTO plan_steps(id,plan_id,seq,title,instruction,model,effort,mode,difficulty,reason,status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,'queued',?)",
                (secrets.token_hex(8), plan_id, next_seq + offset, item["title"], item["instruction"],
                 item["model"], item["effort"], item["mode"], item["difficulty"], item["reason"], ts),
            )
        if plan["status"] in {"completed", "failed", "paused"}:
            conn.execute(
                "UPDATE plans SET status='queued',completed_at=NULL,error=NULL,updated_at=?,version=version+1 WHERE id=?",
                (ts, plan_id),
            )
        else:
            conn.execute("UPDATE plans SET updated_at=?,version=version+1 WHERE id=?", (ts, plan_id))
    advance_plan(plan_id)
    return get_plan(plan_id)


def retry_step(plan_id: str, step_id: str, *, model: str | None = None, effort: str | None = None,
               instruction_patch: str | None = None) -> dict:
    plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not plan:
        raise ValueError("Plan not found")
    step = db.one("SELECT * FROM plan_steps WHERE plan_id=? AND id=?", (plan_id, step_id))
    if not step:
        raise ValueError("Step not found")
    active = db.one(
        "SELECT id FROM plan_steps WHERE plan_id=? AND status IN ('running','waiting_input')",
        (plan_id,),
    )
    if active:
        raise ValueError("Wait for or cancel the currently running step before retrying")

    new_model = step["model"]
    new_effort = step["effort"]
    if model or effort:
        new_model, new_effort = model_capabilities.resolve_agy_selection(model or step["model"], effort)
    new_instruction = step["instruction"]
    if instruction_patch and instruction_patch.strip():
        new_instruction = f"{new_instruction}\n\n[補充指示]\n{instruction_patch.strip()}"

    ts = db.now()
    with db.connect() as conn:
        conn.execute(
            "UPDATE plan_steps SET model=?,effort=?,instruction=?,status='queued',task_id=NULL,"
            "error=NULL,finished_at=NULL WHERE id=?",
            (new_model, new_effort, new_instruction, step_id),
        )
        conn.execute(
            "UPDATE plans SET status='queued',completed_at=NULL,error=NULL,updated_at=?,version=version+1 WHERE id=?",
            (ts, plan_id),
        )
    advance_plan(plan_id)
    return get_plan(plan_id)


def send_step_message(plan_id: str, step_id: str, text: str, client_id: str | None = None) -> dict:
    plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not plan:
        raise ValueError("Plan not found")
    step = db.one("SELECT * FROM plan_steps WHERE plan_id=? AND id=?", (plan_id, step_id))
    if not step:
        raise ValueError("Step not found")
    clean = (text or "").strip()
    if not clean:
        raise ValueError("Message text is required")

    if step["status"] in {"running", "waiting_input"} and step.get("task_id"):
        queued = db.queue_acp_input(step["task_id"], clean, client_id=client_id)
        return {"mode": "queued_live", "input": queued, "plan": get_plan(plan_id)}

    if not step.get("session_id"):
        raise ValueError("Step has no Antigravity session to resume yet; wait for it to start or retry the step")

    active = db.one(
        "SELECT id FROM plan_steps WHERE plan_id=? AND status IN ('running','waiting_input')",
        (plan_id,),
    )
    if active:
        raise ValueError("Another step in this plan is currently running")

    steps = db.many("SELECT * FROM plan_steps WHERE plan_id=? ORDER BY seq", (plan_id,))
    _launch_step_task(plan, step, steps, prompt_override=clean, resume_session=step["session_id"])
    return {"mode": "resumed_session", "plan": get_plan(plan_id)}


def cancel_plan(plan_id: str) -> dict:
    plan = db.one("SELECT * FROM plans WHERE id=?", (plan_id,))
    if not plan:
        raise ValueError("Plan not found")
    steps = db.many("SELECT * FROM plan_steps WHERE plan_id=? ORDER BY seq", (plan_id,))
    ts = db.now()
    for step in steps:
        if step["status"] in {"running", "waiting_input"} and step.get("task_id"):
            task = db.one("SELECT * FROM tasks WHERE id=?", (step["task_id"],))
            if task and task["status"] in {"queued", "running"}:
                try:
                    db.update(task["id"], task["version"], status="canceled", lease_owner=None, lease_until=None)
                except ValueError:
                    pass
                db.expire_acp_requests(task["id"])
                if task.get("ai_pid"):
                    from runner import stop_ai
                    stop_ai(task["ai_pid"])
    with db.connect() as conn:
        conn.execute(
            "UPDATE plan_steps SET status='canceled',finished_at=COALESCE(finished_at,?) "
            "WHERE plan_id=? AND status IN ('queued','running','waiting_input')",
            (ts, plan_id),
        )
        conn.execute(
            "UPDATE plans SET status='canceled',updated_at=?,version=version+1 WHERE id=?",
            (ts, plan_id),
        )
    return get_plan(plan_id)
