"""Persistent task state. Every state change is committed before it is reported."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
import subprocess
from functools import lru_cache
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("AI_MANAGER_DATA", Path(__file__).parent / "data"))
DB_PATH = DATA_DIR / "tasks.sqlite3"


@contextmanager
def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=15000")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS oauth_clients (
          client_id TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS oauth_requests (
          hash TEXT PRIMARY KEY, payload TEXT NOT NULL, expires REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS oauth_codes (
          hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, user_id TEXT NOT NULL,
          redirect_uri TEXT NOT NULL, challenge TEXT NOT NULL, scope TEXT NOT NULL,
          resource TEXT NOT NULL, expires REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS oauth_tokens (
          hash TEXT PRIMARY KEY, kind TEXT NOT NULL, client_id TEXT NOT NULL,
          user_id TEXT NOT NULL, scope TEXT NOT NULL, resource TEXT NOT NULL,
          expires REAL NOT NULL, created REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mcp_audit (
          id INTEGER PRIMARY KEY AUTOINCREMENT, created_at INTEGER NOT NULL,
          client_id TEXT NOT NULL, tool TEXT NOT NULL, outcome TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS conversations (
          task_id TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT 'opening',
          turn_id TEXT, runtime_state TEXT NOT NULL DEFAULT 'starting',
          interrupted INTEGER NOT NULL DEFAULT 0, error TEXT,
          controller_seen INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS conversation_messages (
          id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
          client_id TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user',
          text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
          turn_id TEXT, item_id TEXT, created_at INTEGER NOT NULL,
          UNIQUE(task_id,client_id)
        );
        CREATE TABLE IF NOT EXISTS workspace_locks (
          task_id TEXT PRIMARY KEY, cwd TEXT NOT NULL, turn_id TEXT,
          acquired_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quota_history (
          id INTEGER PRIMARY KEY AUTOINCREMENT, checked_at INTEGER NOT NULL,
          available INTEGER NOT NULL, source TEXT NOT NULL,
          result_json TEXT NOT NULL, report_json TEXT
        );
        CREATE TABLE IF NOT EXISTS tasks (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL,
          machine TEXT NOT NULL, provider TEXT NOT NULL,
          codex_model TEXT, codex_effort TEXT, agy_model TEXT, agy_effort TEXT,
          cwd TEXT NOT NULL, discussion INTEGER NOT NULL DEFAULT 0,
          review INTEGER NOT NULL DEFAULT 0, backup INTEGER NOT NULL DEFAULT 1,
          status TEXT NOT NULL DEFAULT 'queued', phase TEXT NOT NULL DEFAULT 'work',
          version INTEGER NOT NULL DEFAULT 1, thread_codex TEXT, thread_agy TEXT,
          output TEXT NOT NULL DEFAULT '', error TEXT,
          lease_owner TEXT, lease_until INTEGER,
          resume_at INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
          github_url TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
          kind TEXT NOT NULL, message TEXT NOT NULL,
          created_at INTEGER NOT NULL,
          FOREIGN KEY(task_id) REFERENCES tasks(id)
        );
        CREATE INDEX IF NOT EXISTS events_task ON events(task_id,id);
        CREATE TABLE IF NOT EXISTS machines (
          name TEXT PRIMARY KEY, token_hash TEXT NOT NULL,
          last_seen INTEGER, disabled INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS device_codes (
          code TEXT PRIMARY KEY, token_hash TEXT NOT NULL,
          expires_at INTEGER NOT NULL, approved INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS cli_tokens (
          token_hash TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
          revoked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS ai_presets (
          id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, provider TEXT NOT NULL,
          codex_model TEXT, codex_effort TEXT, agy_model TEXT, agy_effort TEXT,
          machine TEXT NOT NULL, cwd TEXT NOT NULL,
          review INTEGER NOT NULL DEFAULT 0, backup INTEGER NOT NULL DEFAULT 1,
          is_default INTEGER NOT NULL DEFAULT 0,
          created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ai_presets_one_default
          ON ai_presets(is_default) WHERE is_default=1;
        CREATE TABLE IF NOT EXISTS projects (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, idea TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'draft', machine TEXT, cwd TEXT,
          simple_preset_id TEXT, difficult_preset_id TEXT,
          plan TEXT NOT NULL DEFAULT '', review_round INTEGER NOT NULL DEFAULT 0,
          created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_jobs (
          project_id TEXT NOT NULL, task_id TEXT NOT NULL UNIQUE,
          role TEXT NOT NULL, ordinal INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(project_id,task_id)
        );
        CREATE TABLE IF NOT EXISTS project_steps (
          project_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
          description TEXT NOT NULL, difficulty TEXT NOT NULL,
          task_id TEXT UNIQUE, PRIMARY KEY(project_id,ordinal)
        );
        CREATE TABLE IF NOT EXISTS schedules (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL,
          cron TEXT NOT NULL, timezone TEXT NOT NULL, preset_id TEXT NOT NULL, cwd TEXT NOT NULL,
          enabled INTEGER NOT NULL DEFAULT 1, next_at INTEGER NOT NULL,
          created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS schedule_runs (
          schedule_id TEXT NOT NULL, due_at INTEGER NOT NULL, task_id TEXT NOT NULL,
          PRIMARY KEY(schedule_id,due_at)
        );
        """)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}
        for name in ("codex_model", "codex_effort", "agy_model", "agy_effort", "plan_only"):
            if name not in columns:
                db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {'INTEGER NOT NULL DEFAULT 0' if name == 'plan_only' else 'TEXT'}")
        for name, definition in (("execution_cwd", "TEXT"), ("workspace_branch", "TEXT"),
                                 ("workspace_base", "TEXT"), ("queue_reason", "TEXT"),
                                 ("tmux_session", "TEXT"), ("tmux_socket", "TEXT"),
                                 ("worker_pid", "INTEGER"), ("ai_pid", "INTEGER"),
                                 ("runtime_finished_at", "INTEGER")):
            if name not in columns:
                db.execute(f"ALTER TABLE tasks ADD COLUMN {name} {definition}")
        if "codex_mode" not in columns:
            db.execute("ALTER TABLE tasks ADD COLUMN codex_mode TEXT NOT NULL DEFAULT 'direct'")
            # Preserve already explicitly requested planning tasks.
            if {'provider', 'machine'} <= columns:
                db.execute("UPDATE tasks SET codex_mode='plan' WHERE plan_only=1 AND provider='codex' AND machine='vps' AND EXISTS (SELECT 1 FROM conversations c WHERE c.task_id=tasks.id)")
        message_columns = {row["name"] for row in db.execute("PRAGMA table_info(conversation_messages)")}
        for name, definition in (("command", "TEXT"), ("plan_only", "INTEGER")):
            if name not in message_columns:
                db.execute(f"ALTER TABLE conversation_messages ADD COLUMN {name} {definition}")
        if "turn_plan_only" not in {row["name"] for row in db.execute("PRAGMA table_info(conversations)")}:
            db.execute("ALTER TABLE conversations ADD COLUMN turn_plan_only INTEGER NOT NULL DEFAULT 0")
        if "controller_protocol" not in {row["name"] for row in db.execute("PRAGMA table_info(conversations)")}:
            db.execute("ALTER TABLE conversations ADD COLUMN controller_protocol INTEGER NOT NULL DEFAULT 0")
        chat_columns = {row["name"] for row in db.execute("PRAGMA table_info(conversations)")}
        for name, definition in (("native_mode", "TEXT NOT NULL DEFAULT 'direct'"), ("goal_json", "TEXT")):
            if name not in chat_columns:
                db.execute(f"ALTER TABLE conversations ADD COLUMN {name} {definition}")
                if name == 'native_mode':
                    db.execute("UPDATE conversations SET native_mode=CASE WHEN turn_plan_only=1 THEN 'plan' ELSE (SELECT codex_mode FROM tasks WHERE id=task_id) END")
        if "cwd" not in {row["name"] for row in db.execute("PRAGMA table_info(schedules)")}:
            db.execute("ALTER TABLE schedules ADD COLUMN cwd TEXT")
            db.execute("""UPDATE schedules SET cwd=(SELECT cwd FROM ai_presets WHERE id=schedules.preset_id)
                          WHERE cwd IS NULL""")


def now():
    return int(time.time())


def one(sql, params=()):
    with connect() as db:
        row = db.execute(sql, params).fetchone()
        return dict(row) if row else None


def many(sql, params=()):
    with connect() as db:
        return [dict(row) for row in db.execute(sql, params).fetchall()]


def event(task_id, kind, message):
    with connect() as db:
        db.execute("INSERT INTO events(task_id,kind,message,created_at) VALUES(?,?,?,?)",
                   (task_id, kind, message[:40000], now()))


# Approval is an explicit user event, never inferred from automatic delivery.
TASK_REVIEW_SELECT = """SELECT tasks.*,
    (status IN ('waiting_review','waiting_input','delivered') AND COALESCE(error,'')=''
     AND COALESCE((SELECT MAX(id) FROM events WHERE task_id=tasks.id AND kind='approved'),0)
       > COALESCE((SELECT MAX(id) FROM events WHERE task_id=tasks.id
                   AND kind IN ('created','start','finished','result','comment','resume','message_queued','error')),0)
     AND NOT EXISTS (SELECT 1 FROM conversation_messages WHERE task_id=tasks.id
                     AND state IN ('queued','submitting'))
    ) AS human_approved,
    EXISTS (SELECT 1 FROM conversation_messages WHERE task_id=tasks.id AND state IN ('queued','submitting'))
    AS pending_input FROM tasks"""


def approve_task(task_id):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(TASK_REVIEW_SELECT + " WHERE tasks.id=?", (task_id,)).fetchone()
        pending = conn.execute("SELECT 1 FROM conversation_messages WHERE task_id=? AND state IN ('queued','submitting')", (task_id,)).fetchone()
        if not row or row['status'] not in {'waiting_review', 'waiting_input', 'delivered'} or row['error'] or pending:
            raise ValueError("Task has no completed result ready for approval")
        chat = conn.execute("SELECT runtime_state,state FROM conversations WHERE task_id=?", (task_id,)).fetchone()
        if chat and (chat['runtime_state'] not in {'idle', 'stopped'} or chat['state'] in {'opening', 'closing', 'interrupted'}):
            raise ValueError("Conversation is still active or needs recovery")
        if not row['human_approved']:
            # Keep an interactive conversation open for subsequent messages.
            status = 'delivered' if row['status'] == 'waiting_review' else row['status']
            conn.execute("UPDATE tasks SET status=?,version=version+1,updated_at=? WHERE id=?", (status, now(), task_id))
            conn.execute("INSERT INTO events(task_id,kind,message,created_at) VALUES(?,?,?,?)", (task_id, 'approved', '使用者驗收完成', now()))
    return one(TASK_REVIEW_SELECT + " WHERE tasks.id=?", (task_id,))


def create_task(title, prompt, machine, provider, cwd, discussion=False, review=False, backup=True,
                codex_model=None, codex_effort=None, agy_model=None, agy_effort=None,
                plan_only=False, interactive=False, codex_mode='direct'):
    from slash_commands import creation_settings
    settings = creation_settings(prompt, provider, plan_only)
    prompt, plan_only = settings['prompt'], settings['plan_only']
    codex_mode = settings.get('codex_mode', codex_mode)
    if plan_only and codex_mode == 'goal':
        from fastapi import HTTPException
        raise HTTPException(400, 'plan_only 與 codex_mode=goal 不能同時使用')
    if plan_only and provider == 'codex' and interactive:
        codex_mode = 'plan'
    if codex_mode not in {'direct', 'plan', 'goal'}:
        raise ValueError('Unknown Codex mode')
    if codex_mode != 'direct':
        from fastapi import HTTPException
        if machine != 'vps' or provider != 'codex' or discussion or not interactive:
            raise HTTPException(400, 'Codex 原生 Plan／Goal 需要 VPS Codex 持續對話（interactive=true）')
        plan_only = codex_mode == 'plan'
    if plan_only:
        backup = review = False
    title = (title or '').strip()
    if not title:
        from task_titles import generate_title
        title = generate_title(prompt)
    task_id = secrets.token_hex(8)
    ts = now()
    with connect() as db:
        db.execute("""INSERT INTO tasks(id,title,prompt,machine,provider,cwd,discussion,review,backup,
                      codex_model,codex_effort,agy_model,agy_effort,plan_only,created_at,updated_at,codex_mode)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (task_id, title, prompt, machine, provider, cwd, int(discussion), int(review), int(backup),
                    codex_model, codex_effort, agy_model, agy_effort, int(plan_only), ts, ts, codex_mode))
        db.execute("INSERT INTO events(task_id,kind,message,created_at) VALUES(?,?,?,?)",
                   (task_id, "created", "任務已排隊", ts))
        if interactive:
            db.execute("INSERT INTO conversations(task_id,native_mode) VALUES (?,?)", (task_id, codex_mode))
            db.execute("INSERT INTO conversation_messages(task_id,client_id,text,created_at) VALUES (?,?,?,?)",
                       (task_id, "initial", prompt, ts))
    return one("SELECT * FROM tasks WHERE id=?", (task_id,))


def progress_messages(task_id):
    return [row['message'] for row in many("SELECT message FROM events WHERE task_id=? AND kind='progress'", (task_id,))]


def record_conversation_mode(task_id, plan_only):
    with connect() as conn:
        conn.execute("UPDATE conversations SET turn_plan_only=? WHERE task_id=?", (int(plan_only), task_id))
        conn.execute("UPDATE tasks SET phase=?,updated_at=? WHERE id=?", ('plan' if plan_only else 'work', now(), task_id))


def record_task_output(task_id, output):
    """Persist substantive conversation output without changing lifecycle state."""
    if output:
        with connect() as conn:
            conn.execute("UPDATE tasks SET output=?,updated_at=?,version=version+1 WHERE id=?",
                         (output, now(), task_id))


def record_task_backup(task_id, url):
    with connect() as conn:
        conn.execute("UPDATE tasks SET github_url=?,updated_at=?,version=version+1 WHERE id=?",
                     (url, now(), task_id))


def list_ai_presets():
    rows = many("SELECT * FROM ai_presets ORDER BY is_default DESC, name COLLATE NOCASE")
    for row in rows:
        row.pop("cwd", None)  # Retained in storage only to migrate older schedules.
    return rows


def save_ai_preset(name, provider, machine, codex_model=None, codex_effort=None,
                   agy_model=None, agy_effort=None, review=False, backup=True,
                   is_default=False, preset_id=None):
    preset_id = preset_id or secrets.token_hex(8)
    ts = now()
    with connect() as db:
        if is_default:
            db.execute("UPDATE ai_presets SET is_default=0 WHERE is_default=1")
        if db.execute("SELECT 1 FROM ai_presets WHERE id=?", (preset_id,)).fetchone():
            db.execute("""UPDATE ai_presets SET name=?,provider=?,codex_model=?,codex_effort=?,
                          agy_model=?,agy_effort=?,machine=?,review=?,backup=?,
                          is_default=?,updated_at=? WHERE id=?""",
                       (name, provider, codex_model, codex_effort, agy_model, agy_effort,
                        machine, int(review), int(backup), int(is_default), ts, preset_id))
        else:
            db.execute("""INSERT INTO ai_presets(id,name,provider,codex_model,codex_effort,
                          agy_model,agy_effort,machine,cwd,review,backup,is_default,created_at,updated_at)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (preset_id, name, provider, codex_model, codex_effort,
                        agy_model, agy_effort, machine, "", int(review), int(backup),
                        int(is_default), ts, ts))
    result = one("SELECT * FROM ai_presets WHERE id=?", (preset_id,))
    result.pop("cwd", None)
    return result


def delete_ai_preset(preset_id):
    with connect() as db:
        return db.execute("DELETE FROM ai_presets WHERE id=?", (preset_id,)).rowcount > 0


def update(task_id, expected_version, **fields):
    allowed = {"status", "phase", "thread_codex", "thread_agy", "output", "error",
               "lease_owner", "lease_until", "resume_at", "attempts", "github_url", "prompt"}
    if not fields or not set(fields) <= allowed:
        raise ValueError("Invalid task update")
    assignments = ",".join(f"{key}=?" for key in fields)
    with connect() as db:
        result = db.execute(f"UPDATE tasks SET {assignments},version=version+1,updated_at=? WHERE id=? AND version=?",
                            (*fields.values(), now(), task_id, expected_version))
        if result.rowcount != 1:
            raise ValueError("Task changed; reload before writing")
    return one("SELECT * FROM tasks WHERE id=?", (task_id,))


def claim(machine, owner, lease_seconds=90):
    ts = now()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        candidates = db.execute("""SELECT * FROM tasks WHERE machine=? AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.task_id=tasks.id) AND
            ((status='queued') OR (status='upload_pending' AND resume_at<=?)
              OR (status='waiting_quota' AND resume_at<=?))
            ORDER BY created_at""", (machine, ts, ts)).fetchall()
        row = None
        for candidate in candidates:
            if machine != "vps" or acquire_workspace(db, candidate["id"], candidate["execution_cwd"] or candidate["cwd"]):
                row = candidate
                break
        if not row:
            return None
        result = db.execute("""UPDATE tasks SET status='running',lease_owner=?,lease_until=?,
            attempts=attempts+1,version=version+1,updated_at=? WHERE id=? AND version=?""",
            (owner, ts + lease_seconds, ts, row["id"], row["version"]))
        if result.rowcount != 1:
            return None
        return dict(db.execute("SELECT * FROM tasks WHERE id=?", (row["id"],)).fetchone())


def heartbeat(task_id, owner, lease_seconds=90):
    with connect() as db:
        result = db.execute("""UPDATE tasks SET lease_until=?,updated_at=?
            WHERE id=? AND status='running' AND lease_owner=?""",
            (now() + lease_seconds, now(), task_id, owner))
        return result.rowcount == 1


def finish(task_id, owner, status, output="", error=None, resume_at=None, phase=None):
    if status not in {"delivered", "waiting_review", "waiting_quota", "upload_pending", "failed", "paused", "canceled"}:
        raise ValueError("Invalid terminal status")
    with connect() as db:
        result = db.execute("""UPDATE tasks SET status=?,output=?,error=?,resume_at=?,
            phase=COALESCE(?,phase),lease_owner=NULL,lease_until=NULL,
            version=version+1,updated_at=? WHERE id=? AND lease_owner=? AND status='running'""",
            (status, output, error, resume_at, phase, now(), task_id, owner))
        if result.rowcount != 1:
            raise ValueError("Task lease was lost")
        db.execute("DELETE FROM workspace_locks WHERE task_id=?", (task_id,))


def stale():
    return many("SELECT * FROM tasks WHERE status='running' AND lease_until<?", (now(),))


def add_comment(task_id, text, author):
    task = one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise KeyError(task_id)
    event(task_id, "comment", json.dumps({"author": author, "text": text}, ensure_ascii=False))
    with connect() as db:
        db.execute("UPDATE tasks SET version=version+1,updated_at=? WHERE id=?", (now(), task_id))


def record_quota(result, report, source):
    with connect() as conn:
        cursor = conn.execute(
            "INSERT INTO quota_history(checked_at,available,source,result_json,report_json) VALUES(?,?,?,?,?)",
            (result["checked_at"], int(result["available"]), source,
             json.dumps(result, ensure_ascii=False),
             json.dumps(report, ensure_ascii=False) if report is not None else None))
        return cursor.lastrowid


def quota_history(limit=50, before=None):
    rows = many("SELECT id,source,result_json FROM quota_history WHERE (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?",
                (before, before, limit + 1))
    items = [dict(json.loads(row["result_json"]), id=row["id"], source=row["source"])
             for row in rows[:limit]]
    return {"items": items, "next_before": items[-1]["id"] if len(rows) > limit else None}


def overlap(left, right):
    a, b = Path(left).resolve(), Path(right).resolve()
    return a == b or a in b.parents or b in a.parents


@lru_cache(maxsize=512)
def workspace_path(cwd):
    """Sibling subdirectories share one checkout's index and HEAD too."""
    try:
        result = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=3)
        if result.returncode == 0:
            return str(Path(result.stdout.strip()).resolve())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return str(Path(cwd).resolve())


def max_concurrency():
    return max(1, int(os.environ.get("AI_MANAGER_MAX_CONCURRENCY", "4")))


def available_slots():
    occupied = one("SELECT COUNT(*) AS n FROM (SELECT task_id FROM workspace_locks UNION SELECT id FROM tasks WHERE machine='vps' AND status='running')")["n"]
    return max(0, max_concurrency() - occupied)


def acquire_workspace(conn, task_id, cwd, turn_id=None):
    cwd = workspace_path(str(cwd))
    occupied = {r[0] for r in conn.execute("SELECT task_id FROM workspace_locks UNION SELECT id FROM tasks WHERE machine='vps' AND status='running'")}
    if task_id not in occupied and len(occupied) >= max_concurrency():
        conn.execute("UPDATE tasks SET queue_reason=? WHERE id=?", (f"並行上限 {max_concurrency()} 已滿", task_id))
        return False
    for lock in conn.execute("SELECT * FROM workspace_locks WHERE task_id!=?", (task_id,)):
        if overlap(cwd, workspace_path(lock["cwd"])):
            conn.execute("UPDATE tasks SET queue_reason=? WHERE id=?", ("工作目錄使用中；等待安全隔離或釋放", task_id))
            return False
    # Also cover jobs started before this migration.
    for task in conn.execute("SELECT id,COALESCE(execution_cwd,cwd) AS cwd FROM tasks WHERE machine='vps' AND status='running' AND id!=? AND NOT EXISTS (SELECT 1 FROM conversations c WHERE c.task_id=tasks.id)", (task_id,)):
        if overlap(cwd, workspace_path(task["cwd"])):
            return False
    conn.execute("INSERT INTO workspace_locks(task_id,cwd,turn_id,acquired_at) VALUES (?,?,?,?) "
                 "ON CONFLICT(task_id) DO UPDATE SET turn_id=COALESCE(excluded.turn_id,workspace_locks.turn_id)",
                 (task_id, str(Path(cwd).resolve()), turn_id, now()))
    conn.execute("UPDATE tasks SET queue_reason=NULL WHERE id=?", (task_id,))
    return True
