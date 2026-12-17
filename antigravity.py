"""Antigravity ACP adapter. One process owns one stage/session; no silent transport fallback."""
from __future__ import annotations

import json
import queue
import secrets
import subprocess
import threading
import time

import db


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
    def __init__(self, task_id, cwd, plan_only=False):
        self.task_id = task_id
        self.is_workbench = bool(db.workbench_for_task(task_id))
        self.connection = secrets.token_hex(16)
        self.session = None
        self.sequence = 0
        self.output = ''
        self.record = False
        self.last_heartbeat = 0
        self.pending = {}
        self.events = queue.Queue()
        from cli_paths import resolve
        argv = resolve(['agy', 'acp'] + (['--sandbox'] if plan_only else ['--dangerously-skip-permissions']))
        self.proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1, start_new_session=True)
        db.acp_runtime(task_id, pid=self.proc.pid)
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
        if self.is_workbench:
            return db.save_workbench_request(self.task_id, self.connection, method, body)
        key = db.save_acp_request(self.task_id, self.connection, method, body)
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

    def _take_answer(self, key):
        return db.take_workbench_answer(key, self.connection) if self.is_workbench else db.take_acp_answer(key, self.connection)

    def _finish_request(self, key, state):
        if self.is_workbench:
            db.finish_workbench_request(key, state)
        else:
            db.finish_acp_request(key, state)

    def _resolve_requests(self):
        if self.is_workbench:
            db.resolve_workbench_requests(self.task_id, self.connection)
        else:
            db.resolve_acp_requests(self.task_id, self.connection)

    def _expire_requests(self):
        if self.is_workbench:
            db.expire_workbench_requests(self.task_id, self.connection)
        else:
            db.expire_acp_requests(self.task_id, self.connection)

    def _settle_inputs(self, state):
        if self.is_workbench:
            db.settle_workbench_inputs(self.task_id, state)
        else:
            db.settle_acp_inputs(self.task_id, state)

    def _take_inputs(self):
        return db.take_workbench_inputs(self.task_id) if self.is_workbench else db.take_acp_inputs(self.task_id)

    def send(self, value):
        self.proc.stdin.write(json.dumps({'jsonrpc': '2.0', **value}, ensure_ascii=False) + '\n')
        self.proc.stdin.flush()

    def check(self):
        membership = db.workbench_for_task(self.task_id)
        task = db.one('SELECT status FROM tasks WHERE id=?', (self.task_id,))
        if not task or task['status'] == 'canceled' or membership and membership['state'] != 'active':
            if self.session:
                self.send({'method': 'session/cancel', 'params': {'sessionId': self.session}})
            raise RuntimeError('Antigravity stopped; inspect the session before resuming')
        if time.monotonic() - self.last_heartbeat > 10:
            if not db.heartbeat(self.task_id, 'runner:' + self.task_id):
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
        if not self.record or params.get('sessionId') != self.session:
            return
        update = params.get('update') or {}
        kind = update.get('sessionUpdate')
        if kind == 'agent_message_chunk' and update.get('content', {}).get('type') == 'text':
            self.output += update['content'].get('text', '')
            db.acp_runtime(self.task_id, output=self.output)
        elif kind == 'user_message_chunk':
            self._settle_inputs('submitted')
        elif kind in ('tool_call', 'tool_call_update', 'plan', 'usage_update'):
            db.event(self.task_id, 'acp_' + kind, json.dumps(update, ensure_ascii=False)[:40000])
        # Raw thought chunks are neither retained nor displayed.

    def call(self, method, params, timeout=60):
        self.sequence += 1
        request_id = self.sequence
        self.send({'id': request_id, 'method': method, 'params': params})
        deadline = time.monotonic() + timeout if timeout else None
        while not deadline or time.monotonic() < deadline:
            self.check()
            try:
                message = self.events.get(timeout=.2)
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
        from runner import stop_ai
        self._expire_requests()
        self._settle_inputs('uncertain')
        if self.proc.poll() is None:
            stop_ai(self.proc.pid)
        self.proc.wait(timeout=5)
        self.proc.stdin.close()
        self.proc.stdout.close()
        db.acp_runtime(self.task_id, clear_pid=self.proc.pid)


def run(task_id, prompt, cwd, thread_id, settings):
    from runner import PROGRESS_INSTRUCTION
    client = Client(task_id, cwd, bool(settings['plan_only']))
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
        db.acp_runtime(task_id, thread_id=client.session)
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
        db.event(task_id, 'acp_settings', json.dumps({'session': client.session, 'verified': requested}, ensure_ascii=False))
        client.record = True
        text = prompt + PROGRESS_INSTRUCTION
        while True:
            result = client.call('session/prompt', {'sessionId': client.session, 'prompt': [{'type': 'text', 'text': text}]}, timeout=None)
            if result.get('stopReason') != 'end_turn':
                raise RuntimeError('Antigravity turn did not complete: ' + str(result.get('stopReason')))
            client._settle_inputs('resolved')
            client._resolve_requests()
            pending = client._take_inputs()
            if not pending:
                return client.output, client.session
            text = '\n\n'.join(row['text'] for row in pending)
            client.output += '\n\n'
    finally:
        client.close()
