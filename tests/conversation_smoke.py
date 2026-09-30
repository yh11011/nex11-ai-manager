"""Opt-in, isolated smoke test against installed Codex, systemd and tmux.

Run: .venv/bin/python tests/conversation_smoke.py --live
Uses existing CLI login and quota. No GitHub backup; workspace is temporary/read-only.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', required=True)
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='aim-conversation-smoke-') as workspace:
        os.environ['AI_MANAGER_DATA'] = workspace
        import db
        import conversations as chat
        db.init()
        task = db.create_task('Conversation smoke test',
                              'Use the shell to run python3 -c "import time; time.sleep(3); print(123)" once. '
                              'Then reply PROBE_FIRST only. No other tools or file changes.',
                              'vps', 'codex', workspace, backup=False, plan_only=True, interactive=True)
        controller = chat.Controller(task['id'])

        def pump_until(predicate, seconds=90):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                controller.rpc.poll()
                while controller.finished:
                    controller.finalize(controller.finished.pop(0))
                if predicate():
                    return
            raise AssertionError('Timed out: ' + str(chat.row(task['id'])))

        try:
            controller.open()
            controller.dispatch()
            chat.enqueue(task['id'], 'Additional direction: reply PROBE_STEER instead of PROBE_FIRST.', 'steer-probe')
            controller.dispatch()
            pump_until(lambda: chat.row(task['id'])['runtime_state'] == 'idle')
            assert db.one("SELECT id FROM conversation_messages WHERE task_id=? AND role='assistant' AND text LIKE '%PROBE_STEER%'",
                          (task['id'],)), chat.row(task['id'])
            for number in (2, 3):
                marker = f'PROBE_FOLLOWUP_{number}'
                chat.enqueue(task['id'], f'Reply {marker} only. No tools.', f'followup-{number}')
                controller.dispatch()
                assert chat.row(task['id'])['runtime_state'] == 'running'
                pump_until(lambda: chat.row(task['id'])['runtime_state'] == 'idle')
                assert db.one("SELECT id FROM conversation_messages WHERE task_id=? AND role='assistant' AND text LIKE ?",
                              (task['id'], '%' + marker + '%')), chat.detail(task['id'])
                assert marker in db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output']
            thread_id = controller.task['thread_codex']
            controller.rpc.ws.close()
            controller = chat.Controller(task['id'])
            controller.open()
            assert controller.task['thread_codex'] == thread_id
            socket = str(chat.location(task['id']) / 'tmux.sock')
            target = 'ai-task-' + task['id']
            subprocess.run(['tmux', '-S', socket, 'send-keys', '-t', target, '-l',
                            'Reply PROBE_TERMINAL only. No tools.'], check=True)
            time.sleep(.2)
            subprocess.run(['tmux', '-S', socket, 'send-keys', '-t', target, 'Enter'], check=True)
            pump_until(lambda: db.one("SELECT id FROM conversation_messages WHERE task_id=? AND role='assistant' AND text LIKE '%PROBE_TERMINAL%'",
                                      (task['id'],)) is not None)
            pump_until(lambda: chat.row(task['id'])['runtime_state'] == 'idle')
            chat.control(task['id'], 'close')
            controller.close()
            assert not chat.terminal_alive(task['id'])
            assert chat.row(task['id'])['state'] == 'closed'
            print('PASS: active-turn steering, reconnect, native terminal roundtrip and isolated close')
        finally:
            chat.stop_runtime(task['id'])
            if controller.rpc:
                controller.rpc.ws.close()


if __name__ == '__main__':
    main()
