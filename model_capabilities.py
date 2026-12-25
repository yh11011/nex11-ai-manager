"""Verified local CLI catalogs; no inference requests or API credentials."""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from threading import Lock

import db
import quota

_lock = Lock()
_usage_cache: dict = {"checked_at": 0, "data": None}
_cap_cache: dict = {"checked_at": 0, "data": None}

USAGE_CACHE_TTL = 60
CAPABILITIES_CACHE_TTL = 300

BUILTIN_SLASH_COMMANDS = [
    {"name": "/goal", "description": "Run until the specified goal is completely finished (autonomous loop)."},
    {"name": "/plan", "description": "Plan carefully and produce an implementation plan before executing."},
    {"name": "/boost", "description": "Invoke the multi-agent orchestrator for complex debugging or architecture tasks."},
    {"name": "/grill-me", "description": "Align on ambiguous requirements via interactive questions before acting."},
    {"name": "/teamwork", "description": "Coordinate multi-milestone autonomous team execution."},
    {"name": "/compact", "description": "Compact conversation context to free up context window."},
    {"name": "/usage", "description": "Show session token usage and account quota."},
    {"name": "/schedule", "description": "Set up a recurring or one-shot scheduled prompt."},
    {"name": "/browser", "description": "Drive Chrome browser for interactive web workflows."},
    {"name": "/learn", "description": "Persist corrections or learned workflows for future tasks."},
]


EFFORT_SUFFIXES = {'low', 'medium', 'high', 'xhigh'}

TIER_GUIDANCE = {
    'simple': 'Low-risk or mechanical work (file inspection, formatting, small docs, straightforward edits): prefer fast/low-medium models such as gemini-4-carbon-low/medium or gemini-4-hydrogen-low/medium.',
    'moderate': 'Standard feature implementation, multi-file edits, or bug fixes: prefer balanced models such as gemini-4-neon-medium, claude-sonnet-5-5-medium, or gemini-4-carbon-high.',
    'complex': 'Architecture design, tricky debugging, deep code review, or high-risk changes: prefer high-capability models such as gemini-4-neon-high/xhigh, claude-opus-5-5-medium/high, or orchestrator models.',
}


def catalog(machine='vps', refresh=False, provider_filter=None):
    target_providers = tuple(provider_filter) if provider_filter else ('codex', 'agy')
    if machine != 'vps':
        providers = []
        for provider in target_providers:
            saved = db.load_model_capabilities(machine, provider)
            available = bool(saved and saved['models'] and db.now() - saved['checked_at'] <= 86400)
            providers.append({'provider': provider, 'available': available,
                              'checked_at': saved['checked_at'] if saved else None,
                              'models': saved['models'] if available else [],
                              'stale': not available})
        return {'machine': machine, 'available': any(p['available'] for p in providers),
                'providers': providers, 'error': None if any(p['available'] for p in providers) else 'Desktop has not reported current model capabilities'}
    providers = []
    with _lock:
        for provider in target_providers:
            saved = db.load_model_capabilities(machine, provider)
            fresh = saved and db.now() - saved['checked_at'] < 300
            error = None
            if refresh or not fresh:
                try:
                    models = probe_models(provider)
                    db.save_model_capabilities(machine, provider, models)
                    saved = db.load_model_capabilities(machine, provider)
                except Exception:
                    error = 'CLI capability query failed'
            usable = bool(saved and db.now() - saved['checked_at'] <= 86400)
            providers.append({'provider': provider, 'available': usable,
                              'checked_at': saved['checked_at'] if saved else None,
                              'stale': bool(error), 'error': error,
                              'models': saved['models'] if usable else []})
    return {'machine': machine, 'available': any(p['available'] for p in providers),
            'providers': providers,
            'tier_guidance': TIER_GUIDANCE,
            'selection_policy': 'Balance task uncertainty, dependencies, risk and acceptance criteria. '
                                'Use lower capability/effort for simple low-risk work and stronger settings for '
                                'complex or high-risk work. Respect explicit user settings first. '
                                'Only escalate on evidence of capability shortfall, not network or quota failures.'}


def parse_agy_usage_output(stdout: str) -> dict:
    buckets_map: dict[str, dict] = {}
    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 3:
            continue
        family, metric, value = parts[0], parts[1], parts[2]
        reset_at = parts[3] if len(parts) >= 4 and parts[3] else None
        bucket = buckets_map.setdefault(family, {
            "family": family,
            "weekly_remaining_pct": None,
            "weekly_reset_at": None,
            "five_hour_remaining_pct": None,
            "five_hour_reset_at": None,
            "disabled": False,
        })
        metric_low = metric.lower()
        val_low = value.lower()
        pct: int | None = None
        if val_low == "disabled":
            bucket["disabled"] = True
        else:
            m = re.match(r"^(\d+(?:\.\d+)?)%$", value)
            if m:
                pct = int(round(float(m.group(1))))
        if "weekly" in metric_low:
            bucket["weekly_remaining_pct"] = pct
            bucket["weekly_reset_at"] = reset_at
        elif "five hour" in metric_low or "5 hour" in metric_low or "5h" in metric_low:
            bucket["five_hour_remaining_pct"] = pct
            bucket["five_hour_reset_at"] = reset_at
    buckets = list(buckets_map.values())
    warnings: list[str] = []
    for b in buckets:
        if b["disabled"] or b["weekly_remaining_pct"] == 0 or b["five_hour_remaining_pct"] == 0:
            warnings.append(
                f"{b['family']} 配額已歸零或停用（weekly={b['weekly_remaining_pct']}%, 5h={b['five_hour_remaining_pct']}%, disabled={b['disabled']}）"
            )
    return {"available": bool(buckets), "buckets": buckets, "warnings": warnings}


def probe_agy_usage(refresh: bool = False) -> dict:
    now_ts = int(time.time())
    with _lock:
        if not refresh and _usage_cache["data"] is not None and (now_ts - _usage_cache["checked_at"]) < USAGE_CACHE_TTL:
            return _usage_cache["data"]
    try:
        from cli_paths import resolve
        proc = subprocess.run(resolve(["agy", "usage"]), capture_output=True, text=True, timeout=10)
        if proc.returncode == 0 and proc.stdout.strip():
            parsed = parse_agy_usage_output(proc.stdout)
            data = {"checked_at": now_ts, **parsed, "error": None}
        else:
            err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:200]
            data = {"checked_at": now_ts, "available": False, "buckets": [], "warnings": [], "error": err}
    except Exception as exc:
        data = {"checked_at": now_ts, "available": False, "buckets": [], "warnings": [], "error": str(exc)[:200]}
    with _lock:
        _usage_cache["checked_at"] = now_ts
        _usage_cache["data"] = data
    return data


def _scan_installed_skills(max_skills: int = 120) -> list[str]:
    home = Path.home()
    roots = [
        Path(os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or (home / ".gemini" / "antigravity")) / "builtin" / "skills",
        home / ".gemini" / "config" / "plugins",
        home / ".agents" / "skills",
        home / ".codex" / "skills",
    ]
    names: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        pattern = "*/skills/*/SKILL.md" if root.name == "plugins" else "*/SKILL.md"
        for skill_md in root.glob(pattern):
            try:
                head = skill_md.read_text(encoding="utf-8", errors="replace")[:600]
            except OSError:
                continue
            m = re.search(r"^name:\s*['\"]?([A-Za-z0-9_.:-]+)['\"]?\s*$", head, re.MULTILINE)
            skill_name = m.group(1).strip() if m else skill_md.parent.name
            if skill_name:
                names.add(skill_name)
    return sorted(names)[:max_skills]


def probe_agy_capabilities(refresh: bool = False) -> dict:
    now_ts = int(time.time())
    with _lock:
        if not refresh and _cap_cache["data"] is not None and (now_ts - _cap_cache["checked_at"]) < CAPABILITIES_CACHE_TTL:
            return _cap_cache["data"]
    from cli_paths import resolve
    agents: list[str] = []
    try:
        p_ag = subprocess.run(resolve(["agy", "agents"]), capture_output=True, text=True, timeout=8)
        if p_ag.returncode == 0:
            for line in p_ag.stdout.splitlines():
                tok = line.strip()
                if tok and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", tok):
                    agents.append(tok)
    except Exception:
        pass
    plugins: list[dict] = []
    try:
        p_pl = subprocess.run(resolve(["agy", "plugins", "list"]), capture_output=True, text=True, timeout=8)
        if p_pl.returncode == 0:
            for line in p_pl.stdout.splitlines():
                m = re.match(r"^\s*-\s+([A-Za-z0-9._-]+)\s+\(([^)]+)\)", line)
                if m:
                    plugins.append({"name": m.group(1), "status": m.group(2)})
    except Exception:
        pass
    skills = _scan_installed_skills()
    data = {
        "checked_at": now_ts,
        "slash_commands": BUILTIN_SLASH_COMMANDS,
        "agents": agents,
        "plugins": plugins,
        "skills_count": len(skills),
        "skills": skills,
        "acp_features": ["slash_commands", "namespaced_skills", "add_dirs", "agent", "interactive_ask_question", "strict_sandbox", "session_cancel"],
    }
    with _lock:
        _cap_cache["checked_at"] = now_ts
        _cap_cache["data"] = data
    return data


def agy_catalog(refresh=False):
    result = catalog('vps', refresh=refresh, provider_filter=('agy',))
    provider = result['providers'][0] if result['providers'] else {'available': False, 'models': [], 'stale': True, 'error': 'Unavailable'}
    return {
        'provider': 'agy',
        'available': provider['available'],
        'checked_at': provider.get('checked_at'),
        'stale': provider.get('stale', False),
        'error': provider.get('error'),
        'models': provider['models'],
        'quota': probe_agy_usage(refresh=refresh),
        'capabilities': probe_agy_capabilities(refresh=refresh),
        'tier_guidance': TIER_GUIDANCE,
        'selection_policy': result['selection_policy'],
    }


def validate_selection(machine, provider, model, effort):
    selected = next((p for p in catalog(machine, provider_filter=(provider,))['providers'] if p['provider'] == provider), None)
    item = next((m for m in selected['models'] if m['id'] == model), None) if selected else None
    if not item or effort not in item['efforts']:
        raise ValueError('Model/effort is not in the verified capability catalog; query capabilities again')


def resolve_agy_selection(model, effort=None):
    """Validate an Antigravity model and return (model_id, resolved_effort)."""
    info = agy_catalog(refresh=False)
    item = next((m for m in info['models'] if m['id'] == model), None)
    if not item:
        raise ValueError(f'Unknown Antigravity model "{model}"; call list_models first')
    chosen_effort = effort or item['default_effort']
    if chosen_effort not in item['efforts']:
        raise ValueError(f'Effort "{chosen_effort}" is not supported for "{model}"; allowed: {", ".join(item["efforts"])}')
    return item['id'], chosen_effort


def probe_models(provider):
    if provider == 'codex':
        models = [{'id': item.get('model') or item.get('id'),
                   'name': item.get('displayName') or item.get('model') or item.get('id'),
                   'default_effort': item.get('defaultReasoningEffort'),
                   'efforts': [e['reasoningEffort'] for e in item.get('supportedReasoningEfforts', [])
                               if e.get('reasoningEffort')]}
                  for item in quota.models() if not item.get('hidden') and (item.get('model') or item.get('id'))]
    else:
        from cli_paths import resolve
        result = subprocess.run(resolve(['agy', 'models']), capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError('Antigravity model query failed')
        models = []
        for line in result.stdout.splitlines():
            fields = line.split('\t', 1)
            if len(fields) != 2 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', fields[0]):
                continue
            model_id = fields[0].strip()
            name = fields[1].strip()
            # Variants like gemini-4-neon-xhigh or claude-opus-5-5-high encode effort in the ID.
            suffix = model_id.rsplit('-', 1)[-1]
            if suffix in EFFORT_SUFFIXES:
                efforts = [suffix]
            else:
                efforts = ['low', 'medium', 'high', 'xhigh']
            models.append({'id': model_id, 'name': name, 'efforts': efforts,
                           'default_effort': efforts[0] if len(efforts) == 1 else 'medium'})
    models = [m for m in models if m['efforts']]
    if not models:
        raise RuntimeError('CLI returned no verified model/effort combinations')
    return models


# Kept separate from desktop_api.py so capability reporting does not modify the
# installer/artifact routes used by the concurrently developed mobile client.
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field


class ReportedModel(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=300)
    efforts: list[str] = Field(min_length=1, max_length=10)
    default_effort: str | None = Field(default=None, max_length=20)


class ModelInventory(BaseModel):
    codex: list[ReportedModel] = Field(default_factory=list, max_length=200)
    agy: list[ReportedModel] = Field(default_factory=list, max_length=200)


def register_routes(app, machine_auth):
    @app.post('/ai/api/desktop/model-capabilities')
    def sync_models(body: ModelInventory, machine=Depends(machine_auth)):
        for provider in ('codex', 'agy'):
            models = [item.model_dump() for item in getattr(body, provider)]
            if any(any(e not in {'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'} for e in m['efforts']) or m['default_effort'] and m['default_effort'] not in m['efforts'] for m in models):
                raise HTTPException(400, 'Invalid model reasoning effort')
        for provider in ('codex', 'agy'):
            db.save_model_capabilities(machine, provider, [item.model_dump() for item in getattr(body, provider)])
        return {'ok': True}
