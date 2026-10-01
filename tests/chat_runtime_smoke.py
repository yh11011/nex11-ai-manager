"""Opt-in real Codex streaming + web-question smoke test in an isolated workspace.

Run: .venv/bin/python tests/chat_runtime_smoke.py --live
Uses existing CLI login; no backups or production task writes. No file modifications.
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
    parser.add_argument('--live', action='store_true', required=True)
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='aim-chat-runtime-') as root:
        os.environ['AI_MANAGER_DATA'] = root
        import db
        import conversations as chat
        db.init()
        workspace = Path(root) / 'workspace'
        workspace.mkdir()
        task = db.create_task('Streaming probe',
            'Reply with STREAM_NATIVE_OK followed by three short sentences about unit testing. '
            'No tools or file changes.', 'vps', 'codex', str(workspace), backup=False, interactive=True)
        controller = chat.Controller(task['id'])
        evidence = {'deltas_before_completion': 0, 'requests_answered': 0}

        def pump(expect_question=False):
            deadline = time.monotonic() + 150
            while time.monotonic() < deadline:
                controller.rpc.poll()
                for request in db.many("SELECT * FROM conversation_requests WHERE task_id=? AND state='pending'", (task['id'],)):
                    if request['method'] != 'item/tool/requestUserInput':
                        raise AssertionError('Unexpected request: ' + request['method'])
                    params = json.loads(request['params'])
                    answers = {question['id']: {'answers': [(question.get('options') or [{'label': 'Option A'}])[0]['label']]}
                               for question in params['questions']}
                    chat.answer_request(task['id'], request['id'], {'answers': answers})
                    controller.respond_requests()
                    evidence['requests_answered'] += 1
                while controller.finished:
                    controller.finalize(controller.finished.pop(0))
                if chat.row(task['id'])['runtime_state'] == 'running':
                    evidence['deltas_before_completion'] = max(evidence['deltas_before_completion'],
                        sum(event['payload']['type'] == 'delta' for event in db.conversation_replay(task['id'], 0, limit=10000)))
                if chat.row(task['id'])['runtime_state'] == 'idle':
                    if expect_question:
                        assert evidence['requests_answered'] > 0, 'Codex did not ask the requested question'
                    return
            raise AssertionError('Timeout waiting for native Codex turn')

        try:
            controller.open()
            thread = controller.task['thread_codex']
            controller.dispatch()
            pump()
            assert evidence['deltas_before_completion'] > 0, evidence
            assert 'STREAM_NATIVE_OK' in db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output']
            print('PASS: native text deltas arrived before turn completion', flush=True)
            settings = {'model': controller.execution_model, 'effort': 'low', 'mode': 'plan'}
            chat.queue_settings(task['id'], settings)
            controller.apply_pending_settings()
            chat.enqueue(task['id'],
                'Use the request_user_input tool now to ask me to choose between Option A and Option B. '
                'Do not choose for me. After I answer, reply QUESTION_NATIVE_OK and the chosen option. '
                'No file changes or other tools.', 'question-probe')
            controller.dispatch()
            pump(expect_question=True)
            assert controller.task['thread_codex'] == thread
            snapshot = db.conversation_snapshot(task['id'])
            assert 'QUESTION_NATIVE_OK' in db.one('SELECT output FROM tasks WHERE id=?', (task['id'],))['output']
            assert all(request['state'] in {'resolved', 'expired'} for request in snapshot['requests'])
            assert list(workspace.iterdir()) == []
            evidence.update(thread_preserved=True, item_count=len(snapshot['items']), cursor=snapshot['cursor'])
            Path('/tmp/ai-manager-chat-runtime.json').write_text(json.dumps(evidence, indent=2))
            print('PASS: native Plan question answered through controller, same thread, no file changes', flush=True)
            chat.control(task['id'], 'close')
            controller.close()
        finally:
            chat.stop_runtime(task['id'])
            if controller.rpc:
                controller.rpc.ws.close()


if __name__ == '__main__':
    main()
