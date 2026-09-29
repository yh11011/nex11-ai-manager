#!/usr/bin/env python3
"""Check/install versioned local guidance; refuse unreviewed destination drift."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent
DEFAULT_STATE = Path.home() / '.local/state/codex-agent-guides/state.json'


def sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, path.stat().st_mode & 0o777 if path.exists() else 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def synchronize(manifest_path: Path, state_path: Path, install: bool = False) -> list[str]:
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('version') != 1:
        raise ValueError('Unsupported manifest version')
    root = manifest_path.resolve().parent
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    changes = []
    pending = []
    seen = set()
    for entry in manifest['entries']:
        source = (root / entry['source']).resolve()
        target = Path(entry['target'])
        if not source.is_relative_to(root) or not source.is_file():
            raise ValueError(f'Invalid source: {entry["source"]}')
        if (not target.is_absolute() or target.name not in ('AGENTS.md', 'PROJECT_MAP.md')
                or target.is_symlink() or target in seen):
            raise ValueError(f'Invalid/duplicate destination: {target}')
        if state_path.resolve() == target.resolve():
            raise ValueError('State path cannot be a destination')
        seen.add(target)
        data = source.read_bytes()
        expected = hashlib.sha256(data).hexdigest()
        actual = sha256(target)
        baseline = state.get(str(target), entry['initial_sha256'])
        if install and actual != expected and actual != baseline:
            raise ValueError(f'Local edits detected: {target}; merge into the source before installing')
        if actual != expected:
            changes.append(str(target))
        pending.append((target, data, actual, expected))
    # Preflight every destination before any write; no --force escape hatch.
    if install:
        for target, data, actual, expected in pending:
            if sha256(target) != actual or target.is_symlink():
                raise ValueError(f'Destination changed during install: {target}')
            if actual != expected:
                atomic_write(target, data)
            state[str(target)] = expected
        atomic_write(state_path, (json.dumps(state, indent=2) + '\n').encode())
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='Read-only comparison (default)')
    mode.add_argument('--install', action='store_true', help='Install only absent or unchanged targets')
    parser.add_argument('--manifest', type=Path, default=ROOT / 'manifest.json')
    parser.add_argument('--state', type=Path, default=DEFAULT_STATE)
    args = parser.parse_args()
    try:
        changes = synchronize(args.manifest, args.state, args.install)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f'Guidance sync failed: {error}\n')
    for target in changes:
        print(('Installed: ' if args.install else 'Different: ') + target)
    if not changes:
        print('All managed guidance files match.')
    return 0 if args.install or not changes else 1


if __name__ == '__main__':
    raise SystemExit(main())
