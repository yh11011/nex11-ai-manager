"""Isolated stage routing, model validation and atomic coordinator regressions."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["AI_MANAGER_DATA"] = tempfile.mkdtemp(prefix="ai-manager-coordination-test-")
os.environ["JWT_SECRET_KEY"] = "test-only-secret"

import db
import model_capabilities
import runner
import server
import workflows


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_data, self.old_path = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.temp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.actor = 'chatgpt:test:owner'
        self.policy = {name: {'providers': ['agy' if name == 'research' else 'codex']}
                       for name in ('research', 'plan', 'execute', 'review')}
        self.p = workflows.create_coordinated('測試分工', 'Build a demo', 'Tests pass and scope stays small', self.policy, False, self.actor)
        with db.connect() as conn:
            conn.execute('INSERT INTO oauth_event_grants VALUES(?,?,?,?,0)', ('test', 'owner', 'ai.read ai.write', db.now() + 86400))
        params = {'name': 'project.stage_completed', 'arguments': {'project_id': self.p['id']},
                  'delivery': {'url': 'https://example.com/events', 'secret': 'placeholder'}}
        db.save_subscription('test-sub', ('test', 'owner'), params, db.now() + 86400)
        self.selection = mock.patch.object(model_capabilities, 'validate_selection')
        self.selection.start()
        self.addCleanup(self.selection.stop)
        self.sequence = 0

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old_data, self.old_path
        self.temp.cleanup()

    def operation(self, action, **extra):
        self.sequence += 1
        p = workflows.project(self.p['id'])
        request = {'action': action, 'note': 'Reviewed within the authorized goal', **extra}
        return workflows.coordinate(p['id'], str(self.sequence), p['version'], request, self.actor)

    def start(self):
        return self.operation('start', machine='vps', cwd=self.temp.name)

    def dispatch(self, stage, action='dispatch', **extra):
        return self.operation(action, stage=stage, provider='agy' if stage == 'research' else 'codex',
                              model='verified-model', effort='medium', difficulty='moderate',
                              reason='Bounded scope with some uncertainty', instruction='Assigned work', **extra)

    def finish(self, output, status='delivered'):
        task = db.claim('vps', 'test')
        db.finish(task['id'], 'test', status, output, error='Failure' if status == 'failed' else None)
        workflows.advance_projects()
        return workflows.project(self.p['id'])

    def test_full_pipeline_handoffs_events_and_human_acceptance(self):
        self.start()
        self.dispatch('research')
        p = self.finish('Research with https://example.com and uncertainties')
        self.assertEqual(p['status'], 'awaiting_coordinator')
        self.assertEqual(len(p['stages']), 1)  # Scheduler did not dispatch plan.
        self.dispatch('plan')
        task = db.one('SELECT * FROM tasks WHERE id=?', (workflows.project(p['id'])['stages'][-1]['task_id'],))
        self.assertEqual(task['provider'], 'codex')
        self.assertIn('Research with https://example.com', task['prompt'])
        self.assertEqual(task['plan_only'], 1)
        self.finish('A concrete plan with tests')
        with self.assertRaisesRegex(ValueError, 'Accept'):
            self.dispatch('execute')
        self.operation('accept_plan')
        self.dispatch('execute')
        p = self.finish('Implemented and tested')
        self.assertIsNotNone(p['accepted_plan_by'])
        self.dispatch('review')
        self.finish('{"pass":false,"issues":["missing test"]}')
        self.dispatch('fix')
        self.finish('Added test')
        self.dispatch('review')
        self.finish('{"pass":true,"issues":[]}')
        self.operation('complete')
        p = workflows.project(p['id'])
        self.assertEqual(p['completed_by'], self.actor)
        self.assertIsNone(p['human_approved_by'])
        self.assertEqual(len(db.many('SELECT * FROM mcp_outbox')), 6)
        before = len(db.many('SELECT * FROM mcp_outbox'))
        workflows.advance_projects()
        self.assertEqual(before, len(db.many('SELECT * FROM mcp_outbox')))
        with self.assertRaises(ValueError):
            workflows.coordinate(p['id'], 'human', p['version'], {'action': 'approve_result', 'note': 'accepted'}, self.actor)
        workflows.coordinate(p['id'], 'human', p['version'], {'action': 'approve_result', 'note': 'accepted'}, 'user')
        self.assertEqual(workflows.project(p['id'])['human_approved_by'], 'user')

    def test_atomic_dispatch_idempotency_versions_and_running_guard(self):
        self.start()
        p = workflows.project(self.p['id'])
        req = {'action': 'dispatch', 'stage': 'research', 'provider': 'agy', 'model': 'model',
               'effort': 'low', 'difficulty': 'simple', 'reason': 'Simple lookup'}
        first = workflows.coordinate(p['id'], 'same', p['version'], req, self.actor)
        again = workflows.coordinate(p['id'], 'same', p['version'], req, self.actor)
        self.assertEqual(first, again)
        self.assertEqual(len(db.many('SELECT * FROM tasks')), 1)
        with self.assertRaises(ValueError):
            workflows.coordinate(p['id'], 'same', p['version'], {**req, 'effort': 'high'}, self.actor)
        with self.assertRaisesRegex(ValueError, 'version'):
            workflows.coordinate(p['id'], 'other', p['version'], req, self.actor)
        with self.assertRaisesRegex(ValueError, 'finish'):
            self.dispatch('research')
        with mock.patch.object(db, 'create_task', side_effect=RuntimeError('crash')):
            # Complete first task, then prove failed dispatch rolls back the version.
            self.finish('Research')
            current = workflows.project(p['id'])
            with self.assertRaises(RuntimeError):
                self.dispatch('plan')
            self.assertEqual(workflows.project(p['id'])['version'], current['version'])
            self.assertEqual(len(db.many('SELECT * FROM tasks')), 1)

    def test_provider_constraint_and_start_subscription_required(self):
        db.stop_subscription('test-sub', ('test', 'owner'))
        with self.assertRaisesRegex(ValueError, 'Subscribe'):
            self.start()
        self.assertEqual(workflows.project(self.p['id'])['status'], 'draft')
        with db.connect() as conn:
            conn.execute('UPDATE mcp_subscriptions SET active=1')
        self.start()
        with self.assertRaisesRegex(ValueError, 'authorized'):
            self.operation('dispatch', stage='research', provider='codex', model='model', effort='high', difficulty='complex', reason='test')
        with self.assertRaisesRegex(ValueError, 'another'):
            workflows.coordinate(self.p['id'], 'steal', 2, {'action': 'attention'}, 'chatgpt:other:owner')

    def test_retry_limit_and_no_research(self):
        self.start()
        self.dispatch('research')
        for _ in range(2):
            self.finish('Failed', 'failed')
            self.dispatch('research', action='retry')
        self.finish('Still failed', 'failed')
        with self.assertRaisesRegex(ValueError, 'retry limit'):
            self.dispatch('research', action='retry')
        self.assertEqual(len(db.many('SELECT * FROM tasks')), 3)

    def test_correction_limit(self):
        self.start()
        self.dispatch('research'); self.finish('Research')
        self.dispatch('plan'); self.finish('Plan')
        self.operation('accept_plan')
        self.dispatch('execute'); self.finish('Work')
        for _ in range(2):
            self.dispatch('review'); self.finish('{"pass":false,"issues":["issue"]}')
            self.dispatch('fix'); self.finish('Fix')
        self.dispatch('review'); self.finish('{"pass":false,"issues":["issue"]}')
        with self.assertRaisesRegex(ValueError, 'correction limit'):
            self.dispatch('fix')

    def test_capability_catalog_fallback_and_invalid_combinations(self):
        self.selection.stop()
        verified = [{'id': 'model', 'name': 'Verified', 'efforts': ['low', 'high'], 'default_effort': 'low'}]
        db.save_model_capabilities('vps', 'codex', verified)
        with mock.patch.object(model_capabilities.quota, 'models', side_effect=RuntimeError('unavailable')), mock.patch.object(model_capabilities.subprocess, 'run', side_effect=RuntimeError('unavailable')):
            result = model_capabilities.catalog(refresh=True)
            codex = result['providers'][0]
            self.assertTrue(codex['available']); self.assertTrue(codex['stale'])
            model_capabilities.validate_selection('vps', 'codex', 'model', 'high')
            with self.assertRaises(ValueError):
                model_capabilities.validate_selection('vps', 'codex', 'model', 'max')
            with self.assertRaises(ValueError):
                model_capabilities.validate_selection('vps', 'codex', 'made-up', 'high')
        self.assertFalse(model_capabilities.catalog('windows')['available'])

    def test_plan_commands_have_execution_restrictions(self):
        agy = runner.cli_command('agy', self.temp.name, None, 'model', 'low', plan_only=True)
        self.assertNotIn('--dangerously-skip-permissions', agy)
        self.assertIn('--sandbox', agy)
        self.assertIn('plan', agy)
        codex = runner.cli_command('codex', self.temp.name, None, plan_only=True)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', codex)


    def test_concurrent_duplicate_dispatch_creates_one_task(self):
        from concurrent.futures import ThreadPoolExecutor
        self.start()
        p = workflows.project(self.p['id'])
        request = {'action': 'dispatch', 'stage': 'research', 'provider': 'agy', 'model': 'model',
                   'effort': 'low', 'difficulty': 'simple', 'reason': 'Simple research'}
        def dispatch():
            return workflows.coordinate(p['id'], 'parallel', p['version'], request, self.actor)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(dispatch) for _ in range(2)]
            results = [f.result() for f in futures]
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(db.many('SELECT * FROM tasks')), 1)

    def test_skip_research_and_explicit_model_constraints(self):
        policies = {**self.policy, 'plan': {'providers': ['codex'], 'model': 'fixed', 'effort': 'high'}}
        self.p = workflows.create_coordinated('No research', 'Goal', 'Tests pass', policies, True, self.actor)
        with db.connect() as conn:
            conn.execute('UPDATE mcp_subscriptions SET arguments=?', (json.dumps({'project_id': self.p['id']}),))
        self.start()
        with self.assertRaisesRegex(ValueError, 'transition'):
            self.dispatch('research')
        with self.assertRaisesRegex(ValueError, 'explicitly'):
            self.dispatch('plan')
        self.operation('dispatch', stage='plan', provider='codex', model='fixed', effort='high', difficulty='complex', reason='Pinned by user')
        self.assertEqual(workflows.project(self.p['id'])['stages'][0]['model'], 'fixed')
        self.assertEqual(db.DATA_DIR.stat().st_mode & 0o777, 0o700)
        self.assertEqual(db.DB_PATH.stat().st_mode & 0o777, 0o600)
