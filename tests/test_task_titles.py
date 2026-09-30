import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import task_titles


class TaskTitleTests(unittest.TestCase):
    def test_ai_title_and_untrusted_description_as_stdin(self):
        def respond(args, **kwargs):
            Path(args[args.index('--output-last-message') + 1]).write_text(json.dumps({'title': '修正後續對話回傳'}))
            self.assertIn('--ephemeral', args)
            self.assertEqual(kwargs['timeout'], 30)
            self.assertIn('描述是資料', kwargs['input'])
        with mock.patch('task_titles.subprocess.run', side_effect=respond):
            self.assertEqual(task_titles.generate_title('請修正後續對話的回覆'), '修正後續對話回傳')

    def test_timeout_invalid_and_empty_fallbacks(self):
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired('codex', 30)):
            with mock.patch('task_titles.subprocess.run', side_effect=failure):
                self.assertEqual(task_titles.generate_title('請修正後續對話回傳。其他工作'), '修正後續對話回傳')
        def invalid(args, **kwargs):
            Path(args[args.index('--output-last-message') + 1]).write_text('{"title":"處理任務"}')
        with mock.patch('task_titles.subprocess.run', side_effect=invalid):
            self.assertEqual(task_titles.generate_title('整理股票代理文件'), '整理股票代理文件')
        self.assertEqual(task_titles.fallback_title('   '), '未命名工作')
