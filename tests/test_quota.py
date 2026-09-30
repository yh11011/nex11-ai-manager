import json
import queue
import unittest
from unittest import mock

import quota


class FakeProcess:
    def __init__(self):
        self.sent = []
        self.lines = queue.Queue()
        self.stdin = self
        self.stdout = self
        self.buffer = ""

    def write(self, value):
        self.buffer += value

    def flush(self):
        message = json.loads(self.buffer)
        self.buffer = ""
        self.sent.append(message)
        if message.get("id") == 1:
            self.lines.put(json.dumps({"id": 1, "result": {}}) + "\n")
        elif message.get("id") == 2:
            self.lines.put(json.dumps({"id": 2, "result": {"data": []}}) + "\n")

    def __iter__(self):
        while True:
            line = self.lines.get()
            if line is None:
                return
            yield line

    def terminate(self):
        self.lines.put(None)

    def wait(self, timeout=None):
        return 0


class QuotaTests(unittest.TestCase):
    def test_app_server_initializes_before_query(self):
        process = FakeProcess()
        with mock.patch.object(quota.subprocess, "Popen", return_value=process):
            self.assertEqual(quota.request("model/list", {"limit": 10}), {"data": []})
        self.assertEqual([message["method"] for message in process.sent],
                         ["initialize", "initialized", "model/list"])

    def test_model_list_reads_pages_and_rejects_repeated_cursor(self):
        with mock.patch.object(quota, "request", side_effect=[
            {"data": [{"model": "one"}], "nextCursor": "next"},
            {"data": [{"model": "two"}], "nextCursor": None},
        ]) as query:
            self.assertEqual([item["model"] for item in quota.models()], ["one", "two"])
            self.assertEqual(query.call_args_list[1].args[1]["cursor"], "next")
        with mock.patch.object(quota, "request", side_effect=[
            {"data": [], "nextCursor": "same"}, {"data": [], "nextCursor": "same"},
        ]):
            with self.assertRaisesRegex(RuntimeError, "repeated cursor"):
                quota.models()


if __name__ == "__main__":
    unittest.main()
