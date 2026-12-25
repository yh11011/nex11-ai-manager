"""Antigravity ACP adapter. One process owns one stage/session; no silent transport fallback."""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time

import db

LEADING_SLASH_COMMAND_RE = re.compile(r"^/([A-Za-z][A-Za-z0-9_-]*(?:::[A-Za-z0-9_-]+)*)(?=\s|$)")
CONTROL_ONLY_SLASH_COMMANDS = frozenset({"usage", "compact"})


def split_leading_slash_command(text: str) -> tuple[str, str, str] | None:
    """Split a leading Antigravity slash command while ignoring URLs and file paths.

    Returns (command_name_lower, raw_token, remainder_stripped) or None.
    """
    if not isinstance(text, str):
        return None
    match = LEADING_SLASH_COMMAND_RE.match(text)
    if not match:
        return None
    return match.group(1).lower(), match.group(0), text[match.end():].strip()


def is_control_slash_command(text: str) -> bool:
    parsed = split_leading_slash_command(text)
    return bool(parsed and parsed[0] in CONTROL_ONLY_SLASH_COMMANDS)


def prepend_context_preserving_slash(prompt: str, context: str | list[str]) -> str:
    """Insert context blocks without pushing a leading /command off index 0.

    Control-only commands (/usage, /compact) are returned untouched.
    """
    blocks = [context] if isinstance(context, str) else list(context)
    clean_blocks = [b.strip() for b in blocks if b and b.strip()]
    if not clean_blocks:
        return prompt
    parsed = split_leading_slash_command(prompt)
    if not parsed:
        return "\n\n".join([*clean_blocks, prompt])
    if parsed[0] in CONTROL_ONLY_SLASH_COMMANDS:
        return prompt.strip()
    head, sep, tail = prompt.partition("\n\n")
    parts = [head.strip(), *clean_blocks]
    if sep and tail.strip():
        parts.append(tail.strip())
    return "\n\n".join(parts)


class LocalACPBackend:
    """Default VPS backend talking directly to SQLite."""

    def __init__(self, task_id: str):
        self.task_id = task_id
        self.is_workbench = bool(db.workbench_for_task(task_id))

    def runtime(self, **fields):
        db.acp_runtime(self.task_id, **fields)

    def event(self, kind: str, message: str):
        db.event(self.task_id, kind, message)

    def is_canceled(self) -> bool:
        membership = db.workbench_for_task(self.task_id)
        task = db.one('SELECT status FROM tasks WHERE id=?', (self.task_id,))
        return (not task) or task['status'] == 'canceled' or bool(membership and membership['state'] != 'active')

    def heartbeat(self) -> bool:
        return bool(db.heartbeat(self.task_id, 'runner:' + self.task_id))

    def save_request(self, connection: str, method: str, body: dict) -> str:
        if self.is_workbench:
            return db.save_workbench_request(self.task_id, connection, method, body)
        key = db.save_acp_request(self.task_id, connection, method, body)
        try:
            import web_push
            step = db.plan_step_for_task(self.task_id)
            kind = '需要權限確認' if method == 'session/request_permission' else '需要回答問題'
            if step:
                plan = db.one('SELECT title FROM plans WHERE id=?', (step['plan_id'],))
                title_text = plan['title'] if plan else 'AI 計畫'
                web_push.notify_all(
                    title=f'AI Manager：{kind}',
                    body=f"{title_text} — 步驟 {step['seq']}：{step['title']}",
                    url=f"/ai/?plan={step['plan_id']}&step={step['id']}",
                    tag=f'acp-{key}',
                )
            else:
                web_push.notify_all(title=f'AI Manager：{kind}', body=f'任務 {self.task_id} 等待你的回應', url='/ai/', tag=f'acp-{key}')
        except Exception:
            pass
        return key

    def take_answer(self, key: str, connection: str):
        return db.take_workbench_answer(key, connection) if self.is_workbench else db.take_acp_answer(key, connection)

    def finish_request(self, key: str, state: str):
        if self.is_workbench:
            db.finish_workbench_request(key, state)
        else:
            db.finish_acp_request(key, state)

    def resolve_requests(self, connection: str):
        if self.is_workbench:
            db.resolve_workbench_requests(self.task_id, connection)
        else:
            db.resolve_acp_requests(self.task_id, connection)

    def expire_requests(self, connection: str):
        if self.is_workbench:
            db.expire_workbench_requests(self.task_id, connection)
        else:
            db.expire_acp_requests(self.task_id, connection)

    def settle_inputs(self, state: str):
        if self.is_workbench:
            db.settle_workbench_inputs(self.task_id, state)
        else:
            db.settle_acp_inputs(self.task_id, state)

    def take_inputs(self) -> list[dict]:
        return db.take_workbench_inputs(self.task_id) if self.is_workbench else db.take_acp_inputs(self.task_id)


class RemoteACPBackend:
    """HTTP-backed ACP backend used by the lightweight Windows agent."""

    def __init__(self, task_id: str, api_fn):
        self.task_id = task_id
        self.api = api_fn
        self.is_workbench = False
        self._last_output_push = 0.0
        self._last_output_len = 0

    def runtime(self, **fields):
        # Throttle streaming output updates slightly while always sending thread_id / pid changes immediately.
        if set(fields) == {'output'}:
            now_mono = time.monotonic()
            out_len = len(fields.get('output') or '')
            if (now_mono - self._last_output_push) < 0.8 and abs(out_len - self._last_output_len) < 512:
                return
            self._last_output_push = now_mono
            self._last_output_len = out_len
        self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/runtime', fields)

    def event(self, kind: str, message: str):
        self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/events', {'kind': kind, 'message': message[:40000]})

    def is_canceled(self) -> bool:
        try:
            row = self.api('GET', f'/ai/api/agent/tasks/{self.task_id}')
            return (not row) or row.get('status') == 'canceled'
        except Exception:
            return False

    def heartbeat(self) -> bool:
        try:
            res = self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/heartbeat', {})
            return bool(res and res.get('ok'))
        except Exception:
            return False

    def save_request(self, connection: str, method: str, body: dict) -> str:
        res = self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/request', {
            'connection': connection, 'method': method, 'params': body,
        })
        return res['key']

    def take_answer(self, key: str, connection: str):
        res = self.api('GET', f'/ai/api/agent/tasks/{self.task_id}/acp/request/{key}?connection={connection}')
        return res.get('response') if isinstance(res, dict) else None

    def finish_request(self, key: str, state: str):
        self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/request/{key}/finish', {'state': state})

    def resolve_requests(self, connection: str):
        self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/resolve', {'connection': connection})

    def expire_requests(self, connection: str):
        try:
            self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/expire', {'connection': connection})
        except Exception:
            pass

    def settle_inputs(self, state: str):
        try:
            self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/inputs/settle', {'state': state})
        except Exception:
            pass

    def take_inputs(self) -> list[dict]:
        res = self.api('POST', f'/ai/api/agent/tasks/{self.task_id}/acp/inputs/take', {})
        return res.get('inputs', []) if isinstance(res, dict) else []


def validate_form(params):
    schema = params.get('requestedSchema') or {}
    if schema.get('type') != 'object' or len(json.dumps(schema)) > 20000:
        raise ValueError('Unsupported Antigravity question schema')
    def references(value):
        if isinstance(value, dict):
            return any(key in ('$ref', '$dynamicRef') or references(item) for key, item in value.items())
        return isinstance(value, list) and any(references(item) for item in value)
    properties = schema.get('properties', {})
    if references(schema) or len(properties) > 30 or any(p.get('type') not in ('string', 'number', 'integer', 'boolean') for p in properties.values()):
        raise ValueError('Unsupported Antigravity question fields')


def validate_answer(method, params, result):
    if method == 'session/request_permission':
        outcome = result.get('outcome', {})
        if outcome == {'outcome': 'cancelled'}:
            return
        allowed = {option['optionId'] for option in params.get('options', [])}
        if outcome.get('outcome') != 'selected' or outcome.get('optionId') not in allowed:
            raise ValueError('Choose an option from the original permission request')
        if set(result) != {'outcome'} or set(outcome) != {'outcome', 'optionId'}:
            raise ValueError('Invalid permission response')
        return
    if method == 'elicitation/create' and params.get('mode') == 'form':
        validate_form(params)
        action = result.get('action')
        if action in ('cancel', 'decline') and set(result) == {'action'}:
            return
        if action != 'accept' or set(result) != {'action', 'content'}:
            raise ValueError('Invalid answer')
        import jsonschema
        try:
            jsonschema.validate(result['content'], params['requestedSchema'])
        except (jsonschema.ValidationError, jsonschema.SchemaError) as exc:
            raise ValueError('Answer does not match the requested fields') from exc
        return
    raise ValueError('Unsupported interaction')


class Client:
    def __init__(self, task_id, cwd, plan_only=False, backend=None, add_dirs=None, agent=None):
        self.task_id = task_id
        self.backend = backend or LocalACPBackend(task_id)
        self.is_workbench = bool(getattr(self.backend, 'is_workbench', False))
        self.connection = secrets.token_hex(16)
        self.session = None
        self.sequence = 0
        self.output = ''
        self.record = False
        self.last_heartbeat = 0
        self.pending = {}
        self.events = queue.Queue()
        self._deferred_events = []
        self.available_commands = None
        self.token_usage = {
            'input_tokens': 0,
            'cache_read_tokens': 0,
            'output_tokens': 0,
            'planner_turns': 0,
            'tool_calls': 0,
            'cache_hit_ratio': 0.0,
        }
        self._turn_usage = {'input_tokens': 0, 'cache_read_tokens': 0, 'output_tokens': 0}
        from cli_paths import resolve
        extra_flags = []
        for d in (add_dirs or []):
            if d:
                extra_flags.extend(['--add-dir', str(d)])
        if agent:
            extra_flags.extend(['--agent', str(agent)])
        argv = resolve(['agy', 'acp'] + (['--sandbox'] if plan_only else ['--dangerously-skip-permissions']) + extra_flags)
        popen_kwargs = dict(cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding='utf-8', errors='replace', bufsize=1)
        if os.name == 'nt':
            popen_kwargs['creationflags'] = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        else:
            popen_kwargs['start_new_session'] = True
        self.proc = subprocess.Popen(argv, **popen_kwargs)
        self.backend.runtime(pid=self.proc.pid)
        def read():
            try:
                for line in self.proc.stdout:
                    self.events.put(json.loads(line))
            except (ValueError, OSError):
                pass
            finally:
                self.events.put(None)
        threading.Thread(target=read, daemon=True).start()

    def _save_request(self, method, body):
        return self.backend.save_request(self.connection, method, body)

    def _take_answer(self, key):
        return self.backend.take_answer(key, self.connection)

    def _finish_request(self, key, state):
        self.backend.finish_request(key, state)

    def _resolve_requests(self):
        self.backend.resolve_requests(self.connection)

    def _expire_requests(self):
        self.backend.expire_requests(self.connection)

    def _settle_inputs(self, state):
        self.backend.settle_inputs(state)

    def _take_inputs(self):
        return self.backend.take_inputs()

    def send(self, value):
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', **value}, ensure_ascii=False) + '\n')
        self.proc.stdin.flush()

    def check(self):
        if self.backend.is_canceled():
            if self.session:
                self.send({'method': 'session/cancel', 'params': {'sessionId': self.session}})
            raise RuntimeError('Antigravity stopped; inspect the session before resuming')
        if time.monotonic() - self.last_heartbeat > 10:
            if not self.backend.heartbeat():
                raise RuntimeError('Antigravity lease lost')
            self.last_heartbeat = time.monotonic()
        for key, rpc_id in list(self.pending.items()):
            response = self._take_answer(key)
            if response is not None:
                self.send({'id': rpc_id, 'result': response})
                self._finish_request(key, 'sent')
                # A pipe write is not a peer acknowledgement. Resolution is recorded at turn end.
                del self.pending[key]

    def update(self, params):
        update = params.get('update') or {}
        kind = update.get('sessionUpdate')
        if kind == 'available_commands_update':
            if not self.session or params.get('sessionId') == self.session:
                commands = {}
                for item in update.get('availableCommands') or []:
                    if isinstance(item, dict) and isinstance(item.get('name'), str) and item['name'].strip():
                        commands.setdefault(item['name'].strip().lower(), item)
                self.available_commands = commands
            return
        if not self.record or params.get('sessionId') != self.session:
            return
        if kind == 'agent_message_chunk' and update.get('content', {}).get('type') == 'text':
            self.output += update['content'].get('text', '')
            self.backend.runtime(output=self.output)
        elif kind == 'user_message_chunk':
            self._settle_inputs('submitted')
        elif kind in ('tool_call', 'tool_call_update', 'plan', 'usage_update'):
            if kind == 'tool_call':
                self.token_usage['tool_calls'] += 1
            elif kind == 'usage_update':
                # agy acp emits cumulative turnUsage snapshots under _meta.antigravity.turnUsage
                # (keep max per turn so repeated updates do not double-count, then roll into totals at turn end).
                meta_turn = ((update.get('_meta') or {}).get('antigravity') or {}).get('turnUsage')
                usage = meta_turn if isinstance(meta_turn, dict) else (update.get('usage') if isinstance(update.get('usage'), dict) else update)
                def _safe_int(val):
                    try:
                        return max(0, int(val)) if val is not None else 0
                    except (TypeError, ValueError):
                        return 0
                in_t = _safe_int(usage.get('inputTokens') or usage.get('input_tokens'))
                cache_t = _safe_int(
                    usage.get('cachedReadTokens')
                    or usage.get('cachedInputTokens')
                    or usage.get('cacheReadTokens')
                    or usage.get('cache_read_tokens')
                )
                out_t = _safe_int(usage.get('outputTokens') or usage.get('output_tokens'))
                if in_t or cache_t or out_t:
                    self._turn_usage['input_tokens'] = max(self._turn_usage['input_tokens'], in_t)
                    self._turn_usage['cache_read_tokens'] = max(self._turn_usage['cache_read_tokens'], cache_t)
                    self._turn_usage['output_tokens'] = max(self._turn_usage['output_tokens'], out_t)
            self.backend.event('acp_' + kind, json.dumps(update, ensure_ascii=False)[:40000])
        # Raw thought chunks are neither retained nor displayed.

    def _next_event(self, timeout=0.2):
        if self._deferred_events:
            return self._deferred_events.pop(0)
        return self.events.get(timeout=timeout)

    def wait_for_available_commands(self, timeout=2.0):
        if self.available_commands is not None:
            return self.available_commands
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check()
            remaining = max(0.01, min(0.1, deadline - time.monotonic()))
            try:
                message = self.events.get(timeout=remaining)
            except queue.Empty:
                continue
            if message is None:
                raise RuntimeError('Antigravity ACP disconnected; delivery may be uncertain')
            if message.get('method') == 'session/update':
                self.update(message.get('params') or {})
                if self.available_commands is not None:
                    return self.available_commands
            else:
                self._deferred_events.append(message)
        return self.available_commands

    def validate_slash_command(self, text, timeout=2.0):
        parsed = split_leading_slash_command(text)
        if not parsed:
            return None
        cmd_name = parsed[0]
        commands = self.wait_for_available_commands(timeout=timeout)
        if commands is None:
            self.backend.event('acp_slash_command', json.dumps({
                'command': '/' + cmd_name, 'supported': False, 'reason': 'missing_available_commands_update',
            }, ensure_ascii=False))
            raise RuntimeError(f'Antigravity ACP 未回傳 available_commands_update，無法確認斜槓指令 /{cmd_name} 是否受支援')
        if cmd_name not in commands:
            self.backend.event('acp_slash_command', json.dumps({
                'command': '/' + cmd_name, 'supported': False, 'available_count': len(commands),
            }, ensure_ascii=False))
            raise RuntimeError(f'Antigravity ACP 不支援斜槓指令 /{cmd_name}（不在 available_commands_update 清單中，共 {len(commands)} 項可用指令）')
        info = commands[cmd_name]
        self.backend.event('acp_slash_command', json.dumps({
            'command': '/' + cmd_name, 'supported': True, 'available_count': len(commands),
            'description': info.get('description', ''),
        }, ensure_ascii=False))
        return parsed

    def call(self, method, params, timeout=60):
        self.sequence += 1
        request_id = self.sequence
        self.send({'id': request_id, 'method': method, 'params': params})
        deadline = time.monotonic() + timeout if timeout else None
        while not deadline or time.monotonic() < deadline:
            self.check()
            try:
                message = self._next_event(timeout=.2)
            except queue.Empty:
                continue
            if message is None:
                raise RuntimeError('Antigravity ACP disconnected; delivery may be uncertain')
            if 'method' not in message and message.get('id') == request_id:
                if 'error' in message:
                    raise RuntimeError('Antigravity ACP: ' + str(message['error'].get('message', 'RPC failed')))
                return message.get('result') or {}
            if message.get('method') == 'session/update':
                self.update(message.get('params') or {})
            elif 'method' in message and 'id' in message:
                name, body = message['method'], message.get('params') or {}
                supported = name == 'session/request_permission' or name == 'elicitation/create' and body.get('mode') == 'form'
                if supported and body.get('sessionId') == self.session:
                    if name == 'elicitation/create':
                        validate_form(body)
                    key = self._save_request(name, body)
                    self.pending[key] = message['id']
                else:
                    self.send({'id': message['id'], 'error': {'code': -32601, 'message': 'Unsupported client interaction'}})
                    raise RuntimeError('Unsupported Antigravity interaction: ' + name)
        raise TimeoutError('Antigravity ACP setup timed out')

    def close(self):
        self._expire_requests()
        self._settle_inputs('uncertain')
        if self.proc.poll() is None:
            if os.name == 'nt':
                try:
                    self.proc.terminate()
                except OSError:
                    pass
            else:
                from runner import stop_ai
                stop_ai(self.proc.pid)
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                self.proc.kill()
            except OSError:
                pass
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.stdout.close()
        except OSError:
            pass
        try:
            self.backend.runtime(clear_pid=self.proc.pid)
        except Exception:
            pass


def run(task_id, prompt, cwd, thread_id, settings, backend=None):
    from runner import PROGRESS_INSTRUCTION
    raw_add_dirs = settings.get('agy_add_dirs')
    if raw_add_dirs is None and settings.get('agy_add_dirs_json'):
        try:
            raw_add_dirs = json.loads(settings['agy_add_dirs_json'])
        except ValueError:
            raw_add_dirs = []
    add_dirs = [str(d) for d in (raw_add_dirs or []) if d]
    agent = (settings.get('agy_agent') or '').strip() or None
    client = Client(task_id, cwd, bool(settings['plan_only']), backend=backend, add_dirs=add_dirs, agent=agent)
    try:
        capabilities = client.call('initialize', {'protocolVersion': 1,
            'clientCapabilities': {'elicitation': {'form': {}}},
            'clientInfo': {'name': 'ai-manager', 'version': '1'}})
        if capabilities.get('protocolVersion') != 1:
            raise RuntimeError('Unsupported ACP protocol version')
        args = {'cwd': cwd, 'mcpServers': []}
        if thread_id:
            if not capabilities.get('agentCapabilities', {}).get('loadSession'):
                raise RuntimeError('Antigravity cannot load this existing session')
            args['sessionId'] = thread_id
        session = client.call('session/load' if thread_id else 'session/new', args)
        client.session = thread_id or session['sessionId']
        client.backend.runtime(thread_id=client.session)
        options = session.get('configOptions', [])
        requested = {'mode': 'plan' if settings['plan_only'] else 'default'}
        model = settings.get('agy_model')
        if model:
            model_option = next((o for o in options if o['id'] == 'model'), {})
            available = {o.get('value') for o in model_option.get('options', [])}
            base, _, suffix = model.rpartition('-')
            if model in available:
                requested['model'] = model
            elif suffix in {'low', 'medium', 'high', 'xhigh'} and base in available:
                requested['model'] = base
            else:
                requested['model'] = model
            thought_option = next((o for o in options if o['id'] == 'thought_level'), None)
            desired_effort = settings.get('agy_effort') or (suffix if suffix in {'low', 'medium', 'high', 'xhigh'} else None)
            if thought_option and desired_effort:
                allowed_efforts = {v.get('value') for v in thought_option.get('options', [])}
                if desired_effort in allowed_efforts or client.is_workbench:
                    requested['thought_level'] = desired_effort
        for key, value in requested.items():
            option = next((o for o in options if o['id'] == key), None)
            if not option or value not in {v.get('value') for v in option.get('options', [])}:
                raise RuntimeError('Antigravity did not advertise requested setting: ' + key + '=' + value)
            result = client.call('session/set_config_option', {'sessionId': client.session, 'configId': key, 'value': value})
            options = result.get('configOptions', [])
            if not any(o['id'] == key and o.get('currentValue') == value for o in options):
                raise RuntimeError('Antigravity did not confirm setting: ' + key)
        client.backend.event('acp_settings', json.dumps({'session': client.session, 'verified': requested}, ensure_ascii=False))
        parsed_slash = client.validate_slash_command(prompt)
        client.record = True
        if parsed_slash and parsed_slash[0] in CONTROL_ONLY_SLASH_COMMANDS:
            text = prompt.strip()
        else:
            text = prompt + PROGRESS_INSTRUCTION
        while True:
            client._turn_usage = {'input_tokens': 0, 'cache_read_tokens': 0, 'output_tokens': 0}
            result = client.call('session/prompt', {'sessionId': client.session, 'prompt': [{'type': 'text', 'text': text}]}, timeout=None)
            if result.get('stopReason') != 'end_turn':
                raise RuntimeError('Antigravity turn did not complete: ' + str(result.get('stopReason')))
            client.token_usage['planner_turns'] += 1
            for k in ('input_tokens', 'cache_read_tokens', 'output_tokens'):
                client.token_usage[k] += client._turn_usage[k]
            tot = client.token_usage['input_tokens'] + client.token_usage['cache_read_tokens']
            client.token_usage['cache_hit_ratio'] = round(client.token_usage['cache_read_tokens'] / tot, 4) if tot else 0.0
            client._settle_inputs('resolved')
            client._resolve_requests()
            pending = client._take_inputs()
            if not pending:
                client.backend.runtime(output=client.output)
                try:
                    if any(client.token_usage[k] > 0 for k in ('input_tokens', 'cache_read_tokens', 'output_tokens', 'tool_calls')):
                        db.update_plan_step_metrics(task_id, token_usage=client.token_usage)
                except Exception:
                    pass
                return client.output, client.session
            text = '\n\n'.join(row['text'] for row in pending)
            client.validate_slash_command(text)
            client.output += '\n\n'
    finally:
        client.close()
