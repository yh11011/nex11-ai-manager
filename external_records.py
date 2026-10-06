"""Pure validation shared by the passive external journal API and offline spool."""
from __future__ import annotations

import re
import shlex
from uuid import UUID

RECORD_ID = r"ext-[a-f0-9]{32}"
CHUNK_SIZE = 16384
BATCH_SIZE = 64
MAX_BODY = 2 * 1024 * 1024
WIRE_BUDGET = 120 * 1024  # Existing public /ai/ proxy limit is 128 KiB.
STATES = {'unknown', 'running', 'waiting_input', 'blocked', 'completed', 'failed', 'interrupted'}
SECRET = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}|\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})|\bBearer\s+[A-Za-z0-9._~-]{16,}|(?i:password|api[_-]?key|access[_-]?token|secret)\s*[=:]\s*["\']?[^\s"\']{12,}')


class RecordError(ValueError):
    """A safe, actionable error containing no source text or credentials."""


def safe_text(value):
    if SECRET.search(value):
        raise RecordError('疑似密鑰，停止記錄；請先移除來源中的憑證，再重試')
    if '\x00' in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise RecordError('Invalid text encoding')
    return value


def validate_metadata(meta):
    limits = {'title': 180, 'cwd': 1000, 'tool': 20, 'conversation_id': 36,
              'session': 100, 'window': 6, 'pane': 9, 'launch_command': 8000}
    if set(meta) != set(limits) or any(not isinstance(meta[k], str) or not 1 <= len(meta[k]) <= n for k, n in limits.items()):
        raise RecordError('Invalid metadata fields/lengths')
    if meta['tool'] != 'codex' or not re.fullmatch(r'[A-Za-z0-9_-]+', meta['session']) or not re.fullmatch(r'[0-9]+', meta['window']) or not re.fullmatch(r'%[0-9]+', meta['pane']):
        raise RecordError('Invalid tool or tmux locator')
    if not meta['title'].strip() or not meta['cwd'].startswith('/'):
        raise RecordError('Title and absolute cwd are required')
    if str(UUID(meta['conversation_id'])) != meta['conversation_id']:
        raise RecordError('Canonical conversation UUID required')
    for value in meta.values():
        safe_text(value)
    return meta


def validate_entry(entry):
    safe_text(entry['text'])
    if entry['kind'] == 'status':
        if entry['state'] not in STATES or entry['part'] != 0 or not entry['final']:
            raise RecordError('Status must be a complete entry with a valid state')
    elif entry['state'] is not None:
        raise RecordError('Only status entries may change state')
    return entry


def attach_command(meta):
    # Display only; never passed to a shell by the manager or recorder.
    return shlex.join(['tmux', 'attach-session', '-t', '=' + meta['session']])
