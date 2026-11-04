"""Opt-in real Codex coordinator/worker handoff in an isolated, backup-free workspace."""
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
    with tempfile.TemporaryDirectory(prefix='aim-workbench-live-') as root:
        os.environ['AI_MANAGER_DATA'] = root + '/data'
        import db
        import conversations as chat
        import workbench
        import workflows
        db.init()
        workspace = Path(root) / 'workspace'
        workspace.mkdir()
        p = workbench.create('Isolated handoff probe',
            'This is a simple, read-only protocol test. Dispatch exactly one simple Codex execute stage. '
            'The worker must reply with WORKBENCH_NATIVE_OK, without tools or file changes. '
            'Use a verified low-effort model. After the stage completes, verify its output and complete this project. '
            'No research, extra plan, GitHub, backups, external writes, or deployment.',
            'The worker output contains WORKBENCH_NATIVE_OK and no file is modified.', str(workspace))
        controls = []

        def pump(controller):
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                controller.rpc.poll()
                while controller.finished:
                    controller.finalize(controller.finished.pop(0))
                if chat.row(controller.task_id)['runtime_state'] == 'idle':
                    return
            raise AssertionError('Codex turn timed out')

        try:
            coordinator = chat.Controller(p['workbench']['coordinator_task_id'])
            controls.append(coordinator)
            coordinator.open()
            coordinator.dispatch()
            pump(coordinator)
            p = workflows.project(p['id'])
            assert len(p['stages']) == 1, json.dumps({'status': p['status'], 'decisions': p['decisions']})
            worker_id = p['stages'][0]['task_id']
            # Live smoke may never create GitHub snapshots, even if a stage defaults to backup.
            with db.connect() as conn:
                conn.execute('UPDATE tasks SET backup=0 WHERE id=?', (worker_id,))
            worker = chat.Controller(worker_id)
            controls.append(worker)
            worker.open()
            worker.dispatch()
            pump(worker)
            db.collect_coordinated_results()
            workbench.tick()
            assert workflows.project(p['id'])['stages'][0]['state'] == 'completed'
            coordinator.dispatch()
            pump(coordinator)
            p = workflows.project(p['id'])
            assert p['status'] == 'complete', json.dumps({'status': p['status'], 'decisions': p['decisions'],
                'coordinator_output': db.one('SELECT output FROM tasks WHERE id=?', (coordinator.task_id,))['output'],
                'messages': db.many('SELECT client_id,state FROM conversation_messages WHERE task_id=?', (coordinator.task_id,))}, ensure_ascii=False)
            assert not p['human_approved_by']
            assert list(workspace.iterdir()) == []
            print('PASS: real Codex coordinator dispatched a worker, received durable handoff and completed without owner impersonation', flush=True)
        finally:
            for controller in reversed(controls):
                try:
                    chat.control(controller.task_id, 'close')
                    controller.close()
                finally:
                    if controller.rpc:
                        controller.rpc.ws.close()


if __name__ == '__main__':
    main()
