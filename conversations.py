"""Durable Codex conversations. Web and terminal share one app-server thread."""
from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from pathlib import Path

from websockets.sync.client import unix_connect
import db
import terminals
import workspaces

CODEX_VERSION = "0.159.2"
CONTROLLER_PROTOCOL = 7
SETTINGS_CONFIRM_TIMEOUT = 10
HERE = Path(__file__).resolve().parent


def eligible(machine, provider, discussion, requested=None):
    supported = machine == "vps" and provider == "codex" and not discussion
    if requested and not supported:
        from fastapi import HTTPException
        raise HTTPException(400, "Persistent conversations currently require VPS Codex")
    return supported and requested is not False


def location(task_id):
    if not re.fullmatch(r"[0-9a-f]{16}", task_id):
        raise ValueError("Invalid task ID")
    # Short paths avoid the Unix socket length limit; isolate test data directories.
    import hashlib
    import tempfile
    tag = hashlib.sha256(str(db.DB_PATH.resolve()).encode()).hexdigest()[:10]
    uid = getattr(os, "getuid", None)
    if uid is not None:
        root = Path(f"/run/user/{uid()}/aim-{tag}")
    else:
        root = Path(tempfile.gettempdir()) / f"aim-{tag}"
    return root / task_id


def row(task_id):
    result = db.one("SELECT * FROM conversations WHERE task_id=?", (task_id,))
    if not result:
        raise KeyError(task_id)
    return result


def set_state(task_id, **fields):
    allowed = {"state", "runtime_state", "turn_id", "error", "interrupted", "controller_seen", "controller_protocol", "native_mode", "goal_json", "pending_settings_json", "applied_settings_json"}
    if not fields or not fields.keys() <= allowed:
        raise ValueError("Invalid conversation update")
    with db.connect() as conn:
        conn.execute("UPDATE conversations SET " + ",".join(f"{key}=?" for key in fields) + " WHERE task_id=?",
                     (*fields.values(), task_id))


def task_state(task_id, status, output=None, error=None):
    with db.connect() as conn:
        conn.execute("UPDATE tasks SET status=?,output=COALESCE(?,output),error=?,updated_at=?,version=version+1 WHERE id=?",
                     (status, output, error, db.now(), task_id))


def start_turn(task_id, turn_id):
    if row(task_id)["turn_id"] != turn_id:
        db.event(task_id, "start", "AI 開始回合 " + turn_id)
    set_state(task_id, runtime_state="running", turn_id=turn_id)
    task_state(task_id, "running")


def detail(task_id):
    result = row(task_id)
    path = location(task_id)
    result.update(db.conversation_snapshot(task_id))
    result.update(attach_command=shlex.join(["tmux", "-S", str(path / "tmux.sock"), "attach", "-t", f"ai-task-{task_id}"]),
                  terminal_alive=terminal_alive(task_id), codex_version=CODEX_VERSION)
    result["tmux_session"], result["tmux_socket"] = terminals.identity(task_id)
    result['goal'] = json.loads(result['goal_json']) if result['goal_json'] else None
    result['pending_settings'] = json.loads(result['pending_settings_json']) if result['pending_settings_json'] else None
    result['applied_settings'] = json.loads(result['applied_settings_json']) if result['applied_settings_json'] else None
    return result



SUPPORTED_REQUESTS = {
    'item/tool/requestUserInput', 'item/commandExecution/requestApproval',
    'item/fileChange/requestApproval', 'item/permissions/requestApproval',
    'mcpServer/elicitation/request',
}


# Public conversation operations delegate durable SQL/state transitions to db.
expire_requests = db.expire_conversation_requests
answer_request = db.answer_conversation_request
queue_settings = db.queue_conversation_settings


def terminal_alive(task_id):
    return terminals.running(task_id)


def enqueue(task_id, text, client_id, *, command=None, plan_only=None):
    if command is None:
        import slash_commands
        if slash_commands.parse(text):
            return slash_commands.dispatch(text, context='conversation', task=slash_commands.task_context(task_id), client_id=client_id)
    text = text.strip()
    if not text:
        raise ValueError("Message cannot be empty")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM conversation_messages WHERE task_id=? AND client_id=?", (task_id, client_id)).fetchone()
        if existing:
            if existing["text"] != text or existing['command'] != command or existing['plan_only'] != plan_only:
                raise ValueError("Message ID already used for different text")
            return dict(existing)
        db.assert_workbench_input(conn, task_id)
        conversation = conn.execute("SELECT state FROM conversations WHERE task_id=?", (task_id,)).fetchone()
        if not conversation:
            raise KeyError(task_id)
        if conversation["state"] in {"closing", "closed"}:
            raise ValueError("Conversation is closed")
        cursor = conn.execute("INSERT INTO conversation_messages(task_id,client_id,text,command,plan_only,created_at) VALUES (?,?,?,?,?,?)",
                              (task_id, client_id, text, command, int(plan_only) if plan_only is not None else None, db.now()))
        stage = conn.execute('SELECT project_id FROM project_stages WHERE task_id=?', (task_id,)).fetchone()
        if stage and conn.execute('SELECT 1 FROM workbenches WHERE project_id=?', (stage['project_id'],)).fetchone():
            conn.execute('INSERT INTO project_decisions(project_id,action,actor,note,created_at) VALUES(?,?,?,?,?)',
                         (stage['project_id'], 'user_input', 'user', text, db.now()))
        conn.execute("INSERT INTO events(task_id,kind,message,created_at) VALUES(?,?,?,?)",
                     (task_id, "message_queued", "使用者追加新回合，等待 AI 處理", db.now()))
        return dict(conn.execute("SELECT * FROM conversation_messages WHERE id=?", (cursor.lastrowid,)).fetchone())


def control(task_id, action):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT * FROM conversations WHERE task_id=?", (task_id,)).fetchone()
        if not current:
            raise KeyError(task_id)
        if action == "close":
            if current["state"] != "closed":
                conn.execute("UPDATE conversations SET state='closing',interrupted=CASE WHEN runtime_state IN ('running','finalizing') THEN 1 ELSE interrupted END WHERE task_id=?", (task_id,))
        elif action == "interrupt":
            if current["state"] != "open" or current["runtime_state"] != "running":
                raise ValueError("No active turn")
            conn.execute("UPDATE conversations SET runtime_state='interrupt_requested',settings_resume_turn=NULL WHERE task_id=?", (task_id,))
        elif action == "recover":
            if current["state"] != "interrupted":
                raise ValueError("Conversation does not need recovery")
            conn.execute("UPDATE conversations SET state='opening',runtime_state=CASE WHEN runtime_state='finalize_failed' THEN 'finalizing' ELSE runtime_state END,error=NULL WHERE task_id=?", (task_id,))
        else:
            raise ValueError("Unknown conversation action")
    if action in ('close', 'interrupt'):
        db.cancel_desktop_jobs(task_id)
    return row(task_id)


def command(args, check=True):
    return subprocess.run(args, capture_output=True, text=True, timeout=20, check=check)


def unit(task_id, component):
    location(task_id)  # Validate before constructing unit names.
    return f"ai-chat-{component}-{task_id}"


def active(task_id, component):
    return command(["systemctl", "--user", "is-active", unit(task_id, component)], False).stdout.strip() in {"active", "activating"}


def codex_binary():
    # Keep the conversation protocol independent of global CLI upgrades.
    return os.environ.get('AI_MANAGER_CODEX_BIN') or 'codex'


def launch_unit(task_id, component, argv, restart=False):
    if active(task_id, component):
        return
    command(["systemd-run", "--user", "--collect", "--unit=" + unit(task_id, component),
             "--setenv=AI_MANAGER_DATA=" + str(db.DATA_DIR),
             "--setenv=PATH=" + os.environ.get("PATH", ""),
             "--setenv=AI_MANAGER_CODEX_BIN=" + codex_binary(),
             "--setenv=AI_MANAGER_MAX_CONCURRENCY=" + str(db.max_concurrency()),
             "--property=UMask=0077", "--property=Restart=" + ("on-failure" if restart else "no"),
             "--property=RestartSec=3", *argv])


def launch(task_id):
    launch_unit(task_id, "controller", [sys.executable, str(HERE / "conversations.py"), "controller", task_id], restart=True)


def sweep():
    for current in db.many("SELECT * FROM conversations WHERE state!='closed'"):
        task_id = current["task_id"]
        try:
            if current["state"] in {"opening", "closing"}:
                if current["state"] == "opening" and not active(task_id, "controller"):
                    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
                    if not task["thread_codex"]:
                        maximum = max(1, int(os.environ.get("AI_MANAGER_MAX_CONVERSATIONS", "8")))
                        occupied = db.one("SELECT COUNT(*) AS n FROM conversations c WHERE c.task_id!=? AND c.state!='closed' AND (EXISTS (SELECT 1 FROM tasks t WHERE t.id=c.task_id AND t.thread_codex IS NOT NULL) OR EXISTS (SELECT 1 FROM workspace_locks l WHERE l.task_id=c.task_id))", (task_id,))["n"]
                        if occupied >= maximum:
                            with db.connect() as conn:
                                conn.execute("UPDATE tasks SET queue_reason=? WHERE id=?", (f"對話執行單位上限 {maximum} 已滿；請關閉閒置對話", task_id))
                            continue
                        if db.available_slots():
                            workspaces.prepare(task_id)
                        task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
                        with db.connect() as conn:
                            conn.execute("BEGIN IMMEDIATE")
                            if not db.acquire_workspace(conn, task_id, task["execution_cwd"] or task["cwd"], preserve_queue_reason=True):
                                continue
                launch(task_id)
            elif current["state"] == "open" and not active(task_id, "controller"):
                launch(task_id)  # Reconnect; controller never reruns an accepted turn.
            elif (current['state'] == 'open' and current['runtime_state'] == 'idle'
                  and current['controller_protocol'] < CONTROLLER_PROTOCOL):
                # Upgrade at an idle boundary without touching Codex or tmux.
                command(['systemctl', '--user', 'stop', unit(task_id, 'controller')])
                launch(task_id)
        except Exception as exc:
            set_state(task_id, error=str(exc)[-2000:])


class RpcError(RuntimeError):
    pass


class Rpc:
    def __init__(self, path, notify, request=None):
        self.ws = unix_connect(str(path), open_timeout=5)
        self.serial = 0
        self.notify = notify
        self.request = request
        self.connection_id = secrets.token_hex(16)
        self.call("initialize", {"clientInfo": {"name": "ai_manager", "version": "1"},
                                 "capabilities": {"experimentalApi": True}})
        self.ws.send(json.dumps({"method": "initialized"}))

    def call(self, method, params):
        self.serial += 1
        expected = self.serial
        self.ws.send(json.dumps({"id": expected, "method": method, "params": params}))
        end = time.monotonic() + 30
        while time.monotonic() < end:
            event = json.loads(self.ws.recv(timeout=max(.1, end - time.monotonic())))
            if 'method' not in event and event.get("id") == expected:
                if "error" in event:
                    raise RpcError(json.dumps(event["error"], ensure_ascii=False))
                return event["result"]
            self.handle(event)
        raise TimeoutError(method)

    def handle(self, event):
        if "method" in event and "id" in event:
            if not self.request or not self.request(event, self.connection_id):
                # Unknown requests are never automatically approved.
                self.ws.send(json.dumps({"id": event["id"], "error": {"code": -32601, "message": "Unsupported client request; use the terminal"}}))
        elif "method" in event:
            self.notify(event)

    def poll(self):
        try:
            self.handle(json.loads(self.ws.recv(timeout=.25)))
        except TimeoutError:
            pass


def hook_config():
    command_text = shlex.join([sys.executable, str(HERE / "conversation_hook.py")])
    return '{UserPromptSubmit=[{hooks=[{type="command",command=' + json.dumps(command_text) + ',timeout=600}]}]}'


def trust_config(rpc, cwd):
    hooks = rpc.call("hooks/list", {"cwds": [cwd]})["data"][0]["hooks"]
    expected = shlex.join([sys.executable, str(HERE / "conversation_hook.py")])
    selected = [h for h in hooks if h.get("source") == "sessionFlags" and h.get("command") == expected]
    if len(selected) != 1:
        raise RuntimeError("Required workspace hook was not discovered")
    return {"hooks.state": {h["key"]: {"trusted_hash": h["currentHash"]} for h in selected}}


def release(task_id):
    with db.connect() as conn:
        conn.execute("DELETE FROM workspace_locks WHERE task_id=?", (task_id,))


def start_terminal(task_id, thread_id):
    path = location(task_id)
    if terminal_alive(task_id):
        return
    launch_unit(task_id, "terminal", [sys.executable, str(HERE / "conversations.py"), "terminal", task_id])
    for _ in range(40):
        if terminal_alive(task_id):
            return
        time.sleep(.1)
    raise RuntimeError("tmux terminal failed to start")


def terminal_main(task_id):
    path = location(task_id)
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    config_file = path / "tmux.conf"
    config_file.write_text("set -g remain-on-exit on\nset -g history-limit 10000\n")
    argv = [codex_binary(), "resume", "--remote", "unix://" + str(path / "codex.sock"), task["thread_codex"], "--no-alt-screen"]
    terminals.record(task_id)
    cwd = task["execution_cwd"] or task["cwd"]
    if terminals.pane(task_id):
        terminals.tmux(task_id, "respawn-pane", "-t", "=" + terminals.identity(task_id)[0] + ":0.0", "-c", cwd, shlex.join(argv))
    else:
        command(["tmux", "-f", str(config_file), "-S", str(path / "tmux.sock"), "new-session", "-d",
                 "-s", f"ai-task-{task_id}", "-c", cwd, shlex.join(argv)])
    while terminal_alive(task_id):
        time.sleep(1)


def stop_runtime(task_id):
    for component in ("terminal", "server"):
        command(["systemctl", "--user", "stop", unit(task_id, component)], False)
    terminals.tmux(task_id, "kill-session", "-t", "=" + terminals.identity(task_id)[0], check=False)


class Controller:
    def __init__(self, task_id):
        self.task_id = task_id
        self.task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        self.task["cwd"] = self.task["execution_cwd"] or self.task["cwd"]
        self.rpc = None
        self.execution_model = self.task.get("codex_model")
        self.finished = []
        self.confirmed_settings = None
        from runner import TaskProgress
        self.reporter = TaskProgress(lambda message: db.event(task_id, "progress", message))
        self.reporter.seen.update(db.progress_messages(task_id))

    def request(self, event, connection_id):
        params = event.get('params', {})
        if event['method'] not in SUPPORTED_REQUESTS or params.get('threadId') != self.task.get('thread_codex'):
            return False
        db.register_conversation_request(self.task_id, connection_id, event['id'], event['method'], params)
        return True

    def respond_requests(self):
        for request in db.answered_conversation_requests(self.task_id, self.rpc.connection_id):
            if not db.claim_conversation_answer(request['id']):
                continue
            try:
                self.rpc.ws.send(json.dumps({'id': json.loads(request['rpc_id']), 'result': json.loads(request['response'])}))
            except Exception:
                db.finish_conversation_answer(request['id'], 'uncertain')
                raise
            db.finish_conversation_answer(request['id'], 'sent')

    def observe_settings(self, settings):
        model = settings.get('model')
        if not model:
            return
        collaboration = settings.get('collaborationMode') or {}
        effort = settings.get('effort', settings.get('reasoningEffort', collaboration.get('settings', {}).get('reasoning_effort')))
        mode = 'plan' if collaboration.get('mode') == 'plan' else 'direct'
        self.confirmed_settings = {'model': model, 'effort': effort, 'mode': mode,
                                   'verified_at': db.now(), 'source': 'codex'}
        self.execution_model = model
        self.task['codex_model'], self.task['codex_effort'] = model, effort
        current = row(self.task_id)
        pending = json.loads(current['pending_settings_json'] or 'null')
        logical_mode = 'goal' if mode == 'direct' and current['native_mode'] == 'goal' and current['goal_json'] and (not pending or pending['mode'] == 'goal') else mode
        db.observe_conversation_settings(self.task_id, {**self.confirmed_settings, 'mode': logical_mode})

    def apply_pending_settings(self):
        current = row(self.task_id)
        original = current['pending_settings_json']
        if not original or current['settings_status'] == 'failed':
            return
        settings = json.loads(original)
        goal = json.loads(current['goal_json'] or 'null')
        if current['runtime_state'] == 'running':
            if settings.get('apply_when') == 'immediate' and db.mark_settings_interrupting(self.task_id, original):
                try:
                    if goal and goal.get('status') == 'active':
                        self.rpc.call('thread/goal/set', {'threadId': self.task['thread_codex'], 'status': 'paused'})
                    self.rpc.call('turn/interrupt', {'threadId': self.task['thread_codex'], 'turnId': current['turn_id']})
                except RpcError as exc:
                    db.reject_conversation_settings(self.task_id, original, '無法停止目前回合：' + str(exc))
            return
        if current['runtime_state'] != 'idle' or not db.mark_settings_applying(self.task_id, original):
            return
        model = settings.get('model') or self.execution_model
        mode = settings['mode']
        def confirmed():
            actual = self.confirmed_settings or {}
            return (actual.get('model') == model and actual.get('mode') == ('plan' if mode == 'plan' else 'direct')
                    and (settings.get('effort') is None or actual.get('effort') == settings['effort']))
        try:
            if mode != 'goal' and goal and goal['status'] == 'active':
                self.rpc.call('thread/goal/set', {'threadId': self.task['thread_codex'], 'status': 'paused'})
            self.rpc.call('thread/settings/update', {
                'threadId': self.task['thread_codex'], 'model': model, 'effort': settings.get('effort'),
                'collaborationMode': {'mode': 'plan' if mode == 'plan' else 'default',
                                      'settings': {'model': model, 'reasoning_effort': settings.get('effort'),
                                                   'developer_instructions': None}}})
            # The empty RPC response is only acknowledgement. Wait for actual settings.
            deadline = time.monotonic() + SETTINGS_CONFIRM_TIMEOUT
            while not confirmed() and time.monotonic() < deadline:
                self.rpc.poll()
            if not confirmed():
                raise RpcError('尚未收到 Codex 確認的模型／推理設定；待執行訊息已保留，請重試切換。')
        except (RpcError, TimeoutError, OSError) as exc:
            db.reject_conversation_settings(self.task_id, original, '設定未確認：' + str(exc))
            db.event(self.task_id, 'error', 'Codex 設定未確認：' + str(exc))
            if not isinstance(exc, RpcError):
                raise
            return
        self.task['codex_mode'] = mode
        applied = {**self.confirmed_settings, 'mode': mode}
        db.accept_conversation_settings(self.task_id, original, applied)
        db.record_conversation_mode(self.task_id, mode == 'plan')

    def notify(self, event):
        params = event.get("params", {})
        if params.get("threadId") != self.task.get("thread_codex"):
            return
        name = event["method"]
        task_id = self.task_id
        if name == 'serverRequest/resolved':
            expire_requests(task_id, connection_id=self.rpc.connection_id, rpc_id=params['requestId'], state='resolved')
        elif name in {'item/agentMessage/delta', 'item/plan/delta', 'item/commandExecution/outputDelta'}:
            kind = {'item/agentMessage/delta': 'agentMessage', 'item/plan/delta': 'plan',
                    'item/commandExecution/outputDelta': 'commandExecution'}[name]
            db.conversation_item(task_id, self.task['thread_codex'], params.get('turnId'),
                                 {'id': params['itemId'], 'type': kind, 'status': 'inProgress'},
                                 delta=params['delta'], field='aggregatedOutput' if kind == 'commandExecution' else 'text')
        elif name in {'item/started', 'item/completed'}:
            item = dict(params['item'])
            if item.get('type') != 'reasoning':
                item['_complete'] = name == 'item/completed' and item.get('status') != 'inProgress'
                if item['_complete']:
                    item.setdefault('status', 'completed')
                db.conversation_item(task_id, self.task['thread_codex'], params.get('turnId'), item)
        elif name == 'turn/diff/updated':
            db.conversation_item(task_id, self.task['thread_codex'], params.get('turnId'),
                                 {'id': 'diff:' + params['turnId'], 'type': 'turnDiff', 'diff': params['diff'], '_complete': True})
        elif name == 'turn/plan/updated':
            db.conversation_item(task_id, self.task['thread_codex'], params.get('turnId'),
                                 {'id': 'plan:' + params['turnId'], 'type': 'turnPlan',
                                  'plan': params['plan'], 'status': 'inProgress', '_complete': False})
        elif name == 'item/mcpToolCall/progress':
            db.conversation_item(task_id, self.task['thread_codex'], params.get('turnId'),
                                 {'id': params['itemId'], 'type': 'mcpToolCall', 'status': 'inProgress'},
                                 delta=params.get('message', '') + '\n', field='aggregatedOutput')
        if name == 'thread/goal/updated':
            self.save_goal(params['goal'])
        elif name == 'thread/goal/cleared':
            self.save_goal(None)
        elif name == 'thread/settings/updated':
            settings = params['threadSettings']
            self.observe_settings(settings)
            db.record_conversation_mode(task_id, self.confirmed_settings['mode'] == 'plan')
            db.event(task_id, 'native_settings', json.dumps(settings, ensure_ascii=False))
        elif name == "turn/started":
            turn_id = params["turn"]["id"]
            if row(task_id)["state"] not in {"closing", "closed"}:
                start_turn(task_id, turn_id)
        elif name == "item/completed":
            item = params["item"]
            role = "assistant" if item.get("type") in {"agentMessage", "plan"} else "user" if item.get("type") == "userMessage" else None
            if role:
                text = item.get("text", "") if role == "assistant" else "\n".join(x.get("text", "") for x in item.get("content", []) if x.get("type") == "text")
                with db.connect() as conn:
                    conn.execute("INSERT INTO conversation_messages(task_id,client_id,role,text,state,turn_id,item_id,created_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(task_id,client_id) DO UPDATE SET text=excluded.text,state=excluded.state",
                                 (task_id, "codex:" + item["id"], role, text, "received", params.get("turnId"), item["id"], db.now()))
                if role == "assistant":
                    from runner import clean_output
                    self.reporter.report(text)
                    cleaned = clean_output(text)
                    # Progress-only commentary must not erase the last actual result.
                    db.record_task_output(task_id, cleaned)
        elif name == "turn/completed":
            turn = params["turn"]
            expire_requests(task_id, turn_id=turn['id'])
            db.complete_conversation_items(task_id, turn['id'], turn.get('status'))
            self.finished.append(turn)
            if row(task_id)['turn_id'] in {None, turn['id']}:
                set_state(task_id, runtime_state="finalizing")
            db.event(task_id, "result", json.dumps(turn, ensure_ascii=False)[:40000])

    def save_goal(self, goal):
        serialized = json.dumps(goal, ensure_ascii=False) if goal else None
        current = row(self.task_id)
        if current['goal_json'] != serialized:
            set_state(self.task_id, goal_json=serialized)
            db.event(self.task_id, 'native_goal', json.dumps(goal, ensure_ascii=False))
        if current['state'] == 'open' and current['runtime_state'] == 'idle':
            if goal and goal['status'] == 'active':
                task_state(self.task_id, 'running')
            elif current['goal_json']:
                task_state(self.task_id, 'waiting_input')
                release(self.task_id)

    def mode_settings(self, mode):
        if not self.execution_model:
            raise RuntimeError('Cannot resolve the active Codex model for turn settings')
        return {'mode': 'plan' if mode == 'plan' else 'default',
                'settings': {'model': self.execution_model,
                             'reasoning_effort': self.task.get('codex_effort'),
                             'developer_instructions': None}}

    def apply_mode(self, mode):
        self.rpc.call('thread/settings/update', {'threadId': self.task['thread_codex'],
                                               'collaborationMode': self.mode_settings(mode)})
        set_state(self.task_id, native_mode=mode)
        db.record_conversation_mode(self.task_id, mode == 'plan')

    def reconcile_history(self):
        try:
            thread = self.rpc.call("thread/read", {"threadId": self.task["thread_codex"], "includeTurns": True})["thread"]
        except RpcError:
            thread = self.rpc.call("thread/resume", {"threadId": self.task["thread_codex"], "excludeTurns": False})["thread"]
        # New CLI versions paginate turn history.
        turns = thread.get("turns", [])
        if not turns:
            cursor = None
            while True:
                params = {"threadId": self.task["thread_codex"], "limit": 100, "itemsView": "full", "sortDirection": "asc"}
                if cursor:
                    params["cursor"] = cursor
                try:
                    page = self.rpc.call("thread/turns/list", params)
                except RpcError:
                    if not turns:
                        raise
                    break
                turns += page["data"]
                cursor = page.get("nextCursor")
                if not cursor:
                    break
        for turn in turns:
            turn_items = turn.get('items', [])
            for index, item in enumerate(turn_items):
                streaming = (turn['status'] == 'inProgress' and
                             (item.get('status') == 'inProgress' or
                              index == len(turn_items) - 1 and item.get('type') in {'agentMessage', 'plan'}))
                self.notify({"method": "item/started" if streaming else "item/completed",
                             "params": {"threadId": thread["id"], "turnId": turn["id"], "item": item}})
        # Resolve messages whose transport result was uncertain by exact user text.
        user_items = [(t["id"], i) for t in turns for i in t.get("items", []) if i.get("type") == "userMessage"]
        with db.connect() as conn:
            for msg in conn.execute("SELECT * FROM conversation_messages WHERE task_id=? AND state IN ('submitting','uncertain')", (self.task_id,)).fetchall():
                marker = f"[AI Manager message {msg['client_id']}]"
                matches = [(tid, item) for tid, item in user_items if any(x.get("text", "").startswith(marker + "\n") for x in item.get("content", []))]
                if matches:
                    db.conversation_message_update(conn, msg["id"], "submitted", turn_id=matches[0][0])
                else:
                    conn.execute("UPDATE conversation_messages SET state='uncertain' WHERE id=?", (msg["id"],))
        # Native state commands have no userMessage marker. Compare persisted state,
        # never replay an uncertain goal activation or mode switch.
        import slash_commands
        for msg in db.many("SELECT * FROM conversation_messages WHERE task_id=? AND state='uncertain'", (self.task_id,)):
            if msg['command'] == 'goal' or (msg['client_id'] == 'initial' and self.task['codex_mode'] == 'goal'):
                goal = self.rpc.call('thread/goal/get', {'threadId': self.task['thread_codex']})['goal']
                argument = slash_commands.parse(msg['text'])[1] if msg['command'] else msg['text']
                matched = ((argument.lower() == 'clear' and goal is None) or
                           (goal and ((argument.lower() == 'pause' and goal['status'] == 'paused') or
                                      (argument.lower() == 'resume' and goal['status'] == 'active') or
                                      goal['objective'] == argument)))
                if matched:
                    with db.connect() as conn:
                        db.conversation_message_update(conn, msg["id"], "submitted")
            elif msg['command'] in {'plan', 'default'} and not slash_commands.parse(msg['text'])[1]:
                if row(self.task_id)['native_mode'] == ('plan' if msg['command'] == 'plan' else 'direct'):
                    with db.connect() as conn:
                        db.conversation_message_update(conn, msg["id"], "submitted")
        active_turn = next((t for t in turns if t["status"] == "inProgress"), None)
        if active_turn:
            set_state(self.task_id, runtime_state="running", turn_id=active_turn["id"])
            task_state(self.task_id, "running")
        elif row(self.task_id)["runtime_state"] in {"running", "finalizing", "interrupt_requested", "finalize_failed"}:
            last = turns[-1] if turns else None
            if last:
                self.finished.append(last)
            else:
                set_state(self.task_id, runtime_state="idle", turn_id=None)
                release(self.task_id)
        else:
            set_state(self.task_id, runtime_state="idle", turn_id=None)
            task_state(self.task_id, "waiting_input")
            release(self.task_id)

    def open(self):
        task_id = self.task_id
        expire_requests(task_id)
        path = location(task_id)
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        with db.connect() as conn:
            conn.execute("UPDATE tasks SET worker_pid=? WHERE id=?", (os.getpid(), task_id))
        if row(task_id)["state"] == "opening" and not active(task_id, "server"):
            version = command([codex_binary(), "--version"]).stdout.strip()
            if not version.endswith(CODEX_VERSION):
                raise RuntimeError(f"Codex version mismatch: expected {CODEX_VERSION}, got {version}")
            launch_unit(task_id, "server", [codex_binary(), "app-server", "--listen", "unix://" + str(path / "codex.sock"), "-c", "hooks=" + hook_config()])
        if not active(task_id, "server"):
            raise RuntimeError("Codex server stopped; recover conversation explicitly")
        for _ in range(60):
            try:
                self.rpc = Rpc(path / "codex.sock", self.notify, self.request)
                break
            except (OSError, TimeoutError):
                time.sleep(.25)
        if not self.rpc:
            raise RuntimeError("Codex server connection failed")
        config = trust_config(self.rpc, self.task["cwd"])
        hooks = self.rpc.call("hooks/list", {"cwds": [self.task["cwd"]]})["data"][0]["hooks"]
        if any(h.get("source") == "sessionFlags" and h.get("trustStatus") != "trusted" for h in hooks):
            self.rpc.ws.close()
            command(["systemctl", "--user", "stop", unit(task_id, "server")])
            state = config["hooks.state"]
            state_toml = "{" + ",".join(json.dumps(k) + "={trusted_hash=" + json.dumps(v["trusted_hash"]) + "}" for k, v in state.items()) + "}"
            launch_unit(task_id, "server", [codex_binary(), "app-server", "--listen", "unix://" + str(path / "codex.sock"), "-c", "hooks=" + hook_config(), "-c", "hooks.state=" + state_toml])
            for _ in range(60):
                try:
                    self.rpc = Rpc(path / "codex.sock", self.notify, self.request)
                    break
                except (OSError, TimeoutError):
                    time.sleep(.25)
            verified = self.rpc.call("hooks/list", {"cwds": [self.task["cwd"]]})["data"][0]["hooks"]
            if not any(h.get("source") == "sessionFlags" and h.get("trustStatus") == "trusted" for h in verified):
                raise RuntimeError("Workspace hook could not be trusted")
        if self.task.get("codex_effort"):
            config["model_reasoning_effort"] = self.task["codex_effort"]
        params = {"cwd": self.task["cwd"], "approvalPolicy": "never", "sandbox": "danger-full-access", "config": config}
        if self.task.get("codex_model"):
            params["model"] = self.task["codex_model"]
        was_existing = bool(self.task.get("thread_codex"))
        if was_existing:
            params["threadId"] = self.task["thread_codex"]
            params["excludeTurns"] = True
            response = self.rpc.call("thread/resume", params)
            self.execution_model = response.get("model") or self.execution_model
            if response.get('collaborationMode'):
                mode = response['collaborationMode']['mode']
                set_state(task_id, native_mode='plan' if mode == 'plan' else 'direct')
                db.record_conversation_mode(task_id, mode == 'plan')
        else:
            params["developerInstructions"] = "Use the same conversation for subsequent user updates. Do not repeat completed operations." + workspaces.instruction(self.task)
            response = self.rpc.call("thread/start", params)
            self.execution_model = response.get("model") or self.execution_model
            thread = response["thread"]
            self.task["thread_codex"] = thread["id"]
            with db.connect() as conn:
                conn.execute("UPDATE tasks SET thread_codex=? WHERE id=?", (thread["id"], task_id))
        self.observe_settings(response)
        with db.connect() as conn:
            conn.execute("UPDATE conversations SET state='open',error=NULL WHERE task_id=? AND state!='closing'", (task_id,))
        if row(task_id)["state"] == "closing":
            return
        if was_existing:
            self.reconcile_history()
        else:
            set_state(task_id, runtime_state="idle", turn_id=None)
            self.apply_mode('plan' if self.task['codex_mode'] == 'plan' else 'direct')
        self.save_goal(self.rpc.call('thread/goal/get', {'threadId': self.task['thread_codex']})['goal'])
        set_state(task_id, controller_protocol=CONTROLLER_PROTOCOL)
        # A new thread has no rollout until its initial turn starts.
        if was_existing:
            start_terminal(task_id, self.task["thread_codex"])

    def dispatch(self):
        membership = db.workbench_for_task(self.task_id)
        if membership and (membership['state'] != 'active' or membership['project_status'] == 'complete'):
            current = row(self.task_id)
            goal = json.loads(current['goal_json'] or 'null')
            if goal and goal.get('status') == 'active':
                result = self.rpc.call('thread/goal/set', {'threadId': self.task['thread_codex'], 'status': 'paused'})
                self.save_goal(result.get('goal'))
            if membership['state'] != 'active' and current['runtime_state'] == 'running' and current['turn_id']:
                set_state(self.task_id, runtime_state='interrupt_requested')
            return
        task_id = self.task_id
        current = row(task_id)
        if current["pending_settings_json"] or current["settings_status"] in {"failed", "applying", "interrupting"}:
            return
        if current["state"] != "open" or current["runtime_state"] not in {"idle", "running"}:
            return
        msg = db.one("SELECT * FROM conversation_messages WHERE task_id=? AND state='queued' ORDER BY id LIMIT 1", (task_id,))
        if not msg:
            return
        import slash_commands
        argument = slash_commands.parse(msg['text'])[1] if msg['command'] else msg['text']
        goal_request = (msg['command'] == 'goal' or (msg['client_id'] == 'initial' and self.task['codex_mode'] == 'goal')
                        or (not msg['command'] and current['native_mode'] == 'goal' and current['runtime_state'] == 'idle'))
        goal_control = goal_request and msg['command'] == 'goal' and argument.lower() in {'', 'pause', 'resume', 'clear'}
        mode = 'plan' if msg['command'] == 'plan' else 'direct' if msg['command'] == 'default' else current['native_mode']
        plan_only = mode == 'plan'
        if msg['command'] and current['runtime_state'] == 'running' and not goal_request:
            return  # Mode changes require a new turn; never steer a working turn into plan mode.
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            latest = conn.execute("SELECT state,pending_settings_json FROM conversations WHERE task_id=?", (task_id,)).fetchone()
            if latest["state"] != "open" or latest["pending_settings_json"]:
                return
            if not (goal_control and argument.lower() in {'', 'pause', 'clear'}) and not db.acquire_workspace(conn, task_id, self.task["cwd"]):
                task_state_pending = True
            else:
                task_state_pending = False
                db.conversation_message_update(conn, msg["id"], "submitting",
                                               dispatch_kind="control" if goal_request or msg["command"] and not argument else
                                               "steer" if current["runtime_state"] == "running" else "start")
        if task_state_pending:
            task_state(task_id, "queued")
            return
        # Initial backup is performed under the workspace lock before starting AI.
        if not plan_only and msg["client_id"] == "initial" and self.task["backup"] and not self.task["github_url"]:
            import backup
            try:
                url, skipped, count = backup.snapshot(task_id, self.task["cwd"], "before")
            except Exception:
                # No Codex request has been sent yet; this input can safely remain queued.
                with db.connect() as conn:
                    conn.execute("UPDATE conversation_messages SET state='queued' WHERE id=?", (msg["id"],))
                release(task_id)
                raise
            self.task["github_url"] = url
            with db.connect() as conn:
                conn.execute("UPDATE tasks SET github_url=? WHERE id=?", (url, task_id))
            db.event(task_id, "backup", f"工作前備份：{count} 個檔案")
        # Slash commands are TUI actions. Dispatch their underlying RPCs, never prompt rules.
        if goal_request or (msg['command'] in {'plan', 'default'} and not argument):
            try:
                if goal_request:
                    params = {'threadId': self.task['thread_codex']}
                    action = argument.lower() if goal_control else 'set'
                    if action == '':
                        result = self.rpc.call('thread/goal/get', params)
                    elif action == 'clear':
                        result = self.rpc.call('thread/goal/clear', params)
                    else:
                        if action in {'set', 'resume'} and current['runtime_state'] == 'idle':
                            self.apply_mode('direct')
                        params['status'] = 'paused' if action == 'pause' else 'active'
                        if action == 'set':
                            params['objective'] = argument
                        result = self.rpc.call('thread/goal/set', params)
                    self.save_goal(result.get('goal'))
                    db.event(task_id, 'command', json.dumps(result, ensure_ascii=False))
                    if action in {'set', 'resume'}:
                        # Codex starts the goal turn itself; do not also send turn/start.
                        task_state(task_id, 'running')
                        if row(task_id)['runtime_state'] == 'idle':
                            set_state(task_id, runtime_state='running')
                    elif action in {'pause', 'clear'} and not row(task_id)['turn_id']:
                        set_state(task_id, runtime_state='idle')
                        task_state(task_id, 'waiting_input')
                else:
                    self.apply_mode(mode)
                with db.connect() as conn:
                    db.conversation_message_update(conn, msg["id"], "submitted", turn_id=row(task_id)["turn_id"])
                if row(task_id)['runtime_state'] == 'idle':
                    release(task_id)
                if goal_request and action in {'set', 'resume'}:
                    start_terminal(task_id, self.task['thread_codex'])
            except RpcError as exc:
                with db.connect() as conn:
                    conn.execute("UPDATE conversation_messages SET state='failed' WHERE id=?", (msg['id'],))
                db.event(task_id, 'error', str(exc))
                if current['runtime_state'] == 'idle':
                    release(task_id)
                    task_state(task_id, 'waiting_input', error=str(exc))
            return
        text = f"[AI Manager message {msg['client_id']}]\n{argument}"
        if msg["client_id"] == "initial":
            from runner import task_prompt, PROGRESS_INSTRUCTION
            text = f"[AI Manager message initial]\n" + task_prompt(task_id, msg["text"]) + PROGRESS_INSTRUCTION
        if msg["client_id"] != "initial" and current["runtime_state"] == "idle":
            from desktop_dispatch import instruction as desktop_instruction
            text += desktop_instruction(self.task)
        params = {"threadId": self.task["thread_codex"], "input": [{"type": "text", "text": text}]}
        if current['runtime_state'] == 'idle':
            params.update(approvalPolicy='never', model=self.execution_model, effort=self.task.get('codex_effort'), collaborationMode=self.mode_settings(mode))
        try:
            if current["runtime_state"] == "running":
                params["expectedTurnId"] = current["turn_id"]
                try:
                    result = self.rpc.call("turn/steer", params)
                    turn_id = result["turnId"]
                except RpcError:
                    # Only a confirmed end-of-turn allows fallback; don't hide other failures.
                    state = self.rpc.call("thread/read", {"threadId": self.task["thread_codex"]})["thread"]["status"]["type"]
                    if state != "idle":
                        raise
                    with db.connect() as conn:
                        conn.execute("UPDATE conversation_messages SET state='queued' WHERE id=?", (msg["id"],))
                    return
            else:
                result = self.rpc.call("turn/start", params)
                turn_id = result["turn"]["id"]
            with db.connect() as conn:
                db.conversation_message_update(conn, msg["id"], "submitted", turn_id=turn_id)
            if current["runtime_state"] == "idle":
                set_state(task_id, native_mode=mode)
                db.record_conversation_mode(task_id, plan_only)
                db.event(task_id, "command", "Codex 原生 Plan" if plan_only else "Codex 原生 Default")
            start_turn(task_id, turn_id)
            if row(task_id)["state"] == "open":
                start_terminal(task_id, self.task["thread_codex"])
        except RpcError as exc:
            with db.connect() as conn:
                conn.execute("UPDATE conversation_messages SET state='failed' WHERE id=?", (msg["id"],))
            db.event(task_id, "error", str(exc))
            if current["runtime_state"] == "idle":
                release(task_id)
                task_state(task_id, 'waiting_input', error=str(exc))
        # Transport exceptions leave 'submitting'; reconnect resolves against history.

    def finalize(self, turn):
        task_id = self.task_id
        if row(task_id)["state"] == "closing":
            return
        if row(task_id)['turn_id'] in {None, turn['id']}:
            set_state(task_id, runtime_state="finalizing")
        # Completion may carry items even if their individual notifications were missed.
        for item in turn.get("items", []):
            self.notify({"method": "item/completed", "params": {
                "threadId": self.task["thread_codex"], "turnId": turn["id"], "item": item}})
        db.complete_conversation_items(task_id, turn['id'], turn['status'])
        task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        plan_only = bool(db.one(
            'SELECT id FROM conversation_messages WHERE task_id=? AND turn_id=? AND plan_only=1', (task_id, turn['id'])))
        plan_only = plan_only or bool(row(task_id)['turn_plan_only'])
        try:
            goal = None
            if task['codex_mode'] == 'goal' or row(task_id)['goal_json']:
                goal = self.rpc.call('thread/goal/get', {'threadId': self.task['thread_codex']})['goal']
                self.save_goal(goal)
                # Drain already-started native continuation notifications before
                # running review/backup or releasing the workspace reservation.
                self.rpc.call('thread/read', {'threadId': self.task['thread_codex']})
            current = row(task_id)
            if current['turn_id'] and current['turn_id'] != turn['id']:
                return
            if goal and goal['status'] == 'active' and turn['status'] == 'completed':
                set_state(task_id, runtime_state='idle', turn_id=None)
                task_state(task_id, 'running')
                return  # Continuation and stopping rules belong entirely to Codex.
            if not plan_only and turn["status"] == "completed" and task["review"]:
                from runner import run_ai, task_prompt
                review, _ = run_ai(task_id, "codex", task_prompt(task_id, task["prompt"], "Review actual files. Do not edit.\n" + task["output"]), task["cwd"], conversation_review=True)
                with db.connect() as conn:
                    conn.execute("INSERT OR IGNORE INTO conversation_messages(task_id,client_id,role,text,state,turn_id,created_at) VALUES (?,?,?,?,?,?,?)",
                                 (task_id, "review:" + turn["id"], "assistant", "Codex 審查：\n" + review, "received", turn["id"], db.now()))
            if task["backup"] and not plan_only:
                import backup
                url, skipped, count = backup.snapshot(task_id, task["cwd"], "after")
                db.record_task_backup(task_id, url)
                db.event(task_id, "backup", f"回合完成後備份：{count} 個檔案")
            error = json.dumps(turn.get("error"), ensure_ascii=False) if turn.get("error") else None
            if db.pending_desktop_jobs(task_id):
                raise ValueError("本機步驟尚未完成；請等待結果後恢復回合整理")
            task_state(task_id, "waiting_input", error=error)
            set_state(task_id, runtime_state="idle", turn_id=None, error=error)
            db.event(task_id, "finished", "本回合完成，等待下一則訊息" if turn["status"] == "completed" else "本回合已中止或失敗，對話仍保留")
            release(task_id)
            # A workbench stage completes after its interactive turn, not after
            # the owner manually closes the conversation. Preserve its transcript.
            membership = db.workbench_for_task(task_id)
            if membership and membership['coordinator_task_id'] != task_id:
                db.finish_workbench_turn(task_id, turn['status'] == 'completed', error)
        except Exception as exc:
            set_state(task_id, runtime_state="finalize_failed", error=str(exc))
            task_state(task_id, "paused", error=str(exc))
            # Hold the lock until recovery or close; don't mark this round complete.
            raise

    def close(self):
        task_id = self.task_id
        expire_requests(task_id)
        current = row(task_id)
        if self.rpc and current["turn_id"]:
            try:
                self.rpc.call("turn/interrupt", {"threadId": self.task["thread_codex"], "turnId": current["turn_id"]})
            except Exception:
                pass
        stop_runtime(task_id)
        if active(task_id, "terminal") or active(task_id, "server"):
            raise RuntimeError("Runtime has not stopped; close remains pending")
        release(task_id)
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='canceled' WHERE task_id=? AND state IN ('queued','submitting')", (task_id,))
        set_state(task_id, state="closed", runtime_state="stopped", turn_id=None)
        task_state(task_id, "canceled" if current["interrupted"] else "delivered")
        db.event(task_id, "closed", "使用者關閉 tmux／結束對話")

    def run(self):
        task_id = self.task_id
        try:
            if row(task_id)["state"] == "closing":
                self.close()
                return
            self.open()
            while True:
                current = row(task_id)
                if current["state"] == "closing":
                    self.close()
                    return
                set_state(task_id, controller_seen=db.now())
                if current["runtime_state"] == "interrupt_requested":
                    try:
                        self.rpc.call("turn/interrupt", {"threadId": self.task["thread_codex"], "turnId": current["turn_id"]})
                    except RpcError:
                        self.reconcile_history()
                while self.finished:
                    self.finalize(self.finished.pop(0))
                self.respond_requests()
                self.apply_pending_settings()
                self.dispatch()
                self.rpc.poll()
        except Exception as exc:
            if row(task_id)["state"] == "closing":
                self.close()
                return
            set_state(task_id, state="interrupted", error=str(exc)[-3000:])
            task_state(task_id, "paused", error=str(exc)[-3000:])
            db.event(task_id, "error", "對話控制中斷：" + str(exc))
            # Keep terminal and server alive for manual intervention. No automatic replay.
        finally:
            with db.connect() as conn:
                conn.execute("UPDATE tasks SET worker_pid=NULL WHERE id=? AND worker_pid=?", (task_id, os.getpid()))
            if self.rpc:
                expire_requests(task_id, connection_id=self.rpc.connection_id)
                self.rpc.ws.close()


if __name__ == "__main__":
    db.init()
    if sys.argv[1] == "terminal":
        terminal_main(sys.argv[2])
    elif sys.argv[1] == "controller":
        Controller(sys.argv[2]).run()
