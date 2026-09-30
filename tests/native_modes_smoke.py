"""Isolated native Codex/systemd/tmux integration. Run with --live.

Uses the existing CLI login; only Goal writes to a temporary workspace.
No backups, scheduler, or production task database.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', required=True, action='store_true')
    parser.add_argument('--evidence', default='/tmp/ai-manager-native-modes.json')
    parser.add_argument('--modes', nargs='+', choices=('direct', 'plan', 'goal'), default=('direct', 'plan', 'goal'))
    parser.add_argument('--goal-continuation', action='store_true')
    args = parser.parse_args()
    evidence = []
    with tempfile.TemporaryDirectory(prefix='aim-native-modes-') as root:
        os.environ['AI_MANAGER_DATA'] = root
        import db
        import conversations as chat
        db.init()
        for mode in args.modes:
            workspace = Path(root) / mode
            workspace.mkdir()
            prompts = {
                'direct': 'Reply DIRECT_NATIVE_OK only. No tools or file changes.',
                'plan': 'Plan adding proof.txt containing PLAN_NATIVE_OK. Do not ask questions. Include PLAN_NATIVE_OK in the plan.',
                'goal': 'Create proof.txt containing GOAL_NATIVE_OK in the current directory. Verify its contents using a shell command. Mark the goal complete after verification.',
            }
            if mode == 'goal' and args.goal_continuation:
                prompts['goal'] = ('Make proof.txt contain exactly two lines, each GOAL_NATIVE_OK. '
                                   'Verify using shell commands. Per turn, append exactly ONE line, then end the turn. '
                                   'Do not append a second line in the same turn. '
                                   'When a later turn observes two lines, verify and mark the goal complete.')
            task = db.create_task('Native ' + mode, prompts[mode], 'vps', 'codex', str(workspace),
                                  backup=False, interactive=True, codex_mode=mode)
            controller = chat.Controller(task['id'])
            calls = []
            try:
                controller.open()
                original_call = controller.rpc.call

                def traced(method, params):
                    calls.append({'method': method, 'params': params})
                    return original_call(method, params)

                controller.rpc.call = traced
                controller.dispatch()
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    controller.rpc.poll()
                    while controller.finished:
                        controller.finalize(controller.finished.pop(0))
                    current = chat.row(task['id'])
                    goal = json.loads(current['goal_json']) if current['goal_json'] else None
                    if current['runtime_state'] == 'idle' and (mode != 'goal' or goal and goal['status'] == 'complete'):
                        break
                else:
                    raise AssertionError('Timeout: ' + str(chat.detail(task['id'])))
                output = db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output']
                starts = [c for c in calls if c['method'] == 'turn/start']
                if mode == 'goal':
                    assert not starts, starts
                    assert workspace.joinpath('proof.txt').read_text().strip() == ('GOAL_NATIVE_OK\nGOAL_NATIVE_OK' if args.goal_continuation else 'GOAL_NATIVE_OK')
                    assert goal['status'] == 'complete', goal
                    if args.goal_continuation:
                        assert db.one("SELECT COUNT(*) AS n FROM events WHERE task_id=? AND kind='result'", (task['id'],))['n'] >= 2
                else:
                    assert starts[0]['params']['collaborationMode']['mode'] == ('plan' if mode == 'plan' else 'default')
                    assert starts[0]['params']['collaborationMode']['settings']['developer_instructions'] is None
                    assert not workspace.joinpath('proof.txt').exists()
                    assert ('PLAN_NATIVE_OK' if mode == 'plan' else 'DIRECT_NATIVE_OK') in output, output
                assert chat.terminal_alive(task['id'])
                record = {'mode': mode, 'task_id': task['id'], 'thread_id': controller.task['thread_codex'],
                          'calls': calls, 'goal': goal, 'output': output,
                          'events': db.many("SELECT kind,message FROM events WHERE task_id=? AND kind IN ('native_settings','native_goal','result')", (task['id'],)),
                          'tmux_alive': True}
                evidence.append(record)
                print('PASS native ' + mode + ': ' + task['id'], flush=True)
                chat.control(task['id'], 'close')
                controller.close()
                assert not chat.terminal_alive(task['id'])
            finally:
                chat.stop_runtime(task['id'])
                if controller.rpc:
                    controller.rpc.ws.close()
        Path(args.evidence).write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
        print('Evidence: ' + args.evidence)


if __name__ == '__main__':
    main()
