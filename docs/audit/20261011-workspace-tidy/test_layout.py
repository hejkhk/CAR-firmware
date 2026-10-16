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
        manifest = {'schema': 1, 'moves': [row]}
        self.expected = json.loads(json.dumps(manifest))
        return p, manifest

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
        self.assertEqual(check_archives(self.root, manifest, self.expected), (1, 1))

    def test_directory_empty_subdirectory_preserved(self):
        p, manifest = self.fixture(True)
        self.assertEqual(check_archives(self.root, manifest, self.expected), (1, 1))
        (p / 'empty').rmdir()
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            check_archives(self.root, manifest, self.expected)

    def test_changed_archive_bytes_rejected(self):
        p, manifest = self.fixture()
        p.write_bytes(b'modified')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            check_archives(self.root, manifest, self.expected)

    def test_original_path_duplicate_rejected(self):
        _, manifest = self.fixture()
        (self.root / 'old').write_bytes(b'original')
        with self.assertRaisesRegex(ValueError, 'original path still present'):
            check_archives(self.root, manifest, self.expected)

    def test_destination_escape_rejected(self):
        _, manifest = self.fixture()
        manifest['moves'][0]['destination'] = 'archive/../../old'
        with self.assertRaisesRegex(ValueError, 'committed move set|escapes workspace'):
            check_archives(self.root, manifest, self.expected)

    def test_invalid_or_duplicate_manifest_rejected(self):
        with self.assertRaisesRegex(ValueError, 'invalid archive manifest'):
            check_archives(self.root, {'schema': 1, 'moves': []})
        _, manifest = self.fixture()
        manifest['moves'].append(manifest['moves'][0].copy())
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            check_archives(self.root, manifest, self.expected)


class ConsolidatedLayoutTests(unittest.TestCase):
    setUp = LayoutTests.setUp
    fixture = LayoutTests.fixture

    def test_omitted_row_and_recomputed_hash_rejected(self):
        p, manifest=self.fixture()
        extra=dict(manifest['moves'][0],source='other',destination='archive/backups/other')
        self.expected['moves'].append(extra)
        with self.assertRaisesRegex(ValueError,'committed move set'):
            check_archives(self.root,manifest,self.expected)
        self.expected['moves'].pop()
        p.write_bytes(b'forged')
        record,digest=tree_record(p);manifest['moves'][0].update(tree_sha256=digest,bytes=6)
        with self.assertRaisesRegex(ValueError,'committed move set'):
            check_archives(self.root,manifest,self.expected)

    def test_root_windows_junction_rejected_before_resolve(self):
        import os, subprocess
        if os.name!='nt':self.skipTest('Windows junction integration')
        p,manifest=self.fixture(True)
        target=p.parent/'target';p.rename(target)
        cp=subprocess.run(['cmd','/c','mklink','/J',str(p),str(target)],capture_output=True)
        self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
        try:
            with self.assertRaisesRegex(ValueError,'reparse point'):
                check_archives(self.root,manifest,self.expected)
        finally:os.rmdir(p)  # 仅移除junction本身，不递归删除目标。


class ActiveEntryReparseTests(unittest.TestCase):
    setUp = LayoutTests.setUp

    def test_required_directories_reject_real_windows_junctions(self):
        import os,subprocess
        if os.name!='nt':self.skipTest('Windows integration')
        with tempfile.TemporaryDirectory(dir=self.root.parent) as tmp:
            target=Path(tmp)
            for name in CORE_DIRS:
                link=self.root/name
                self.assertTrue(link.resolve().is_relative_to(self.root.resolve()))
                link.rmdir()
                cp=subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],capture_output=True)
                self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
                try:
                    with self.assertRaisesRegex(ValueError,'reparse point'):check_root(self.root)
                    self.assertEqual(main(['--root',str(self.root)]),1)
                finally:os.rmdir(link);link.mkdir()

    def test_each_required_file_is_checked_for_reparse_before_type(self):
        from unittest.mock import patch
        from check_layout import reject_reparse
        with patch('check_layout.reject_reparse',wraps=reject_reparse) as checked:
            check_root(self.root)
        self.assertEqual({c.args[0] for c in checked.call_args_list},
                         {self.root/name for name in CORE_DIRS|CORE_FILES})


class OptionalRootTests(unittest.TestCase):
    setUp = LayoutTests.setUp

    def test_optional_real_windows_junctions_rejected_without_manifest(self):
        import os,subprocess
        if os.name!='nt':self.skipTest('Windows integration')
        with tempfile.TemporaryDirectory(dir=self.root.parent) as tmp:
            for name in ('archive','validation_runs'):
                link=self.root/name
                cp=subprocess.run(['cmd','/c','mklink','/J',str(link),tmp],capture_output=True)
                self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
                try:
                    with self.assertRaisesRegex(ValueError,'reparse point'):check_root(self.root)
                    self.assertEqual(main(['--root',str(self.root)]),1)
                finally:os.rmdir(link)

    def test_optional_absent_or_ordinary_directories_allowed(self):
        check_root(self.root)
        for name in ('archive','validation_runs'):(self.root/name).mkdir()
        check_root(self.root)

    def test_optional_name_cannot_hide_a_file(self):
        for name in ('archive','validation_runs'):
            p=self.root/name;p.write_text('not a directory','utf8')
            with self.assertRaisesRegex(ValueError,'not a directory'):check_root(self.root)
            p.unlink()


if __name__ == '__main__':
    unittest.main()
