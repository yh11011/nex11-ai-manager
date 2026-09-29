"""Persistent task state. Every state change is committed before it is reported."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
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
        CREATE TABLE IF NOT EXISTS tasks (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT NOT NULL,
          machine TEXT NOT NULL, provider TEXT NOT NULL,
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
        """)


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


def create_task(title, prompt, machine, provider, cwd, discussion=False, review=False, backup=True):
    task_id = secrets.token_hex(8)
    ts = now()
    with connect() as db:
        db.execute("""INSERT INTO tasks(id,title,prompt,machine,provider,cwd,discussion,review,backup,created_at,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                   (task_id, title, prompt, machine, provider, cwd, int(discussion), int(review), int(backup), ts, ts))
        db.execute("INSERT INTO events(task_id,kind,message,created_at) VALUES(?,?,?,?)",
                   (task_id, "created", "任務已排隊", ts))
    return one("SELECT * FROM tasks WHERE id=?", (task_id,))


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
        row = db.execute("""SELECT * FROM tasks WHERE machine=? AND
            ((status='queued') OR (status='upload_pending' AND resume_at<=?)
              OR (status='waiting_quota' AND resume_at<=?))
            ORDER BY created_at LIMIT 1""", (machine, ts, ts)).fetchone()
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


def stale():
    return many("SELECT * FROM tasks WHERE status='running' AND lease_until<?", (now(),))


def add_comment(task_id, text, author):
    task = one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise KeyError(task_id)
    event(task_id, "comment", json.dumps({"author": author, "text": text}, ensure_ascii=False))
    with connect() as db:
        db.execute("UPDATE tasks SET version=version+1,updated_at=? WHERE id=?", (now(), task_id))
