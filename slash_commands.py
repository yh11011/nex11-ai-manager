"""Authoritative slash-command registry shared by HTTP, MCP and conversation queues."""
from dataclasses import dataclass, field
import re
from typing import Callable

from fastapi import HTTPException
import db

@dataclass(frozen=True)
class Command:
    name: str
    description: str
    contexts: tuple[str, ...]
    handler: Callable
    arguments: dict = field(default_factory=lambda: {'type': 'string', 'required': False})
    requires_confirmation: bool = False
    availability_check: Callable | None = None

    def unavailable(self, context, task):
        if context not in self.contexts:
            return '此指令只能在任務對話中使用'
        return self.availability_check(context, task) if self.availability_check else None


def _plan_availability(context, task):
    if task.get('provider') != 'codex':
        return '規劃指令目前支援 Codex'
    if task.get('machine', 'vps') != 'vps':
        return '原生模式目前需要 VPS Codex'
    if context == 'conversation' and not task.get('interactive'):
        return '此任務不是持續對話，請建立新的規劃任務'
    if context == 'conversation' and task.get('conversation_state') in {'closing', 'closed'}:
        return '對話已關閉'
    if context == 'conversation' and task.get('conversation_state') == 'open' and task.get('controller_protocol', 0) < 3:
        return '對話控制器尚未更新，暫時無法切換規劃模式'
    return None


def _plan(argument, *, context, task, text, client_id=None, **kwargs):
    if context == 'create':
        if not argument:
            raise HTTPException(400, '請在 /plan 後輸入規劃目標')
        return {'prompt': argument, 'plan_only': True, 'codex_mode': 'plan', 'backup': False, 'review': False}
    import conversations
    if not client_id:
        raise HTTPException(400, 'Command message ID is required')
    try:
        return conversations.enqueue(task['id'], text, client_id, command='plan', plan_only=True)
    except KeyError:
        raise HTTPException(404, 'Conversation not found')
    except ValueError as exc:
        raise HTTPException(409, str(exc))


def _goal(argument, *, context, task, text, client_id=None, **kwargs):
    if context == 'create':
        if not argument or argument.lower() in {'pause', 'resume', 'clear', 'edit'}:
            raise HTTPException(400, '請在 /goal 後輸入目標')
        return {'prompt': argument, 'plan_only': False, 'codex_mode': 'goal'}
    if argument.lower() == 'edit':
        raise HTTPException(400, '請用 /goal 新目標 更新，或從 tmux 開啟原生編輯器')
    import conversations
    return conversations.enqueue(task['id'], text, client_id, command='goal')


def _direct(argument, *, task, text, client_id=None, **kwargs):
    import conversations
    return conversations.enqueue(task['id'], text, client_id, command='default', plan_only=False)


def _help(argument, *, context, task, **kwargs):
    return {'command': 'help', 'message': '\n'.join('/' + item['name'] + ' — ' + item['description']
                                                   for item in catalog(context, task) if item['available'])}


def _status(argument, *, task, **kwargs):
    conversation = db.one('SELECT state,runtime_state,turn_plan_only FROM conversations WHERE task_id=?', (task['id'],))
    return {'command': 'status', 'status': task['status'], 'phase': task['phase'], 'conversation': conversation,
            'message': f"{task['title']} · {task['status']} · {task['phase']}"}


COMMANDS = {
    c.name: c for c in (
        Command('plan', '切換 Codex 原生 Plan 模式；可附規劃目標', ('create', 'conversation'), _plan, availability_check=_plan_availability),
        Command('goal', 'Codex 原生 Goal；目標或 pause／resume／clear，留空查詢', ('create', 'conversation'), _goal, availability_check=_plan_availability),
        Command('default', '切換 Codex 原生 Default（Direct）模式', ('conversation',), _direct, {'type': 'string', 'maxLength': 0}, availability_check=_plan_availability),
        Command('status', '查詢這個任務的真實狀態', ('conversation',), _status, {'type': 'string', 'maxLength': 0}),
        Command('help', '列出可用指令與用途', ('conversation',), _help, {'type': 'string', 'maxLength': 0}),
    )
}


def parse(text):
    """Only a leading /name token is a command; URLs and /path/to/file remain text."""
    match = re.match(r'^/([A-Za-z][A-Za-z0-9_-]*)(?=\s|$)', text)
    if not match:
        if text == '/':
            raise HTTPException(400, '請選擇指令：' + ', '.join('/' + name for name in COMMANDS))
        return None
    name = match[1].lower()
    if name not in COMMANDS:
        raise HTTPException(400, f'未知指令 /{match[1]}；可用指令：' + ', '.join('/' + n for n in COMMANDS))
    return COMMANDS[name], text[match.end():].strip()


def task_context(task_id):
    task = db.one('SELECT * FROM tasks WHERE id=?', (task_id,))
    if not task:
        raise HTTPException(404, 'Task not found')
    conversation = db.one('SELECT state,controller_protocol FROM conversations WHERE task_id=?', (task_id,))
    task.update(interactive=bool(conversation), conversation_state=conversation['state'] if conversation else None,
                controller_protocol=conversation['controller_protocol'] if conversation else 0)
    return task


def catalog(context, task):
    return [{'name': c.name, 'description': c.description, 'arguments': c.arguments,
             'availability': list(c.contexts), 'available': not c.unavailable(context, task),
             'unavailable_reason': c.unavailable(context, task), 'requires_confirmation': c.requires_confirmation}
            for c in COMMANDS.values()]


def dispatch(text, *, context, task, client_id=None, confirmed=False):
    parsed = parse(text)
    if not parsed:
        raise HTTPException(400, '請輸入以 / 開頭的指令')
    command, argument = parsed
    reason = command.unavailable(context, task)
    if reason:
        raise HTTPException(409, reason)
    if command.arguments.get('required') and not argument:
        raise HTTPException(400, '/' + command.name + ' 需要參數')
    if 'maxLength' in command.arguments and len(argument) > command.arguments['maxLength']:
        raise HTTPException(400, '/' + command.name + ' 不接受這些參數')
    if command.requires_confirmation and not confirmed:
        raise HTTPException(409, {'confirmation_required': True, 'command': command.name,
                                 'description': command.description})
    return command.handler(argument, context=context, task=task, text=text, client_id=client_id)


def creation_settings(prompt, provider, plan_only=False):
    parsed = parse(prompt)
    if parsed:
        return dispatch(prompt, context='create', task={'provider': provider})
    if plan_only:
        return {'prompt': prompt, 'plan_only': True, 'backup': False, 'review': False}
    return {'prompt': prompt, 'plan_only': False}
