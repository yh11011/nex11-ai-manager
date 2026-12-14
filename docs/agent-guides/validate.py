#!/usr/bin/env python3
"""Read-only checks for this host's dual-harness guidance, hooks, skills, and project maps."""
from pathlib import Path
import json
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
WORKFLOW_ROOT = Path('/home/ubuntu/ai-workflow')
if str(WORKFLOW_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKFLOW_ROOT))
from guards.git_guard import check_project_map_and_agents


def _validate_hooks_and_skills(errors: list[str]) -> None:
    agy_hooks = Path('/home/ubuntu/.gemini/config/hooks.json')
    agy_skills_cfg = Path('/home/ubuntu/.gemini/config/skills.json')
    codex_hooks = Path('/home/ubuntu/.codex/hooks.json')
    for cfg in (agy_hooks, agy_skills_cfg, codex_hooks):
        if not cfg.is_file():
            errors.append(f'Missing global config: {cfg}')
            continue
        try:
            data = json.loads(cfg.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                errors.append(f'Invalid JSON root in {cfg}')
        except json.JSONDecodeError as exc:
            errors.append(f'Broken JSON in {cfg}: {exc}')

    codex_skills_dir = Path('/home/ubuntu/.codex/skills')
    agy_skills_dir = Path('/home/ubuntu/.gemini/antigravity-cli/skills')
    codex_names = set()
    if codex_skills_dir.is_dir():
        for d in sorted(codex_skills_dir.iterdir()):
            if d.name.startswith('.') or not d.is_dir():
                continue
            codex_names.add(d.name)
            if not (d / 'SKILL.md').is_file():
                errors.append(f'Skill directory missing SKILL.md: {d}')
    if agy_skills_dir.is_dir():
        agy_names = set()
        for d in sorted(agy_skills_dir.iterdir()):
            if d.name.startswith('.'):
                continue
            agy_names.add(d.name)
            if not (d / 'SKILL.md').is_file():
                errors.append(f'Antigravity skill missing SKILL.md: {d}')
        missing_in_agy = codex_names - agy_names
        if missing_in_agy:
            errors.append(f'Skills missing in Antigravity CLI dir: {sorted(missing_in_agy)}')


def validate() -> int:
    errors = []
    projects = json.loads((ROOT / 'projects.json').read_text(encoding='utf-8'))
    codex_global = Path('/home/ubuntu/.codex/AGENTS.md')
    agy_global = Path('/home/ubuntu/.gemini/AGENTS.md')

    if not codex_global.is_file() or not agy_global.is_file():
        errors.append('Global AGENTS.md missing in ~/.codex or ~/.gemini')
        global_text = ''
    else:
        codex_bytes = codex_global.read_bytes()
        agy_bytes = agy_global.read_bytes()
        if codex_bytes != agy_bytes:
            errors.append('Global AGENTS.md drift between ~/.codex/AGENTS.md and ~/.gemini/AGENTS.md')
        if len(codex_bytes) > 24000:
            errors.append(f'Global AGENTS.md exceeds 24 KB limit: {len(codex_bytes)} bytes')
        global_text = codex_bytes.decode('utf-8', errors='replace')

    for phrase in ['終極目標', '一次只問一個問題', '拿不出證據就不算完成', '治本', 'PROJECT_MAP.md']:
        if phrase not in global_text:
            errors.append(f'Global instruction missing required phrase: {phrase}')

    _validate_hooks_and_skills(errors)

    for item in projects:
        root = Path(item['root'])
        for name in ['AGENTS.md', 'PROJECT_MAP.md']:
            path = root / name
            if not path.is_file():
                errors.append(f'Missing: {path}')
                continue
            text = path.read_text(encoding='utf-8')
            if '# CLAUDE.md' in text or 'EnterPlanMode' in text:
                errors.append(f'Legacy instructions: {path}')
            if len(text.encode('utf-8')) > 16000:
                errors.append(f'Oversized guidance: {path}')
            if name == 'PROJECT_MAP.md':
                errors.extend(check_project_map_and_agents(root))
                if len(re.findall(r'^- \d{4}-\d{2}-\d{2}：', text, re.M)) > 20:
                    errors.append(f'Too many update entries: {path}')
        if item.get('copy_of'):
            for name in ['AGENTS.md', 'PROJECT_MAP.md']:
                if (root / name).read_bytes() != (Path(item['copy_of']) / name).read_bytes():
                    errors.append(f'Checkout guidance drift: {root / name}')
        result = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=root,
                                capture_output=True, text=True)
        resolved_root = root.resolve()
        git_root = Path(result.stdout.strip()).resolve() if result.returncode == 0 else resolved_root
        chain = [codex_global]
        directories = [git_root]
        if resolved_root != git_root and resolved_root.is_relative_to(git_root):
            relative = resolved_root.relative_to(git_root)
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
    print(f'Validated {len(projects)} project scopes; dual-harness rules, hooks, skills and routes match.')
    return 0


if __name__ == '__main__':
    raise SystemExit(validate())
