"""Regression checks for preserving local edits during guidance installation."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from sync import synchronize


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source.md'
        self.source.write_text('new guidance\n')
        self.target = self.root / 'installed/AGENTS.md'
        self.state = self.root / 'state.json'
        self.manifest = self.root / 'manifest.json'
        self.entries = [{'source': 'source.md', 'target': str(self.target), 'initial_sha256': None}]
        self.save_manifest()

    def save_manifest(self):
        self.manifest.write_text(json.dumps({'version': 1, 'entries': self.entries}))

    def test_check_is_read_only_and_install_is_idempotent(self):
        self.assertEqual(synchronize(self.manifest, self.state), [str(self.target)])
        self.assertFalse(self.target.parent.exists())
        self.assertFalse(self.state.exists())
        synchronize(self.manifest, self.state, True)
        self.assertEqual(self.target.read_text(), self.source.read_text())
        self.assertEqual(synchronize(self.manifest, self.state, True), [])
        self.source.write_text('updated source\n')
        synchronize(self.manifest, self.state, True)
        self.assertEqual(self.target.read_text(), 'updated source\n')

    def test_reviewed_initial_content_can_be_replaced(self):
        self.target.parent.mkdir()
        self.target.write_text('reviewed old content\n')
        self.entries[0]['initial_sha256'] = hashlib.sha256(self.target.read_bytes()).hexdigest()
        self.save_manifest()
        synchronize(self.manifest, self.state, True)
        self.assertEqual(self.target.read_text(), self.source.read_text())

    def test_local_edit_blocks_entire_batch(self):
        second = self.root / 'second/PROJECT_MAP.md'
        second.parent.mkdir()
        second.write_text('unreviewed user change\n')
        self.entries.append({'source': 'source.md', 'target': str(second), 'initial_sha256': None})
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'Local edits'):
            synchronize(self.manifest, self.state, True)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.state.exists())
        self.assertEqual(second.read_text(), 'unreviewed user change\n')

    def test_local_edits_after_install_are_preserved(self):
        synchronize(self.manifest, self.state, True)
        self.target.write_text('local edit\n')
        self.source.write_text('new upstream\n')
        with self.assertRaisesRegex(ValueError, 'Local edits'):
            synchronize(self.manifest, self.state, True)
        self.assertEqual(self.target.read_text(), 'local edit\n')

    def test_symlink_destination_is_rejected(self):
        self.target.parent.mkdir()
        self.target.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, 'Invalid/duplicate'):
            synchronize(self.manifest, self.state, True)
        self.assertEqual(self.source.read_text(), 'new guidance\n')

    def test_source_outside_package_is_rejected(self):
        self.entries[0]['source'] = '../outside.md'
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'Invalid source'):
            synchronize(self.manifest, self.state, True)
        self.assertFalse(self.target.exists())


if __name__ == '__main__':
    unittest.main()
