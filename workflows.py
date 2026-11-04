"""Advance project stages and recurring task templates."""
from __future__ import annotations

import json
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

import db


def preset(preset_id):
    row = db.one("SELECT * FROM ai_presets WHERE id=?", (preset_id,))
    if not row:
        raise ValueError("AI preset not found")
    return row


def create_project(title, idea):
    project_id = secrets.token_hex(8)
    ts = db.now()
    with db.connect() as conn:
        conn.execute("INSERT INTO projects(id,title,idea,created_at,updated_at) VALUES(?,?,?,?,?)",
                     (project_id, title, idea, ts, ts))
    return project(project_id)


def project(project_id):
    row = db.one("SELECT * FROM projects WHERE id=?", (project_id,))
    if not row:
        return None
    row["jobs"] = db.many("""SELECT j.role,j.ordinal,t.* FROM project_jobs j JOIN tasks t ON t.id=j.task_id
                             WHERE j.project_id=? ORDER BY t.created_at,j.rowid""", (project_id,))
    if row['workflow_mode'] in ('chatgpt', 'codex'):
        row['coordination'] = json.loads(row.pop('coordination_json'))
        row.update(db.coordinated_details(project_id))
        row['waiting_for'] = ('Codex' if row['workflow_mode'] == 'codex' else 'ChatGPT') if row['status'] in {'ready', 'awaiting_coordinator', 'needs_attention'} else None
        if row['workflow_mode'] == 'codex':
            row['workbench'] = db.one('SELECT * FROM workbenches WHERE project_id=?', (project_id,))
    row["steps"] = db.many("SELECT * FROM project_steps WHERE project_id=? ORDER BY ordinal", (project_id,))
    return row


def edit_draft(project_id, title, idea):
    with db.connect() as conn:
        result = conn.execute("UPDATE projects SET title=?,idea=?,updated_at=? WHERE id=? AND status='draft' AND workflow_mode='legacy'",
                              (title, idea, db.now(), project_id))
        if result.rowcount != 1:
            raise ValueError("Only drafts can be edited")
    return project(project_id)


def _job(p, role, prompt, preset_id, *, plan_only=False, backup=False, ordinal=0):
    settings = preset(preset_id)
    provider = "both" if role == "plan" else "codex" if role == "review" else settings["provider"]
    task = db.create_task(f"{p['title']} · {role}", prompt, p["machine"], provider, p["cwd"],
                          discussion=provider == "both", backup=backup, plan_only=plan_only,
                          codex_model=settings["codex_model"], codex_effort=settings["codex_effort"],
                          agy_model=settings["agy_model"], agy_effort=settings["agy_effort"])
    with db.connect() as conn:
        conn.execute("INSERT INTO project_jobs(project_id,task_id,role,ordinal) VALUES(?,?,?,?)",
                     (p["id"], task["id"], role, ordinal))
        if role == "work":
            conn.execute("UPDATE project_steps SET task_id=? WHERE project_id=? AND ordinal=?",
                         (task["id"], p["id"], ordinal))
    return task


def publish_project(project_id, machine, cwd, simple_preset_id, difficult_preset_id):
    if project_id.startswith('ext-'):
        raise ValueError('External work records cannot be published')
    if (project(project_id) or {}).get('workflow_mode') in ('chatgpt', 'codex'):
        raise ValueError('Use the coordinated project tools')
    preset(simple_preset_id)
    preset(difficult_preset_id)
    with db.connect() as conn:
        result = conn.execute("""UPDATE projects SET machine=?,cwd=?,simple_preset_id=?,difficult_preset_id=?,
                               status='research',updated_at=? WHERE id=? AND status='draft'""",
                              (machine, cwd, simple_preset_id, difficult_preset_id, db.now(), project_id))
        if result.rowcount != 1:
            raise ValueError("Project is not a draft")
    p = project(project_id)
    _job(p, "research", "Research this idea and gather relevant sources, constraints and feasibility evidence. "
         "Report source links and unresolved questions. Idea:\n" + p["idea"], simple_preset_id, plan_only=True)
    return project(project_id)


def approve_direction(project_id):
    p = project(project_id)
    if not p or p["workflow_mode"] != "legacy" or p["status"] != "awaiting_direction":
        raise ValueError("Project is not awaiting direction approval")
    with db.connect() as conn:
        conn.execute("UPDATE projects SET status='breakdown',updated_at=? WHERE id=?", (db.now(), project_id))
    _job(p, "breakdown", "Turn the approved plan into ordered executable work steps. Return ONLY JSON in this form: "
         '{"steps":[{"description":"concrete task with acceptance checks","difficulty":"simple"}]}. '
         "Use difficulty simple or difficult. Include all work and dependencies in order. Do not edit files.\n"
         + p["plan"], p["difficult_preset_id"], plan_only=True)
    return project(project_id)


def revise_direction(project_id, note):
    p = project(project_id)
    if not p or p["workflow_mode"] != "legacy" or p["status"] != "awaiting_direction":
        raise ValueError("Project is not awaiting direction approval")
    with db.connect() as conn:
        conn.execute("UPDATE projects SET status='planning',updated_at=? WHERE id=?", (db.now(), project_id))
    _job(p, "plan", "Revise the plan using this owner's direction. First independently consider both AI "
         "perspectives, then give a feasible plan. Do not edit files.\nDirection: " + note +
         "\nEarlier plan:\n" + p["plan"], p["difficult_preset_id"], plan_only=True)
    return project(project_id)


def resolve_project(project_id, action, note=""):
    p = project(project_id)
    if not p or p["workflow_mode"] != "legacy" or p["status"] != "needs_attention" or not p["jobs"]:
        raise ValueError("Project does not need a decision")
    last = p["jobs"][-1]
    if action == "complete" and last["role"] == "review":
        _status(project_id, "complete")
    elif action == "fix" and last["role"] == "review" and note.strip():
        _status(project_id, "fixing")
        _job(p, "fix", "Apply the owner's requested fixes and verify them. Approved plan:\n" + p["plan"] +
             "\nOwner direction:\n" + note.strip() + "\nLatest review:\n" + last["output"],
             p["difficult_preset_id"], backup=True)
    elif action == "retry" and last["role"] in {"research", "plan", "breakdown", "work", "review", "fix"}:
        stage = {"research": "research", "plan": "planning", "breakdown": "breakdown",
                 "work": "executing", "review": "reviewing", "fix": "fixing"}[last["role"]]
        fields = {"status": "queued", "error": None}
        if last["status"] == "delivered":
            fields.update(phase="work", output="", thread_codex=None, thread_agy=None)
        db.update(last["id"], last["version"], **fields)
        _status(project_id, stage)
    else:
        raise ValueError("Invalid resolution for this project")
    return project(project_id)


def _json_result(output):
    text = output.strip()
    if "```" in text:
        chunks = text.split("```")
        for chunk in reversed(chunks):
            candidate = chunk.strip().removeprefix("json").strip()
            if candidate.startswith("{"):
                text = candidate
                break
    decoder = json.JSONDecoder()
    for start in range(len(text)):
        if text[start] != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and ("steps" in value or "pass" in value):
            return value
    raise ValueError("No structured result found")


def _start_next_step(p):
    step = db.one("SELECT * FROM project_steps WHERE project_id=? AND task_id IS NULL ORDER BY ordinal LIMIT 1",
                  (p["id"],))
    if step:
        settings_id = p["simple_preset_id"] if step["difficulty"] == "simple" else p["difficult_preset_id"]
        prompt = ("Execute this approved project step and verify the result. Inspect the current workspace first. "
                  "Do not repeat completed operations. Project plan:\n" + p["plan"] +
                  "\nCurrent step:\n" + step["description"])
        _job(p, "work", prompt, settings_id, backup=True, ordinal=step["ordinal"])
        return
    with db.connect() as conn:
        conn.execute("UPDATE projects SET status='reviewing',updated_at=? WHERE id=?", (db.now(), p["id"]))
    _start_review(p)


def _start_review(p):
    jobs = db.many("""SELECT t.title,t.output FROM project_jobs j JOIN tasks t ON t.id=j.task_id
                      WHERE j.project_id=? AND j.role IN ('work','fix') ORDER BY t.created_at,j.rowid""", (p["id"],))
    reports = "\n\n".join(f"{row['title']}:\n{row['output']}" for row in jobs)
    _job(p, "review", "Review actual project files and results against the approved plan. Do not edit files. "
         'Return ONLY JSON: {"pass":true,"issues":[]} or {"pass":false,"issues":["actionable issue"]}. '
         "Approved plan:\n" + p["plan"] + "\nWorker reports:\n" + reports,
         p["difficult_preset_id"], plan_only=True)


def advance_projects():
    db.collect_coordinated_results()
    active = db.many("SELECT * FROM projects WHERE workflow_mode='legacy' AND status IN ('research','planning','breakdown','executing','reviewing','fixing')")
    for p in active:
        job = db.one("""SELECT j.*,t.status AS task_status,t.output,t.error FROM project_jobs j
                        JOIN tasks t ON t.id=j.task_id WHERE j.project_id=? ORDER BY t.created_at DESC,j.rowid DESC LIMIT 1""",
                     (p["id"],))
        if not job or job["task_status"] not in {"delivered", "failed", "canceled"}:
            continue
        if job["task_status"] != "delivered":
            _status(p["id"], "needs_attention")
            continue
        if p["status"] == "research" and job["role"] == "research":
            _status(p["id"], "planning")
            _job(p, "plan", "Research summary:\n" + job["output"] + "\nOriginal idea:\n" + p["idea"] +
                 "\nEvaluate feasibility and propose an execution direction. Discuss independently and synthesize. "
                 "Plan only; do not edit files.", p["difficult_preset_id"], plan_only=True)
        elif p["status"] == "planning" and job["role"] == "plan":
            with db.connect() as conn:
                conn.execute("UPDATE projects SET plan=?,status='awaiting_direction',updated_at=? WHERE id=?",
                             (job["output"], db.now(), p["id"]))
        elif p["status"] == "breakdown" and job["role"] == "breakdown":
            try:
                steps = _json_result(job["output"])["steps"]
                if not isinstance(steps, list) or not steps or len(steps) > 50:
                    raise ValueError("Expected 1 to 50 steps")
                for step in steps:
                    if step["difficulty"] not in {"simple", "difficult"} or not isinstance(step["description"], str) or not step["description"].strip():
                        raise ValueError("Invalid step")
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                _status(p["id"], "needs_attention")
                continue
            with db.connect() as conn:
                for ordinal, step in enumerate(steps, 1):
                    conn.execute("INSERT INTO project_steps(project_id,ordinal,description,difficulty) VALUES(?,?,?,?)",
                                 (p["id"], ordinal, step["description"], step["difficulty"]))
                conn.execute("UPDATE projects SET status='executing',updated_at=? WHERE id=?",
                             (db.now(), p["id"]))
            _start_next_step(p)
        elif p["status"] == "executing" and job["role"] == "work":
            _start_next_step(p)
        elif p["status"] == "fixing" and job["role"] == "fix":
            _status(p["id"], "reviewing")
            _start_review(p)
        elif p["status"] == "reviewing" and job["role"] == "review":
            try:
                verdict = _json_result(job["output"])
                passed = verdict["pass"]
                issues = verdict["issues"]
                if not isinstance(passed, bool) or not isinstance(issues, list):
                    raise ValueError("Invalid review")
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                _status(p["id"], "needs_attention")
                continue
            if passed:
                _status(p["id"], "complete")
            elif p["review_round"] >= 2:
                _status(p["id"], "needs_attention")
            else:
                with db.connect() as conn:
                    conn.execute("UPDATE projects SET status='fixing',review_round=review_round+1,updated_at=? WHERE id=?",
                                 (db.now(), p["id"]))
                _job(p, "fix", "Fix the issues found by Codex, verify the fixes, and report results. "
                     "Approved plan:\n" + p["plan"] + "\nIssues:\n" + "\n".join(map(str, issues)),
                     p["difficult_preset_id"], backup=True)


def _status(project_id, status):
    with db.connect() as conn:
        conn.execute("UPDATE projects SET status=?,updated_at=? WHERE id=?", (status, db.now(), project_id))


def next_occurrence(expression, timezone, after):
    try:
        zone = ZoneInfo(timezone)
        base = datetime.fromtimestamp(after, zone)
        if len(expression.split()) != 5:
            raise ValueError("Cron must contain five fields")
        return int(croniter(expression, base).get_next(datetime).timestamp())
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Invalid cron or timezone: {exc}") from exc


def create_schedule(title, prompt, expression, timezone, preset_id, cwd):
    preset(preset_id)
    next_at = next_occurrence(expression, timezone, db.now())
    schedule_id = secrets.token_hex(8)
    with db.connect() as conn:
        conn.execute("""INSERT INTO schedules(id,title,prompt,cron,timezone,preset_id,cwd,next_at,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""",
                     (schedule_id, title, prompt, expression, timezone, preset_id, cwd, next_at, db.now(), db.now()))
    return db.one("SELECT * FROM schedules WHERE id=?", (schedule_id,))


def tick_schedules():
    ts = db.now()
    for schedule in db.many("SELECT * FROM schedules WHERE enabled=1 AND next_at<=?", (ts,)):
        due = schedule["next_at"]
        # A missed tick is skipped. A previous active run prevents overlap.
        next_at = next_occurrence(schedule["cron"], schedule["timezone"], ts)
        with db.connect() as conn:
            updated = conn.execute("UPDATE schedules SET next_at=?,updated_at=? WHERE id=? AND next_at=?",
                                   (next_at, ts, schedule["id"], due))
            if updated.rowcount != 1:
                continue
        if ts - due > 60:
            continue
        previous = db.one("""SELECT t.status FROM schedule_runs r JOIN tasks t ON t.id=r.task_id
                             WHERE r.schedule_id=? ORDER BY r.due_at DESC LIMIT 1""", (schedule["id"],))
        if previous and previous["status"] not in {"delivered", "failed", "canceled"}:
            continue
        settings = preset(schedule["preset_id"])
        task = db.create_task(schedule["title"], schedule["prompt"], settings["machine"],
                              settings["provider"], schedule["cwd"], discussion=settings["provider"] == "both",
                              review=bool(settings["review"]), backup=bool(settings["backup"]),
                              codex_model=settings["codex_model"], codex_effort=settings["codex_effort"],
                              agy_model=settings["agy_model"], agy_effort=settings["agy_effort"])
        with db.connect() as conn:
            conn.execute("INSERT INTO schedule_runs(schedule_id,due_at,task_id) VALUES(?,?,?)",
                         (schedule["id"], due, task["id"]))


STAGE_PROMPTS = {
    'research': 'Research the goal. Verify sources and provide links, conclusions, constraints and uncertainties. Do not modify files or make external writes.',
    'plan': 'Use the research and goal to produce a concrete executable plan with acceptance checks, dependencies and risks. Do not modify files or make external writes.',
    'execute': 'Implement the accepted plan or the assigned part. Inspect existing work, avoid repeating completed changes and run meaningful checks. Report actual results and remaining work.',
    'review': 'Review actual files and results against the accepted plan without modifying files or making external writes. Return ONLY JSON: {"pass":true,"issues":[]} or {"pass":false,"issues":["actionable issue"]}.',
    'fix': 'Fix the review issues within the accepted plan and verify the changes. Report actual results.'
}


def create_coordinated(title, idea, acceptance, policies, skip_research, principal):
    config = {'acceptance': acceptance, 'policies': policies, 'skip_research': skip_research,
              'creator': principal, 'selection_policy': 'balanced',
              'authorization': 'Plan acceptance, dispatch, up to two retries per stage and two correction rounds within this goal. New costs, expanded deployment and destructive data operations need user authorization.'}
    project_id = db.create_coordinated_project(title, idea, config)
    return project(project_id)


def coordinate(project_id, operation_key, expected_version, request, actor):
    if project_id.startswith('ext-'):
        raise ValueError('External work records cannot be coordinated or dispatched')
    import model_capabilities
    p = project(project_id)
    if not p or p['workflow_mode'] not in ('chatgpt', 'codex'):
        raise ValueError('Not a ChatGPT-coordinated project')
    config = p['coordination']
    if actor.startswith('chatgpt:') and config.get('creator') not in (None, actor):
        raise ValueError('Project belongs to another ChatGPT connection')
    saved = db.saved_coordinated_operation(project_id, operation_key, request)
    if saved:
        return saved
    if request['action'] in {'dispatch', 'retry'}:
        # Validate before beginning a write transaction; no CLI queries under a DB lock.
        model_capabilities.validate_selection(p['machine'], request['provider'], request['model'], request['effort'])
    return db.coordinated_operation(project_id, operation_key, expected_version, request, actor,
                                    lambda conn, row: db.apply_coordination(conn, row, request, actor))
