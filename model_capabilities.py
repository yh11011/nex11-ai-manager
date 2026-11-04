"""Verified local CLI catalogs; no inference requests or API credentials."""
from __future__ import annotations

import re
import subprocess
from threading import Lock

import db
import quota

_lock = Lock()


def catalog(machine='vps', refresh=False):
    if machine != 'vps':
        providers = []
        for provider in ('codex', 'agy'):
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
        for provider in ('codex', 'agy'):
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
            'selection_policy': 'Balance task uncertainty, dependencies, risk and acceptance criteria. '
                                'Use lower capability/effort for simple low-risk work and stronger settings for '
                                'complex or high-risk work. Respect explicit user settings first. '
                                'Only escalate on evidence of capability shortfall, not network or quota failures.'}


def validate_selection(machine, provider, model, effort):
    selected = next((p for p in catalog(machine)['providers'] if p['provider'] == provider), None)
    item = next((m for m in selected['models'] if m['id'] == model), None) if selected else None
    if not item or effort not in item['efforts']:
        raise ValueError('Model/effort is not in the verified capability catalog; query capabilities again')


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
        result = subprocess.run(resolve(['agy', 'models']), capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise RuntimeError('Antigravity model query failed')
        models = []
        for line in result.stdout.splitlines():
            fields = line.split('\t', 1)
            if len(fields) != 2 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', fields[0]):
                continue
            # Gemini variants encode their thinking setting in the model ID.
            suffix = fields[0].rsplit('-', 1)[-1]
            efforts = [suffix] if fields[0].startswith('gemini-') and suffix in {'low', 'medium', 'high'} else ['low', 'medium', 'high', 'max']
            models.append({'id': fields[0], 'name': fields[1], 'efforts': efforts,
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
