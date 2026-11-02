"""Opt-in isolated native model switching/skill evidence smoke; no production tasks.

AI_MANAGER_CODEX_BIN=<pinned codex> .venv/bin/python tests/model_switch_runtime_smoke.py --live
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
    with tempfile.TemporaryDirectory(prefix='aim-model-switch-') as root:
        os.environ['AI_MANAGER_DATA'] = root
        import db
        import conversations as chat
        db.init()
        workspace = Path(root) / 'workspace'
        skill = workspace / '.agents/skills/aim-probe/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('---\nname: aim-probe\ndescription: Isolated read-only verification.\n---\nReply SKILL_EVIDENCE_OK. Do not modify files.\n')
        original = skill.read_bytes()
        task = db.create_task('Model switch probe', f'Read {skill} using cat, then follow its instructions. No other tools or file changes.',
                              'vps', 'codex', str(workspace), codex_model='gpt-6-luna', codex_effort='low', backup=False, interactive=True)
        c = chat.Controller(task['id'])
        evidence = {}

        def pump():
            deadline = time.monotonic()+180
            while time.monotonic()<deadline:
                c.rpc.poll()
                while c.finished:
                    c.finalize(c.finished.pop(0))
                c.apply_pending_settings()
                current = chat.row(task['id'])
                if current['settings_status']=='failed':
                    raise AssertionError(current['settings_error'])
                c.dispatch()
                current = chat.row(task['id'])
                queued = db.one("SELECT COUNT(*) AS n FROM conversation_messages WHERE task_id=? AND state IN ('queued','submitting')", (task['id'],))['n']
                if current['runtime_state']=='idle' and not current['pending_settings_json'] and not queued:
                    return
            raise AssertionError('Model switch smoke timed out')

        def actual_last_turn_model():
            thread = c.rpc.call('thread/read', {'threadId': c.task['thread_codex']})['thread']
            rollout = Path(thread['path'])
            rows = [json.loads(line) for line in rollout.read_text().splitlines() if line.strip()]
            assert any(r.get('type')=='session_meta' and r['payload']['id']==thread['id'] for r in rows)
            return [r['payload']['model'] for r in rows if r.get('type')=='turn_context'][-1]

        try:
            c.open();thread_id=c.task['thread_codex'];c.dispatch();pump()
            skills = db.conversation_snapshot(task['id'])['skills']
            assert any(s['path']==str(skill) for s in skills), 'No structured skill read evidence'
            print('PASS: native SKILL.md read produced sidebar evidence', flush=True)
            chat.enqueue(task['id'], 'Reply BEFORE_SWITCH_OK only. No tools.', 'before-next-switch')
            c.dispatch()
            chat.queue_settings(task['id'], {'model':'gpt-6-sol','effort':'low','mode':'direct','apply_when':'next_turn'})
            queued=chat.enqueue(task['id'], 'Reply AFTER_SWITCH_OK only. No tools.', 'after-next-switch')
            c.apply_pending_settings();c.dispatch()
            assert db.one('SELECT state FROM conversation_messages WHERE id=?', (queued['id'],))['state']=='queued'
            pump()
            evidence['next_turn_model']=actual_last_turn_model()
            assert evidence['next_turn_model']=='gpt-6-sol', evidence
            print('PASS: next-turn selection held the message; actual turn_context model is gpt-6-sol', flush=True)
            chat.enqueue(task['id'], 'Reply IMMEDIATE_SWITCH_OK only. No tools.', 'before-immediate')
            c.dispatch()
            chat.queue_settings(task['id'], {'model':'gpt-6-luna','effort':'low','mode':'direct','apply_when':'immediate'})
            c.apply_pending_settings();pump()
            evidence['immediate_model']=actual_last_turn_model()
            assert evidence['immediate_model']=='gpt-6-luna', evidence
            resumes=db.many("SELECT * FROM conversation_messages WHERE task_id=? AND client_id LIKE 'model-switch:%'", (task['id'],))
            assert len(resumes)==1 and resumes[0]['state']=='submitted', resumes
            print('PASS: immediate interrupt continued once; actual turn_context model is gpt-6-luna', flush=True)
            c.rpc.ws.close();c=chat.Controller(task['id']);c.open()
            assert c.task['thread_codex']==thread_id and c.confirmed_settings['model']=='gpt-6-luna'
            assert any(s['path']==str(skill) for s in db.conversation_snapshot(task['id'])['skills'])
            assert skill.read_bytes()==original
            evidence.update(reconnect_model=c.confirmed_settings['model'],skills_retained=True)
            Path('/tmp/ai-manager-model-switch-runtime.json').write_text(json.dumps(evidence,indent=2))
            print('PASS: controller reconnect retained the model and skill evidence', flush=True)
            chat.control(task['id'],'close');c.close()
        finally:
            if c.rpc:c.rpc.ws.close()
            chat.stop_runtime(task['id'])


if __name__=='__main__':
    main()
