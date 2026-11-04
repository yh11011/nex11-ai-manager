"""Opt-in ACP streaming, same-session resume and native question test; no project writes."""
import argparse
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', required=True, action='store_true')
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='aim-acp-live-') as root:
        os.environ['AI_MANAGER_DATA'] = root + '/data'
        import db
        import workbench
        import antigravity
        import model_capabilities
        db.init()
        models = model_capabilities.probe_models('agy')
        model = next((m for m in models if 'flash' in m['id'] and m['default_effort'] == 'low'), models[0])
        project = workbench.create('ACP probe', 'Read-only protocol test', 'Native markers and answer returned', root)
        with db.connect() as conn:
            task = db.create_task('ACP probe', 'Reply only ACP_ONE. No tools or file changes.', 'vps', 'agy', root,
                                 backup=False, agy_model=model['id'], agy_effort=model['default_effort'], connection=conn)
            conn.execute("""INSERT INTO project_stages(id,project_id,task_id,stage,provider,model,effort,difficulty,
                selection_reason,instruction,created_at) VALUES('probe',?,?,'execute','agy',?,?,'simple','probe','probe',?)""",
                         (project['id'], task['id'], model['id'], model['default_effort'], db.now()))
            conn.execute("UPDATE tasks SET status='running',lease_owner=?,lease_until=? WHERE id=?", ('runner:' + task['id'], db.now()+60, task['id']))
        def timed_out(*_):
            raise TimeoutError('ACP smoke timed out')
        signal.signal(signal.SIGALRM, timed_out)
        signal.alarm(180)
        stopped = threading.Event()
        answered, failures = [], []
        def answer_questions():
            while not stopped.wait(.2):
                try:
                    for request in db.workbench_requests(task['id']):
                        if request['state'] != 'pending':
                            continue
                        if request['method'] != 'elicitation/create':
                            raise AssertionError('Unexpected permission request in read-only smoke')
                        schema = request['params']['requestedSchema']
                        content = {}
                        for key, field in schema.get('properties', {}).items():
                            choices = field.get('enum') or [o['const'] for o in field.get('oneOf', []) if 'const' in o]
                            if choices:
                                content[key] = choices[0]
                        db.answer_workbench_request(task['id'], request['id'], {'action': 'accept', 'content': content})
                        answered.append(request['id'])
                except Exception as exc:
                    failures.append(str(exc))
                    return
        watcher = threading.Thread(target=answer_questions, daemon=True)
        watcher.start()
        try:
            db.workbench_input(task['id'], 'Reply only ACP_TWO. No tools or file changes.', 'followup')
            output, thread = antigravity.run(task['id'], task['prompt'], root, None, task)
            assert 'ACP_ONE' in output and 'ACP_TWO' in output, output
            assert db.one('SELECT state FROM workbench_inputs')['state'] == 'resolved'
            output, resumed = antigravity.run(task['id'], 'Name the two previous marker words only. No tools.', root, thread, task)
            assert resumed == thread and 'ACP_ONE' in output and 'ACP_TWO' in output, output
            output, resumed = antigravity.run(task['id'],
                'Use ask_question to ask the user to choose ALPHA or BETA. Do not choose yourself. '
                'After the answer, reply with the chosen word only. No other tools or file changes.', root, thread, task)
            assert answered and not failures, failures
            assert 'ALPHA' in output or 'BETA' in output, output
            assert all(r['state'] == 'resolved' for r in db.workbench_requests(task['id']))
            print(json.dumps({'stream_and_followup': True, 'session_resume': True, 'native_question_answered': True,
                              'settings_verified': bool(db.one("SELECT id FROM events WHERE kind='acp_settings'"))}))
        finally:
            signal.alarm(0)
            stopped.set()
            watcher.join(timeout=3)


if __name__ == '__main__':
    main()
