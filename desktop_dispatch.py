"""VPS-local tool available to both durable conversations and ordinary AI CLIs."""
from __future__ import annotations

import argparse
import json
import shlex
import sys
import time
from pathlib import Path

import db


def instruction(task):
    command = shlex.join([sys.executable, str(Path(__file__).resolve())])
    return (f'\nCross-machine tools (VPS first): run `{command} tools` to read VPS and desktop TOOLS.md inventories. '
            'Prefer verified VPS tools. Missing login/configuration or a failed command does not establish absence. '
            'If a necessary capability exists only on a desktop, commit and push the required source to GitHub, '
            'then delegate only that step. Never dispatch work in Plan mode. '
            f'Use `{command} dispatch --task {task["id"]} --machine NAME --repository https://github.com/OWNER/REPO '
            '--commit FULL_40_CHAR_SHA --key STABLE_STEP_KEY --reason "why VPS cannot do this step" '
            '--instruction "what to do and verify" --artifact "relative/output/**/*.apk" --wait`. '
            'Use the same key when retrying the same step; do not create a second job after a timeout. '
            f'Inspect `{command} jobs --task {task["id"]}` before dispatching again. '
            'Keep waiting while the computer is offline. A failed desktop step is not a delivered parent task. '
            'Returned artifacts are authenticated download links; inspect them before final delivery. '
            'If files must return, ask the desktop to push a separate branch and report result_commit; inspect and integrate that commit explicitly. '
            'Do not use VPS credentials on the desktop.\n')


def jobs(task_id):
    from desktop_api import detail
    return [detail(j) for j in db.many('SELECT * FROM desktop_jobs WHERE task_id=? ORDER BY created_at,id', (task_id,))]


def wait(job_id):
    from desktop_api import detail
    last = None
    while True:
        row = db.one('SELECT * FROM desktop_jobs WHERE id=?', (job_id,))
        if not row:
            raise ValueError('Work not found')
        parent = db.one('SELECT status FROM tasks WHERE id=?', (row['task_id'],))
        if parent['status'] in ('canceled', 'failed', 'delivered', 'waiting_review'):
            db.cancel_desktop_jobs(row['task_id'])
            raise ValueError('Parent task ended')
        result = detail(row)
        state = (result['status'], result['waiting_reason'])
        if state != last:
            print(json.dumps({'job': job_id, 'status': state[0], 'reason': state[1]}, ensure_ascii=False), flush=True)
            last = state
        if row['status'] in ('completed', 'failed', 'canceled'):
            for artifact in result['artifacts']:
                artifact['download_url'] = '/ai/api/desktop/artifacts/' + artifact['id']
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if row['status'] == 'completed' else 1
        time.sleep(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('tools')
    listing = sub.add_parser('jobs')
    listing.add_argument('--task', required=True)
    waiting = sub.add_parser('wait')
    waiting.add_argument('id')
    send = sub.add_parser('dispatch')
    for field in ('task', 'machine', 'repository', 'commit', 'key', 'reason', 'instruction'):
        send.add_argument('--' + field, required=True)
    send.add_argument('--artifact', action='append', default=[])
    send.add_argument('--wait', action='store_true')
    args = parser.parse_args()
    if args.command == 'tools':
        import tool_inventory
        inventory = db.one('SELECT checked_at FROM tool_inventories WHERE machine=?', ('vps',))
        if not inventory or inventory['checked_at'] < db.now() - 900:
            db.save_tool_inventory('vps', tool_inventory.generate(db.DATA_DIR / 'tools'))
        result = db.many('SELECT i.*,m.disabled,m.last_seen FROM tool_inventories i LEFT JOIN machines m ON m.name=i.machine ORDER BY i.machine')
    elif args.command == 'jobs':
        result = jobs(args.task)
    elif args.command == 'wait':
        return wait(args.id)
    else:
        from desktop_api import DesktopWork
        body = DesktopWork(request_key=args.key, machine=args.machine, repository=args.repository,
                           commit_sha=args.commit, instruction=args.instruction, reason=args.reason, artifacts=args.artifact)
        body.validate_paths()
        result = db.create_desktop_job(args.task, **body.model_dump())
        if args.wait:
            print(json.dumps({'job_id': result['id']}, ensure_ascii=False), flush=True)
            return wait(result['id'])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, KeyboardInterrupt) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
