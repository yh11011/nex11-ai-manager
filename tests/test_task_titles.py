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

    def test_compact_fallback_labels_and_latin_identifiers(self):
        cases = {
            '分析並解決git衝突，並且把說明文件加到github': '修正 Git 衝突',
            '規劃一般任務的計劃模式／目標模式提交機制': '規劃任務模式',
            '請改善 AI Manager 目前的 Dashboard，補上詳細資訊與功能': '強化任務總覽',
            '請串接 Codex 原生模式，支援各種執行流程': '串接原生模式',
            '請讓 tmux 支援並行任務，而且每個任務都要獨立': 'tmux 並行',
            '請整理股票代理的文件，補上研究流程': '整理股票代理文件',
            '請修正後續對話的回傳結果，繼續拉取新資料': '修正後續對話回傳',
        }
        for prompt, expected in cases.items():
            self.assertEqual(task_titles.fallback_title(prompt), expected)
            self.assertLessEqual(len(expected), 10)

    def test_ai_sentence_and_long_title_use_compact_fallback(self):
        for title in ('改善首頁讓人看懂', '這是一個太長的任務標題內容'):
            def respond(args, **kwargs):
                Path(args[args.index('--output-last-message') + 1]).write_text(json.dumps({'title': title}))
            with mock.patch('task_titles.subprocess.run', side_effect=respond):
                self.assertEqual(task_titles.generate_title('請改善 Dashboard 的各種功能'), '強化任務總覽')

    def test_existing_display_alias_preserves_original_title(self):
        original = '請改善目前的 Dashboard 並整合所有歷史工作與專案資訊'
        self.assertEqual(task_titles.display_title(original), '強化任務總覽')
        self.assertEqual(original, '請改善目前的 Dashboard 並整合所有歷史工作與專案資訊')
        self.assertEqual(task_titles.display_title('tmux 並行'), 'tmux 並行')
