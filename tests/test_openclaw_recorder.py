import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("openclaw_recorder", Path(__file__).resolve().parents[1] / "docs/openclaw-manager/recorder.py")
recorder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recorder)


class RecorderTests(unittest.TestCase):
    def test_new_record_only_creates_draft(self):
        with patch.object(recorder, "request", return_value={"id": "p1", "status": "draft"}) as req:
            result = recorder.record_work("修正畫面", "/tmp/project", "codex", "proposed", "待使用者確認")
        self.assertFalse(result["execution_started"])
        self.assertEqual(result["project_id"], result["id"])
        method, path, body = req.call_args.args
        self.assertEqual((method, path), ("POST", "/ai/api/projects"))
        self.assertEqual(json.loads(body["idea"])["events"][0]["state"], "proposed")

    def test_append_approval_does_not_dispatch(self):
        data = {"kind": recorder.MARKER, "workspace": "/tmp/project", "provider": "agy", "events": []}
        draft = {"id": "p1", "title": "工作", "status": "draft", "idea": json.dumps(data)}
        with patch.object(recorder, "request", side_effect=[draft, {"id": "p1", "status": "draft"}]) as req:
            recorder.record_work("工作", "/tmp/project", "agy", "approved", "使用者確認訊息", "p1")
        self.assertEqual([c.args[:2] for c in req.call_args_list],
                         [("GET", "/ai/api/projects/p1"), ("PUT", "/ai/api/projects/p1")])

    def test_rejects_other_drafts_and_published_projects(self):
        for status, idea in [("running", "{}"), ("draft", '{"kind":"other"}')]:
            with self.subTest(status=status), patch.object(recorder, "request", return_value={"status": status, "idea": idea}):
                with self.assertRaises(ValueError):
                    recorder.read_work("p1")

    def test_no_request_before_valid_proposal(self):
        with patch.object(recorder, "request") as req:
            with self.assertRaises(ValueError):
                recorder.record_work("工作", "/tmp/project", "codex", "running", "不能直接開工")
        req.assert_not_called()

    def test_rejects_path_injection_before_request(self):
        with patch.object(recorder, "request") as req:
            with self.assertRaises(ValueError):
                recorder.read_work("../tasks")
        req.assert_not_called()

    def test_ambiguous_creation_is_not_retried(self):
        with patch.object(recorder, "request", side_effect=RuntimeError("timeout")) as req:
            with self.assertRaises(RuntimeError):
                recorder.record_work("工作", "/tmp/project", "self", "proposed", "proposal")
        self.assertEqual(req.call_count, 1)

    def test_local_records_never_call_ai_manager(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                "OPENCLAW_RECORDS_MODE": "local", "OPENCLAW_RECORDS_DIR": directory}), patch.object(recorder, "request") as req:
            first = recorder.record_work("測試", "/tmp/project", "codex", "proposed", "待確認")
            second = recorder.record_work("測試", "/tmp/project", "codex", "approved", "已確認", first["id"])
            saved = recorder.read_work(first["id"])
            self.assertEqual([e["state"] for e in saved["record"]["events"]], ["proposed", "approved"])
            self.assertEqual(second["storage"], "local")
            self.assertFalse(second["synchronized"])
            self.assertFalse(second["execution_started"])
        req.assert_not_called()


if __name__ == "__main__":
    unittest.main()
