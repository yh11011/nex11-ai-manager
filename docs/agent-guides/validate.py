#!/usr/bin/env python3
"""Read-only checks for this host's installed guidance and map entrypoints."""
from pathlib import Path
import json
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def validate():
    errors = []
    projects = json.loads((ROOT / 'projects.json').read_text())
    global_file = Path('/home/ubuntu/.codex/AGENTS.md')
    global_text = global_file.read_text() if global_file.exists() else ''
    for phrase in ['獨立判斷', '不確定', '替代方案', '不反覆爭辯', 'PROJECT_MAP.md', 'push', '純文件']:
        if phrase not in global_text:
            errors.append(f'Global instruction missing: {phrase}')
    for item in projects:
        root = Path(item['root'])
        for name in ['AGENTS.md', 'PROJECT_MAP.md']:
            path = root / name
            if not path.is_file():
                errors.append(f'Missing: {path}')
                continue
            text = path.read_text()
            if '# CLAUDE.md' in text or 'EnterPlanMode' in text:
                errors.append(f'Legacy instructions: {path}')
            if len(text.encode()) > 16000:
                errors.append(f'Oversized guidance: {path}')
            if name == 'PROJECT_MAP.md':
                for line in text.splitlines():
                    if not line.startswith('|') or '---' in line:
                        continue
                    columns = line.split('|')
                    for column in columns[2:4]:
                        for relative in re.findall(r'`([^`]+)`', column):
                            if not (root / relative).exists():
                                errors.append(f'Broken map route: {root / relative}')
                if len(re.findall(r'^- \d{4}-\d{2}-\d{2}：', text, re.M)) > 20:
                    errors.append(f'Too many update entries: {path}')
        if item.get('copy_of'):
            for name in ['AGENTS.md', 'PROJECT_MAP.md']:
                if (root / name).read_bytes() != (Path(item['copy_of']) / name).read_bytes():
                    errors.append(f'Checkout guidance drift: {root / name}')
        # Model the documented discovery chain; this is not a live model evaluation.
        result = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=root,
                                capture_output=True, text=True)
        git_root = Path(result.stdout.strip()) if result.returncode == 0 else root
        chain = [global_file]
        directories = [git_root]
        if root != git_root:
            relative = root.relative_to(git_root)
            current = git_root
            for part in relative.parts:
                current = current / part
                directories.append(current)
        for directory in directories:
            override = directory / 'AGENTS.override.md'
            if override.exists():
                errors.append(f'Unexpected instruction override: {override}')
            agent = directory / 'AGENTS.md'
            if agent.exists():
                chain.append(agent)
        size = sum(p.stat().st_size for p in chain if p.exists())
        if size > 32768:
            errors.append(f'Instruction chain exceeds default 32 KiB: {root}')
        print(f'{root}: {len(chain)} instruction files, {size} bytes')
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 1
    print(f'Validated {len(projects)} project scopes; routes, copies and instruction chains match.')
    return 0


if __name__ == '__main__':
    raise SystemExit(validate())
