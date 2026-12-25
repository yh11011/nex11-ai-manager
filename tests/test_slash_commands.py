import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
import db
import conversations as chat
import slash_commands as commands


class SlashCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = db.DATA_DIR, db.DB_PATH
        db.DATA_DIR = Path(self.tmp.name)
        db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
        db.init()
        self.task = db.create_task('Follow up', 'Investigate login', 'vps', 'codex', self.tmp.name,
                                   backup=False, interactive=True)
        self.controller = chat.Controller(self.task['id'])
        self.controller.task['thread_codex'] = 'thread-1'
        self.controller.execution_model = 'test-model'
        self.controller.rpc = mock.Mock()
        chat.set_state(self.task['id'], state='open', runtime_state='idle', controller_protocol=3)

    def tearDown(self):
        db.DATA_DIR, db.DB_PATH = self.old
        self.tmp.cleanup()

    def test_parser_arguments_unknown_and_regular_slashes(self):
        self.assertEqual(commands.parse('/plan')[1], '')
        self.assertEqual(commands.parse('/plan 重構登入流程')[1], '重構登入流程')
        for text in ('https://example.com/', '檢查 /tmp/repo', '/tmp/repo', '// comment', ' /plan literal', 'code a/b'):
            self.assertIsNone(commands.parse(text), text)
        for text in ('/foo', '/foo argument', '/'):
            with self.assertRaises(HTTPException) as error:
                commands.parse(text)
            self.assertEqual(error.exception.status_code, 400)
            self.assertIn('/plan', error.exception.detail)

    @mock.patch('conversations.start_terminal')
    def test_native_plan_persists_until_default_without_prompt_rules(self, terminal):
        c, task_id = self.controller, self.task['id']
        c.rpc.call.return_value = {'turn': {'id': 'first'}}
        c.dispatch()
        c.finalize({'id': 'first', 'status': 'completed', 'items': [
            {'id': 'first-answer', 'type': 'agentMessage', 'text': 'First result'}]})
        plan = chat.enqueue(task_id, '/plan 重構登入流程', 'plan-1')
        self.assertEqual(chat.enqueue(task_id, '/plan 重構登入流程', 'plan-1'), plan)
        self.assertEqual((plan['command'], plan['plan_only']), ('plan', 1))
        with db.connect() as conn:
            conn.execute('UPDATE tasks SET review=1,backup=1 WHERE id=?', (task_id,))
        c.rpc.call.return_value = {'turn': {'id': 'plan-round'}}
        c.dispatch()
        method, params = c.rpc.call.call_args.args
        self.assertEqual(method, 'turn/start')
        self.assertNotIn('sandboxPolicy', params)
        self.assertEqual(params['collaborationMode']['mode'], 'plan')
        self.assertNotIn('PLAN ONLY', params['input'][0]['text'])
        self.assertNotIn('/plan 重構登入流程', params['input'][0]['text'])
        self.assertEqual(chat.row(task_id)['turn_plan_only'], 1)
        with mock.patch('backup.snapshot') as backup, mock.patch('runner.run_ai') as review:
            c.finalize({'id': 'plan-round', 'status': 'completed', 'items': [
                {'id': 'plan-answer', 'type': 'plan', 'text': 'Planning result'}]})
            backup.assert_not_called()
            review.assert_not_called()
        self.assertEqual(db.one('SELECT output FROM tasks WHERE id=?', (task_id,))['output'], 'Planning result')
        self.assertEqual(chat.row(task_id)['runtime_state'], 'idle')
        chat.enqueue(task_id, 'Now answer a question only', 'ordinary')
        c.rpc.call.return_value = {'turn': {'id': 'next'}}
        c.dispatch()
        params = c.rpc.call.call_args.args[1]
        self.assertEqual(params['collaborationMode']['mode'], 'plan')
        c.finalize({'id': 'next', 'status': 'completed', 'items': []})
        chat.enqueue(task_id, '/default', 'switch-default')
        c.dispatch()
        self.assertEqual(c.rpc.call.call_args.args[0], 'thread/settings/update')
        self.assertEqual(c.rpc.call.call_args.args[1]['collaborationMode']['mode'], 'default')
        self.assertEqual(chat.row(task_id)['turn_plan_only'], 0)

    def test_active_round_plan_waits_and_bare_plan_only_switches_mode(self):
        c, task_id = self.controller, self.task['id']
        with db.connect() as conn:
            conn.execute("UPDATE conversation_messages SET state='submitted'")
        chat.set_state(task_id, runtime_state='running', turn_id='working')
        msg = chat.enqueue(task_id, '/plan', 'bare-plan')
        c.dispatch()
        c.rpc.call.assert_not_called()
        self.assertEqual(db.one('SELECT state FROM conversation_messages WHERE id=?', (msg['id'],))['state'], 'queued')
        chat.set_state(task_id, runtime_state='idle', turn_id=None)
        c.rpc.call.return_value = {'turn': {'id': 'plan'}}
        with mock.patch('conversations.start_terminal'):
            c.dispatch()
        self.assertEqual(c.rpc.call.call_args.args[0], 'thread/settings/update')
        self.assertNotIn('input', c.rpc.call.call_args.args[1])

    def test_status_help_confirmation_and_availability(self):
        context = commands.task_context(self.task['id'])
        count = len(db.many('SELECT * FROM conversation_messages'))
        status = commands.dispatch('/status', context='conversation', task=context)
        self.assertEqual(status['status'], 'queued')
        self.assertIn('/plan', commands.dispatch('/help', context='conversation', task=context)['message'])
        self.assertEqual(len(db.many('SELECT * FROM conversation_messages')), count)
        gate = commands.Command('stop', '停止工作', ('conversation',), lambda *a, **k: {'ok': True}, requires_confirmation=True)
        with mock.patch.dict(commands.COMMANDS, {'stop': gate}):
            with self.assertRaises(HTTPException) as error:
                commands.dispatch('/stop', context='conversation', task=context)
            self.assertTrue(error.exception.detail['confirmation_required'])
            self.assertEqual(commands.dispatch('/stop', context='conversation', task=context, confirmed=True), {'ok': True})
        for context_data in ({'provider': 'agy'}, {'provider': 'codex', 'interactive': False},
                             {'provider': 'codex', 'interactive': True, 'conversation_state': 'open', 'controller_protocol': 0}):
            self.assertFalse(commands.catalog('conversation', context_data)[0]['available'])

    def test_creation_modes_and_unknown_create_has_no_side_effects(self):
        planned = db.create_task('Planning', '/plan 整理股票代理文件', 'vps', 'codex', self.tmp.name,
                                 review=True, backup=True, interactive=True)
        self.assertEqual((planned['prompt'], planned['plan_only'], planned['backup'], planned['review']),
                         ('整理股票代理文件', 1, 0, 0))
        count = len(db.many('SELECT * FROM tasks'))
        for prompt in ('/plan', '/foo argument', '/status'):
            with self.assertRaises(HTTPException):
                db.create_task('Bad', prompt, 'vps', 'codex', self.tmp.name)
        self.assertEqual(len(db.many('SELECT * FROM tasks')), count)
        db.init()
        self.assertEqual(chat.row(self.task['id'])['controller_protocol'], 3)

    def test_agy_create_task_allows_native_slash_commands_and_preserves_prompt(self):
        for prompt in (
            '/goal 完成重構並通過測試',
            '/plan 盤點現有架構',
            '/boost 多代理調查',
            '/compact',
            '/usage',
            '/tmp/repo 檢查檔案',
        ):
            task = db.create_task('AGY Slash', prompt, 'vps', 'agy', self.tmp.name, backup=False)
            self.assertEqual(task['prompt'], prompt)
            self.assertEqual(task['codex_mode'], 'direct')

    def test_agy_slash_helpers_and_wrappers_preserve_index_zero(self):
        import antigravity
        import antigravity_hub
        import plans
        import runner

        self.assertEqual(antigravity.split_leading_slash_command('/goal 完成測試'), ('goal', '/goal', '完成測試'))
        self.assertEqual(antigravity.split_leading_slash_command('/compact'), ('compact', '/compact', ''))
        self.assertEqual(antigravity.split_leading_slash_command('/not-a-real-cmd'), ('not-a-real-cmd', '/not-a-real-cmd', ''))
        for non_cmd in ('/tmp/repo', '檢查 /tmp/repo', 'https://example.com/', '// comment', ' /goal literal'):
            self.assertIsNone(antigravity.split_leading_slash_command(non_cmd), non_cmd)

        # plans.build_step_prompt
        plan = {'title': '測試計畫', 'goal': '驗證前導斜槓', 'sync_branch': 'ai-sync/test', 'repo_key': 'o/r'}
        step_goal = {'seq': 1, 'title': '目標', 'instruction': '/goal 實作並測試', 'mode': 'execute', 'model': 'm'}
        built = plans.build_step_prompt(plan, step_goal, [], 2)
        self.assertTrue(built.startswith('/goal 實作並測試\n\n# 計畫：測試計畫'))
        self.assertEqual(built.count('/goal 實作並測試'), 1)

        step_usage = {'seq': 1, 'title': '用量', 'instruction': '/usage', 'mode': 'plan', 'model': 'm'}
        self.assertEqual(plans.build_step_prompt(plan, step_usage, [], 1), '/usage')

        # runner.task_prompt
        task_goal = db.create_task('Goal', built, 'vps', 'agy', self.tmp.name, backup=False)
        tp_goal = runner.task_prompt(task_goal['id'], built)
        self.assertTrue(tp_goal.startswith('/goal 實作並測試\n\nTask ID: '))
        self.assertIn('# 計畫：測試計畫', tp_goal)

        task_usage = db.create_task('Usage', '/usage', 'vps', 'agy', self.tmp.name, backup=False)
        self.assertEqual(runner.task_prompt(task_usage['id'], '/usage'), '/usage')

        # antigravity_hub._build_hub_prompt
        hub_goal = antigravity_hub._build_hub_prompt('/goal 修補問題', self.tmp.name, runner.PROGRESS_INSTRUCTION, plan_only=True)
        self.assertTrue(hub_goal.startswith('/goal 修補問題\n\n【嚴格唯讀規劃模式】'))
        self.assertEqual(antigravity_hub._build_hub_prompt('/compact', self.tmp.name, runner.PROGRESS_INSTRUCTION), '/compact')

        # prepend_context_preserving_slash keeps multi-line slash command intact at index 0
        ml = antigravity.prepend_context_preserving_slash('/goal line1\nline2', '## Pre-merge')
        self.assertTrue(ml.startswith('/goal line1\nline2\n\n## Pre-merge'))

    def test_agy_acp_validates_available_commands_update_fail_closed(self):
        import json
        import antigravity

        fake_acp = Path(self.tmp.name) / 'fake_acp_cmds.py'
        fake_acp.write_text(
            '#!/usr/bin/env python3\n'
            'import json, sys, time\n'
            'def send(obj):\n'
            '    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **obj}) + "\\n")\n'
            '    sys.stdout.flush()\n'
            'for line in sys.stdin:\n'
            '    msg = json.loads(line)\n'
            '    mid, method = msg.get("id"), msg.get("method")\n'
            '    if method == "initialize":\n'
            '        send({"id": mid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})\n'
            '    elif method in ("session/new", "session/load"):\n'
            '        sid = msg.get("params", {}).get("sessionId") or "acp-cmd-1"\n'
            '        send({"id": mid, "result": {"sessionId": sid, "configOptions": [\n'
            '            {"id": "mode", "currentValue": "default", "options": [{"value": "default"}, {"value": "plan"}]}\n'
            '        ]}})\n'
            '        if "OMIT_COMMANDS" not in sys.argv:\n'
            '            time.sleep(0.03)\n'
            '            send({"method": "session/update", "params": {"sessionId": sid, "update": {\n'
            '                "sessionUpdate": "available_commands_update",\n'
            '                "availableCommands": [\n'
            '                    {"name": "goal", "description": "Run until done."},\n'
            '                    {"name": "goal", "description": "Duplicate entry."},\n'
            '                    {"name": "usage", "description": "Show usage."}\n'
            '                ]\n'
            '            }}})\n'
            '    elif method == "session/set_config_option":\n'
            '        val = msg["params"]["value"]\n'
            '        send({"id": mid, "result": {"configOptions": [\n'
            '            {"id": "mode", "currentValue": val, "options": [{"value": "default"}, {"value": "plan"}]}\n'
            '        ]}})\n'
            '    elif method == "session/prompt":\n'
            '        sid = msg["params"]["sessionId"]\n'
            '        txt = msg["params"]["prompt"][0]["text"]\n'
            '        send({"method": "session/update", "params": {"sessionId": sid, "update": {\n'
            '            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": json.dumps({"text": txt})}\n'
            '        }}})\n'
            '        send({"id": mid, "result": {"stopReason": "end_turn"}})\n',
            encoding='utf-8',
        )
        fake_acp.chmod(0o755)

        def run_with_prompt(prompt, extra_args=()):
            t = db.create_task('ACP cmd', prompt, 'vps', 'agy', self.tmp.name, backup=False)
            db.update(t['id'], t['version'], status='running', lease_owner=f"runner:{t['id']}", lease_until=db.now() + 60)
            with mock.patch('cli_paths.resolve', side_effect=lambda cmd: [str(fake_acp), *extra_args, *cmd[1:]]):
                return t['id'], antigravity.run(t['id'], prompt, self.tmp.name, None, {'plan_only': 0})

        # Supported /goal stays at index 0 and receives PROGRESS_INSTRUCTION
        tid, (out, sid) = run_with_prompt('/goal 寫測試')
        self.assertEqual(sid, 'acp-cmd-1')
        sent = json.loads(out)['text']
        self.assertTrue(sent.startswith('/goal 寫測試'))
        self.assertIn('[進度:計畫]', sent)
        cmd_ev = db.one("SELECT message FROM events WHERE task_id=? AND kind='acp_slash_command'", (tid,))
        self.assertTrue(json.loads(cmd_ev['message'])['supported'])
        self.assertEqual(json.loads(cmd_ev['message'])['available_count'], 2)

        # Control-only /usage omits PROGRESS_INSTRUCTION
        _, (out_usage, _) = run_with_prompt('/usage')
        self.assertEqual(json.loads(out_usage)['text'], '/usage')

        # Unknown command fails closed
        with self.assertRaises(RuntimeError) as ctx:
            run_with_prompt('/not-a-real-cmd')
        self.assertIn('/not-a-real-cmd', str(ctx.exception))

        # Missing available_commands_update fails closed for slash commands
        with self.assertRaises(RuntimeError) as ctx:
            run_with_prompt('/goal 測試', extra_args=('OMIT_COMMANDS',))
        self.assertIn('available_commands_update', str(ctx.exception))

    def test_namespaced_skills_and_acp_flags(self):
        import json
        import antigravity
        import plans
        import runner

        parsed = antigravity.split_leading_slash_command('/stitch::generate-design 建立首頁')
        self.assertEqual(parsed, ('stitch::generate-design', '/stitch::generate-design', '建立首頁'))
        self.assertIsNone(antigravity.split_leading_slash_command('/tmp/foo/bar 檢查檔案'))
        self.assertIsNone(antigravity.split_leading_slash_command('https://example.com/a'))

        extra = Path(self.tmp.name) / 'extra-lib'
        extra.mkdir()

        # engine='hub' combined with ACP-only features must fail fast
        with mock.patch('model_capabilities.resolve_agy_selection', return_value=('gemini-4-neon-medium', 'medium')):
            with self.assertRaises(ValueError):
                plans.create_plan(
                    title='Conflict', goal='Test', cwd=self.tmp.name,
                    steps=[{'title': 'S1', 'instruction': '/goal 跑到底', 'model': 'gemini-4-neon-medium', 'engine': 'hub'}],
                )
            with self.assertRaises(ValueError):
                plans.create_plan(
                    title='Conflict2', goal='Test', cwd=self.tmp.name,
                    steps=[{'title': 'S1', 'instruction': 'hi', 'model': 'gemini-4-neon-medium', 'engine': 'hub', 'agent': 'challenger'}],
                )

            # add_dirs + agent auto-route to agy acp (bypassing Hub) and pass --add-dir & --agent flags
            plan = plans.create_plan(
                title='Dual Engine', goal='Route add_dirs+agent to ACP', cwd=self.tmp.name,
                default_machine='vps',
                steps=[{
                    'title': 'Cross Repo Review',
                    'instruction': '審查跨專案介面',
                    'model': 'gemini-4-neon-medium',
                    'add_dirs': [str(extra)],
                    'agent': 'challenger',
                }],
            )
        task_id = plan['steps'][0]['task_id']
        with mock.patch('antigravity_hub.is_available', return_value=True), \
             mock.patch('antigravity_hub.run') as hub_mock, \
             mock.patch('antigravity.run', return_value=('acp ok', 'sess-acp-flags')) as acp_mock:
            out, sid = runner.run_ai(task_id, 'agy', '審查跨專案介面', self.tmp.name, None)
        self.assertEqual((out, sid), ('acp ok', 'sess-acp-flags'))
        hub_mock.assert_not_called()
        passed_settings = acp_mock.call_args.args[4]
        self.assertEqual(passed_settings['agy_agent'], 'challenger')
        self.assertEqual(json.loads(passed_settings['agy_add_dirs_json']), [str(extra.resolve())])

        # Explicit engine='hub' must fail-fast when Hub is offline instead of silently falling back to ACP
        with mock.patch('model_capabilities.resolve_agy_selection', return_value=('gemini-4-neon-medium', 'medium')):
            hub_plan = plans.create_plan(
                title='Strict Hub', goal='Fail fast if Hub offline', cwd=self.tmp.name,
                default_machine='vps',
                steps=[{'title': 'S1', 'instruction': 'hi', 'model': 'gemini-4-neon-medium', 'engine': 'hub'}],
            )
        hub_tid = hub_plan['steps'][0]['task_id']
        with mock.patch('antigravity_hub.is_available', return_value=False):
            with self.assertRaises(RuntimeError):
                runner.run_ai(hub_tid, 'agy', 'hi', self.tmp.name, None)
