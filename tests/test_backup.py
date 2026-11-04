import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backup
import db


class BackupTests(unittest.TestCase):
    def test_excludes_secrets_and_keeps_two_versions(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = root / "source"
            source.mkdir()
            (source / "readme.md").write_text("before")
            (source / ".env").write_text("SECRET=hidden")
            (source / "local.properties").write_text("sdk.dir=/Users/dev/Android/Sdk")
            (source / "release.keystore").write_bytes(b"keystore")
            (source / "release.jks").write_bytes(b"jks")
            build_dir = source / "android" / "app" / "build"
            build_dir.mkdir(parents=True)
            (build_dir / "app-debug.apk").write_bytes(b"PK\x03\x04apk")
            (source / "key.txt").write_text("-----BEGIN PRIVATE KEY-----\nsecret")
            (source / "big.bin").write_bytes(b"x" * 100)
            original_command = backup.command

            def local_gh(args, cwd):
                if args[0] == "gh" and args[1:3] == ["repo", "create"]:
                    bare = root / "remote.git"
                    original_command(["git", "init", "--bare", str(bare)], root)
                    original_command(["git", "remote", "add", "origin", str(bare)], cwd)
                    original_command(["git", "push", "origin", "main"], cwd)
                    return ""
                if args[0] == "gh" and args[1:3] == ["repo", "view"]:
                    return "https://github.com/example/private"
                return original_command(args, cwd)

            with patch.object(db, "DATA_DIR", root / "data"), patch.object(backup, "command", side_effect=local_gh):
                url, skipped, count = backup.snapshot("task1", str(source), "before")
                self.assertEqual(url, "https://github.com/example/private")
                self.assertEqual(count, 2)
                self.assertIn(".env", skipped)
                self.assertIn("local.properties", skipped)
                self.assertIn("release.keystore", skipped)
                self.assertIn("release.jks", skipped)
                self.assertFalse((root / "data" / "snapshots" / "task1" / "files" / "android" / "app" / "build").exists())
                self.assertIn("key.txt", skipped)
                (source / "readme.md").write_text("after")
                backup.snapshot("task1", str(source), "after")
                history = original_command(["git", "log", "--oneline"], root / "data" / "snapshots" / "task1")
                self.assertEqual(len(history.splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
