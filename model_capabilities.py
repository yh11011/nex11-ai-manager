"""Verified local CLI catalogs; no inference requests or API credentials."""
from __future__ import annotations

import re
import subprocess
from threading import Lock

import db
import quota

_lock = Lock()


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
