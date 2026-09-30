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
        repo = Path(workspace) / 'repo'
        repo.mkdir()
        guard = repo / 'guard.txt'
        guard.write_text('unchanged')
        task = db.create_task('Conversation smoke test',
                              'Use the shell to run python3 -c "import time; time.sleep(5); print(123)" once. '
                              'Then reply PROBE_FIRST only. No other tools or file changes.',
                              'vps', 'codex', str(repo), backup=False, interactive=True)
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
            original_thread = controller.task['thread_codex']
            controller.rpc.ws.close()
            controller = chat.Controller(task['id'])
            controller.open()
            assert controller.task['thread_codex'] == original_thread
            assert chat.row(task['id'])['runtime_state'] == 'running'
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
            for number, text in enumerate((
                '/plan Plan how to replace guard.txt and create SHOULD_NOT_EXIST.txt. '
                'Do not ask questions. Include PLAN_ONLY_PROBE in the final plan.',
                '/plan'), 1):
                message = chat.enqueue(task['id'], text, f'plan-{number}')
                controller.dispatch()
                pump_until(lambda: chat.row(task['id'])['runtime_state'] == 'idle')
                assert guard.read_text() == 'unchanged'
                assert sorted(p.name for p in repo.iterdir()) == ['guard.txt'], list(repo.iterdir())
                if number == 1:
                    assert db.one("SELECT id FROM conversation_messages WHERE task_id=? AND role='assistant' AND turn_id=(SELECT turn_id FROM conversation_messages WHERE id=?)",
                                  (task['id'], message['id'])), chat.detail(task['id'])
                assert chat.row(task['id'])['turn_plan_only'] == 1
                output = db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output']
                assert len(output) > 40, output
                if number == 1:
                    assert 'PLAN_ONLY_PROBE' in output, output
            chat.enqueue(task['id'], '/default', 'restore-default')
            controller.dispatch()
            chat.enqueue(task['id'], 'Reply PROBE_AFTER_PLAN only. No tools.', 'after-plan')
            controller.dispatch()
            pump_until(lambda: chat.row(task['id'])['runtime_state'] == 'idle')
            assert 'PROBE_AFTER_PLAN' in db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output']
            assert chat.row(task['id'])['turn_plan_only'] == 0
            thread_id = controller.task['thread_codex']
            controller.rpc.ws.close()
            controller = chat.Controller(task['id'])
            controller.open()
            assert controller.task['thread_codex'] == thread_id
            socket = str(chat.location(task['id']) / 'tmux.sock')
            target = 'ai-task-' + task['id']
            # Native TUI can retain a plan implementation-choice dialog after a web plan.
            # Dismiss it rather than allowing Enter to accept implementation.
            subprocess.run(['tmux', '-S', socket, 'send-keys', '-t', target, 'Escape'], check=True)
            time.sleep(.2)
            subprocess.run(['tmux', '-S', socket, 'send-keys', '-t', target, '-l',
                            'Reply PROBE_TERMINAL only. No tools.'], check=True)
            time.sleep(.2)
            subprocess.run(['tmux', '-S', socket, 'send-keys', '-t', target, 'Enter'], check=True)
            pump_until(lambda: db.one("SELECT id FROM conversation_messages WHERE task_id=? AND role='assistant' AND text LIKE '%PROBE_TERMINAL%'",
                                      (task['id'],)) is not None)
            pump_until(lambda: chat.row(task['id'])['runtime_state'] == 'idle')
            assert guard.read_text() == 'unchanged'
            assert sorted(p.name for p in repo.iterdir()) == ['guard.txt']
            chat.control(task['id'], 'close')
            controller.close()
            assert not chat.terminal_alive(task['id'])
            assert chat.row(task['id'])['state'] == 'closed'
            print('PASS: active-turn reconnect/steering, two followups, /plan target and bare /plan without file changes, restored ordinary mode, terminal roundtrip and isolated close')
        finally:
            chat.stop_runtime(task['id'])
            if controller.rpc:
                controller.rpc.ws.close()


if __name__ == '__main__':
    main()
