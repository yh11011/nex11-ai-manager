import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from fastapi import HTTPException
import db
import server


class WorkspaceCreationTests(unittest.TestCase):
    def test_create_archive_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(db, "DATA_DIR", root / "data"), mock.patch.object(db, "DB_PATH", root / "data/tasks.sqlite3"), mock.patch.dict(os.environ, {"AI_MANAGER_PROJECT_ROOT": str(root)}):
                db.init()
                created = server.create_workspace(server.WorkspaceIn(name="新專案"))
                self.assertTrue(Path(created["cwd"]).is_dir())
                with self.assertRaises(HTTPException) as error:
                    server.create_workspace(server.WorkspaceIn(name="新專案"))
                self.assertEqual(error.exception.status_code, 409)
                for name in ("../escape", "/tmp/escape", ".", ".."):
                    with self.assertRaises(HTTPException):
                        server.create_workspace(server.WorkspaceIn(name=name))
                for archived in (True, False):
                    server.archive_workspace(server.WorkspaceArchiveIn(cwd=created["cwd"], archived=archived))
                    item = next(x for x in server.workspaces() if x["cwd"] == created["cwd"])
                    self.assertEqual(item.get("archived", False), archived)
                self.assertTrue(Path(created["cwd"]).is_dir())
