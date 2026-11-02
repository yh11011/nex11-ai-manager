"""Offline, append-only journal for human-operated Codex tmux sessions.

No executor, tmux control, login, background polling or implicit HTTP requests.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import urllib.parse
import urllib.request
from uuid import uuid4

import external_records as schema

ROOT = Path.home() / '.openclaw/workspace/work-records/direct-tmux'
SESSIONS = Path.home() / '.codex/sessions'
MAX_LINE = 32 * 1024 * 1024
SOURCE_PATTERN = r'\d{4}/\d{2}/\d{2}/rollout-[A-Za-z0-9_-]+\.jsonl'


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@contextmanager
def spool(record_id, root=ROOT, create=False):
    if not re.fullmatch(schema.RECORD_ID, record_id):
        raise schema.RecordError('Invalid record ID')
    root = Path(root).absolute()
    if any(p.is_symlink() for p in [root, *root.parents]):
        raise schema.RecordError('Spool symlinks are forbidden')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.stat().st_mode & 0o077:
        raise schema.RecordError('Spool directory must be private (0700)')
    path = root / (record_id + '.sqlite3')
    flags = os.O_RDWR | os.O_NOFOLLOW | (os.O_CREAT | os.O_EXCL if create else 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise schema.RecordError('Spool must be a private regular file')
        conn = sqlite3.connect(path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            if create:
                conn.execute('CREATE TABLE info (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
                conn.execute('CREATE TABLE entries (seq INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    finally:
        os.close(fd)


def get(conn, key, default=None):
    row = conn.execute('SELECT value FROM info WHERE key=?', (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(conn, key, value):
    conn.execute('INSERT OR REPLACE INTO info VALUES(?,?)', (key, encode(value)))


def init_record(metadata, root=ROOT, record_id=None):
    schema.validate_metadata(metadata)
    record_id = record_id or 'ext-' + uuid4().hex
    # A supplied stable ID is safe to retry after a lost init response.
    try:
        with spool(record_id, root, create=True) as conn:
            put(conn, 'metadata', metadata)
    except FileExistsError:
        with spool(record_id, root) as conn:
            if get(conn, 'metadata') != metadata:
                raise schema.RecordError('Record ID already has different metadata')
    return {'id': record_id, 'storage': 'local', 'synchronized': False, 'execution_started': False}


def append(conn, kind, text, at=None, state=None, message_id=None):
    schema.safe_text(text)  # Check the whole message before splitting secrets across chunks.
    at = at or now()
    datetime.fromisoformat(at.replace('Z', '+00:00'))
    if kind not in {'user', 'assistant', 'event', 'status'} or (kind == 'status' and state not in schema.STATES):
        raise schema.RecordError('Unsupported entry kind/state')
    if kind != 'status' and state is not None:
        raise schema.RecordError('Only status may change state')
    if kind == 'status' and len(text) > schema.CHUNK_SIZE:
        raise schema.RecordError('Status note too long; use an event for long text')
    message_id = message_id or uuid4().hex
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', message_id):
        raise schema.RecordError('Invalid message ID')
    seq = conn.execute('SELECT COALESCE(MAX(seq),0) FROM entries').fetchone()[0]
    chunks = [text[i:i + schema.CHUNK_SIZE] for i in range(0, len(text), schema.CHUNK_SIZE)] or ['']
    for part, chunk in enumerate(chunks):
        entry = {'seq': seq + part + 1, 'message_id': message_id, 'kind': kind, 'part': part,
                 'final': part == len(chunks) - 1, 'text': chunk, 'at': at, 'state': state}
        conn.execute('INSERT INTO entries VALUES(?,?)', (entry['seq'], encode(entry)))


def add_entry(record_id, kind, text, root=ROOT, state=None, message_id=None):
    # Caller-supplied message ID makes manual append retries idempotent too.
    with spool(record_id, root) as conn:
        if message_id:
            old = [json.loads(row[0]) for row in conn.execute(
                "SELECT payload FROM entries WHERE json_extract(payload,'$.message_id')=? ORDER BY seq", (message_id,))]
            if old:
                if ''.join(e['text'] for e in old) != text or old[0]['kind'] != kind or old[0]['state'] != state:
                    raise schema.RecordError('Message ID already used with different content')
                return
        append(conn, kind, text, state=state, message_id=message_id)


@contextmanager
def source_file(relative):
    if not re.fullmatch(SOURCE_PATTERN, relative):
        raise schema.RecordError('Source must be a dated rollout relative path under ~/.codex/sessions')
    # Walk each component with O_NOFOLLOW, including the trusted root ancestors.
    parts = (SESSIONS.absolute() / relative).parts
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[1:-1]:
            new_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = new_fd
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise schema.RecordError('Source must be a regular file without hard links')
            yield stream
    finally:
        os.close(fd)


def collect(record_id, relative, root=ROOT):
    with source_file(relative) as stream, spool(record_id, root) as conn:
        meta = get(conn, 'metadata')
        first = stream.readline(MAX_LINE + 1)
        if not first.endswith(b'\n') or len(first) > MAX_LINE:
            raise schema.RecordError('Incomplete or oversized session metadata')
        header = json.loads(first)
        payload = header.get('payload', {})
        if header.get('type') != 'session_meta' or payload.get('cli_version') != '0.160.1':
            raise schema.RecordError('Only verified Codex 0.160.1 session format is supported')
        if payload.get('id') != meta['conversation_id'] or payload.get('cwd') != meta['cwd']:
            raise schema.RecordError('Session ID/cwd do not match this record')
        info = os.fstat(stream.fileno())
        cursor = get(conn, 'source')
        identity = [info.st_dev, info.st_ino]
        offset = cursor['offset'] if cursor else len(first)
        if cursor and (cursor['path'] != relative or cursor['identity'] != identity or info.st_size < offset):
            raise schema.RecordError('Source replaced or truncated; refusing an unsafe continuation')
        # Verify the entire consumed prefix without retaining the private source.
        stream.seek(0)
        digest = hashlib.sha256()
        remaining = offset
        while remaining:
            block = stream.read(min(1024 * 1024, remaining))
            if not block:
                raise schema.RecordError('Source shortened')
            digest.update(block)
            remaining -= len(block)
        if cursor and digest.hexdigest() != cursor['sha256']:
            raise schema.RecordError('Previously collected source changed')
        processed = 0
        # Bounded transaction; repeat collect to consume arbitrarily long sessions.
        while processed < 1000:
            line = stream.readline(MAX_LINE + 1)
            if len(line) > MAX_LINE:
                raise schema.RecordError('Source line exceeds 32 MiB; nothing in this batch was committed')
            if not line or not line.endswith(b'\n'):
                break
            row = json.loads(line)
            payload = row.get('payload', {})
            at = row.get('timestamp')
            if not isinstance(payload, dict) or not isinstance(at, str):
                raise schema.RecordError('Unsupported session row')
            if row.get('type') == 'response_item' and payload.get('type') == 'message' and payload.get('role') in {'user', 'assistant'}:
                # No tools, reasoning, system/developer text, account IDs or auth state.
                content = payload.get('content')
                if not isinstance(content, list) or any(not isinstance(x, dict) or x.get('type') not in {'input_text', 'output_text'} or not isinstance(x.get('text'), str) for x in content):
                    raise schema.RecordError('Non-text message requires explicit handling; no silent truncation')
                append(conn, payload['role'], ''.join(x['text'] for x in content), at=at)
            elif row.get('type') == 'event_msg':
                event = payload.get('type')
                states = {'task_started': 'running', 'task_complete': 'waiting_input', 'turn_aborted': 'interrupted'}
                if event in states:
                    append(conn, 'status', event, at=at, state=states[event])
            digest.update(line)
            offset += len(line)
            processed += 1
        put(conn, 'source', {'path': relative, 'identity': identity, 'offset': offset, 'sha256': digest.hexdigest()})
        return {'storage': 'local', 'synchronized': False, 'processed_lines': processed,
                'offset': offset, 'remaining_bytes': max(0, info.st_size - offset)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise schema.RecordError('Upload redirects are forbidden')


def upload_request(base, token, method, path, body=None):
    data = encode(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=30) as response:
        return json.load(response)


def upload_batch(rows):
    # Payloads are already serialized by encode(); JSON's default list separator
    # adds two bytes between entries. Count UTF-8 bytes, including the envelope.
    size = len(encode({'entries': []}).encode())
    entries = []
    for row in rows:
        payload = row[0]
        added = len(payload.encode()) + (2 if entries else 0)
        if size + added > schema.WIRE_BUDGET:
            break
        entries.append(json.loads(payload))
        size += added
    if not entries:
        raise schema.RecordError('A journal chunk exceeds the public wire budget')
    return entries


def sync(record_id, base, root=ROOT, token=None, transport=None):
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme != 'https' or not parsed.netloc or parsed.username or parsed.password or parsed.path not in {'', '/'} or parsed.query or parsed.fragment:
        raise schema.RecordError('Explicit HTTPS origin required')
    base = base.rstrip('/')
    # No login/config file discovery; never open auth.json or contact a server without a token.
    token = token or os.environ.get('AI_MANAGER_RECORDS_TOKEN', '')
    if not token:
        raise schema.RecordError('Existing AI_MANAGER_RECORDS_TOKEN required; automatic login is disabled')
    send = transport or upload_request
    with spool(record_id, root) as conn:
        destination = get(conn, 'destination')
        if destination and destination != base:
            raise schema.RecordError('This journal is bound to another upload origin')
        put(conn, 'destination', base)
        metadata = get(conn, 'metadata')
    path = '/ai/api/external-records/' + record_id
    remote = send(base, token, 'PUT', path, metadata)
    after = remote['last_seq']
    if type(after) is not int or after < 0:
        raise schema.RecordError('Invalid server cursor')
    # Snapshot local high-water mark; concurrent additions wait for the next explicit sync.
    with spool(record_id, root) as conn:
        end = conn.execute('SELECT COALESCE(MAX(seq),0) FROM entries').fetchone()[0]
    if after > end:
        raise schema.RecordError('Server has entries absent locally')
    # Validate the acknowledged prefix before continuing from the server cursor.
    chain = ''
    with spool(record_id, root) as conn:
        for row in conn.execute('SELECT payload FROM entries WHERE seq<=? ORDER BY seq', (after,)):
            chain = hashlib.sha256((chain + row[0]).encode()).hexdigest()
    if remote.get('chain_sha256') != chain:
        raise schema.RecordError('Server/local journal prefix mismatch')
    cursor = after
    while cursor < end:
        with spool(record_id, root) as conn:
            rows = conn.execute('SELECT payload FROM entries WHERE seq>? AND seq<=? ORDER BY seq LIMIT ?',
                                (cursor, end, schema.BATCH_SIZE)).fetchall()
        entries = upload_batch(rows)
        remote = send(base, token, 'POST', path + '/entries', {'entries': entries})
        if type(remote.get('last_seq')) is not int or remote['last_seq'] < entries[-1]['seq'] or remote['last_seq'] > end:
            raise schema.RecordError('Invalid upload acknowledgement')
        cursor = entries[-1]['seq']
    with spool(record_id, root) as conn:
        put(conn, 'last_sync', {'at': now(), 'seq': end, 'origin': base})
    return {'id': record_id, 'synchronized': True, 'synced_through': end, 'execution_started': False}


def inspect(record_id, root=ROOT):
    with spool(record_id, root) as conn:
        end = conn.execute('SELECT COALESCE(MAX(seq),0) FROM entries').fetchone()[0]
        synced = get(conn, 'last_sync')
        return {'id': record_id, 'storage': 'local', 'last_seq': end, 'last_sync': synced,
                'synchronized': bool(synced and synced['seq'] == end), 'execution_started': False,
                'metadata': get(conn, 'metadata'), 'source': get(conn, 'source')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    sub = parser.add_subparsers(dest='action', required=True)
    create = sub.add_parser('init', help='僅建立本機紀錄，不啟動 CLI')
    create.add_argument('--id')
    for key in ['title', 'cwd', 'conversation-id', 'session', 'window', 'pane', 'launch-command']:
        create.add_argument('--' + key, required=True)
    for action in ['append', 'collect', 'sync', 'show']:
        command = sub.add_parser(action)
        command.add_argument('id')
        if action == 'append':
            command.add_argument('--kind', choices=['user', 'assistant', 'event', 'status'], required=True)
            command.add_argument('--state', choices=sorted(schema.STATES))
            command.add_argument('--message-id', required=True)
        elif action == 'collect':
            command.add_argument('--source', required=True, help='YYYY/MM/DD/rollout-....jsonl 相對路徑')
        elif action == 'sync':
            command.add_argument('--url', required=True)
    args = parser.parse_args()
    if args.action == 'init':
        metadata = {key: getattr(args, key) for key in ['title', 'cwd', 'conversation_id', 'session', 'window', 'pane', 'launch_command']}
        result = init_record(dict(metadata, tool='codex'), args.root, args.id)
    elif args.action == 'append':
        add_entry(args.id, args.kind, sys.stdin.read(), args.root, args.state, args.message_id)
        result = inspect(args.id, args.root)
    elif args.action == 'collect':
        result = collect(args.id, args.source, args.root)
    elif args.action == 'sync':
        result = sync(args.id, args.url, args.root)
    else:
        result = inspect(args.id, args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Do not echo response bodies, tokens or private source text on failure.
        reason = str(exc) if isinstance(exc, schema.RecordError) else type(exc).__name__
        print(f'未完成：{reason}；本機已提交紀錄保留，未啟動執行器。', file=sys.stderr)
        sys.exit(1)
