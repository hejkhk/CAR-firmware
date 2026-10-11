"""目录整理正反例；所有夹具位于407内，不修改真实资料。"""
from pathlib import Path
import json
import tempfile
import unittest
from check_layout import CORE_DIRS, CORE_FILES, check_root, check_archives, tree_record, main


class LayoutTests(unittest.TestCase):
    def setUp(self):
        out = Path(__file__).resolve().parents[3] / 'validation_runs'
        out.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='tidy_case_', dir=out)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in CORE_DIRS:
            (self.root / name).mkdir()
        for name in CORE_FILES:
            (self.root / name).write_text('# fixture', encoding='utf-8')

    def fixture(self, directory=False):
        p = self.root / 'archive/backups/old'
        p.parent.mkdir(parents=True)
        if directory:
            p.mkdir()
            (p / 'empty').mkdir()
            (p / 'data.txt').write_bytes(b'original')
        else:
            p.write_bytes(b'original')
        record, digest = tree_record(p)
        row = dict(source='old', destination='archive/backups/old', kind='directory' if directory else 'file', files=len(record['files']), bytes=sum(x['bytes'] for x in record['files'].values()), tree_sha256=digest)
        return p, {'schema': 1, 'moves': [row]}

    def test_clean_clone_without_local_archive(self):
        self.assertEqual(main(['--root', str(self.root)]), 0)

    def test_missing_active_pc_rejected(self):
        (self.root / 'PC').rmdir()
        self.assertEqual(main(['--root', str(self.root)]), 1)

    def test_legacy_project_at_root_rejected(self):
        (self.root / 'wit').mkdir()
        with self.assertRaisesRegex(ValueError, 'unorganized'):
            check_root(self.root)

    def test_scattered_backup_at_root_rejected(self):
        (self.root / 'old.zip').write_bytes(b'fixture')
        self.assertEqual(main(['--root', str(self.root)]), 1)

    def test_file_archive_matches_original(self):
        _, manifest = self.fixture()
        self.assertEqual(check_archives(self.root, manifest), (1, 1))

    def test_directory_empty_subdirectory_preserved(self):
        p, manifest = self.fixture(True)
        self.assertEqual(check_archives(self.root, manifest), (1, 1))
        (p / 'empty').rmdir()
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            check_archives(self.root, manifest)

    def test_changed_archive_bytes_rejected(self):
        p, manifest = self.fixture()
        p.write_bytes(b'modified')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            check_archives(self.root, manifest)

    def test_original_path_duplicate_rejected(self):
        _, manifest = self.fixture()
        (self.root / 'old').write_bytes(b'original')
        with self.assertRaisesRegex(ValueError, 'original path still present'):
            check_archives(self.root, manifest)

    def test_destination_escape_rejected(self):
        _, manifest = self.fixture()
        manifest['moves'][0]['destination'] = 'archive/../../old'
        with self.assertRaisesRegex(ValueError, 'escapes workspace'):
            check_archives(self.root, manifest)

    def test_invalid_or_duplicate_manifest_rejected(self):
        with self.assertRaisesRegex(ValueError, 'invalid archive manifest'):
            check_archives(self.root, {'schema': 1, 'moves': []})
        _, manifest = self.fixture()
        manifest['moves'].append(manifest['moves'][0].copy())
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            check_archives(self.root, manifest)


if __name__ == '__main__':
    unittest.main()
