"""Codex workbench orchestration; the selector can be replaced independently of dispatch."""
from __future__ import annotations

import argparse
import json
import secrets
import shlex
import sys
from pathlib import Path

import db
import workflows


def create(title, idea, acceptance, cwd):
    # The coordinator has its own directory and cannot hold the implementation lock.
    root = db.DATA_DIR / 'coordinators' / secrets.token_hex(8)
    root.mkdir(parents=True, mode=0o700)
    command = shlex.join([sys.executable, str(Path(__file__).resolve())])
    prompt = f'''你是 AI Manager 的 Codex 統籌，使用繁體中文。管理目標並依難度選擇 AI、模型與推理強度。
目標：{idea}
驗收標準：{acceptance}
實際工作目錄：{cwd}
此處是獨立統籌目錄；不要自行改動目標專案，將具體工作交給階段執行者。
先從 Task ID 取得自己的任務 ID，執行 `{command} inspect --task TASK_ID` 讀取專案、版本及模型能力。
決策工具：將 JSON 寫入本目錄的 decision.json，再執行
`{command} decide --task TASK_ID --file decision.json`。
JSON 欄位：operation_key（同一操作重試沿用）、expected_version（inspect 回傳專案版本）、
action（dispatch/retry/accept_plan/complete/attention）、note（判斷依據）。
dispatch/retry 還需 stage（research/plan/execute/review/fix）、provider（codex/agy）、model、effort、
difficulty（simple/moderate/complex）、reason（選擇理由）、instruction（具體工作及驗收）。
僅選能力清單提供的模型與強度；使用者指定優先。簡單低風險工作可直接 execute 並由你核對結果後 complete；
中高難度先 plan，檢查後 accept_plan，再 execute、review，必要時 fix，最多兩輪修正。
不固定要求雙 AI；僅在風險或不確定性值得時選另一 AI 審查。網路與額度錯誤不代表模型能力不足。
派出階段後簡短告知使用者並結束目前回合；Manager 會在階段完成後通知你，不要等待輪詢或自行重複派工。
每次收到通知先 inspect。交接說明包含已完成項目、限制、檔案與版本、驗證證據及未解事項。
VPS 優先；執行 AI 可用既有 desktop_dispatch 工具委派必須使用電腦的步驟（例如 ADB），不得因設定錯誤隨意換機器。
只有有驗證證據且無未解問題才能 complete；結果不明時 attention，保留不確定性，不盲目重跑。
使用者可直接對階段 AI 補充要求，inspect 的 decisions 會保留紀錄。遵守使用者停止及範圍限制。
'''
    try:
        project_id = db.create_workbench(title, idea, acceptance, cwd, str(root), prompt)
    except Exception:
        root.rmdir()
        raise
    return workflows.project(project_id)


def inspect(task_id):
    import model_capabilities
    w = db.workbench_for_task(task_id)
    if not w or w['coordinator_task_id'] != task_id:
        raise ValueError('Not the assigned workbench coordinator')
    project = workflows.project(w['project_id'])
    project.pop('jobs', None)  # Stages already contain results; do not repeat every accumulated task prompt.
    return {'project': project, 'capabilities': model_capabilities.catalog('vps')}


def decide(task_id, body):
    from server import CoordinationActionIn
    data = CoordinationActionIn.model_validate(body)
    w = db.workbench_for_task(task_id)
    if not w or w['coordinator_task_id'] != task_id:
        raise ValueError('Not the assigned workbench coordinator')
    if data.action not in ('dispatch', 'retry', 'accept_plan', 'complete', 'attention'):
        raise ValueError('Unsupported coordinator action')
    if data.action in ('dispatch', 'retry') and not all((data.stage, data.provider, data.model, data.effort, data.difficulty, data.reason.strip())):
        raise ValueError('A verified model selection and reason are required')
    if data.action not in ('dispatch', 'retry') and not data.note.strip():
        raise ValueError('A decision reason is required')
    return workflows.coordinate(w['project_id'], data.operation_key, data.expected_version,
                                data.model_dump(exclude={'operation_key', 'expected_version'}), 'codex:' + task_id)


def tick():
    for w in db.many('SELECT project_id FROM workbenches'):
        db.notify_workbench(w['project_id'])


def control(project_id, action):
    w = db.set_workbench_state(project_id, action)
    if action == 'stop':
        ids = [w['coordinator_task_id']] + [s['task_id'] for s in db.many("SELECT task_id FROM project_stages WHERE project_id=? AND state='running'", (project_id,))]
        for task_id in ids:
            db.cancel_desktop_jobs(task_id)
    return workflows.project(project_id)


def terminal(task_id, action):
    import terminals
    if terminals.running(task_id):
        raise ValueError('終端程序仍在執行；請先停止工作，或在 tmux 離開 Antigravity 後交回控制權')
    if action == 'return':
        return workflows.project(db.return_workbench_terminal(task_id))
    if action != 'takeover':
        raise ValueError('Unknown terminal action')
    task = db.reserve_workbench_terminal(task_id)
    try:
        from cli_paths import resolve
        argv = resolve(['agy', '--conversation', task['thread_agy']])
        name, socket = terminals.identity(task_id)
        cwd = task['execution_cwd'] or task['cwd']
        if terminals.pane(task_id):
            terminals.tmux(task_id, 'respawn-pane', '-t', '=' + name + ':0.0', '-c', cwd, shlex.join(argv))
        else:
            import subprocess
            from conversations import location
            path = location(task_id)
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            config = path / 'tmux.conf'
            config.write_text('set -g remain-on-exit on\nset -g history-limit 50000\n')
            subprocess.run(['tmux', '-f', str(config), '-S', socket, 'new-session', '-d', '-s', name,
                            '-c', cwd, shlex.join(argv)], check=True, capture_output=True, timeout=10)
        terminals.record(task_id)
        return {'attach_command': terminals.detail(task)['attach_command']}
    except Exception:
        db.return_workbench_terminal(task_id)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('inspect', 'decide'))
    parser.add_argument('--task', required=True)
    parser.add_argument('--file')
    args = parser.parse_args()
    if args.command == 'inspect':
        result = inspect(args.task)
    else:
        if not args.file:
            parser.error('--file is required')
        with open(args.file, encoding='utf-8') as handle:
            result = decide(args.task, json.load(handle))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
