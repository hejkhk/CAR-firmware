"""独立交付目录正反例；夹具只在407/validation_runs，不操作设备。"""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import publish_firmware as pub

ROOT = Path(__file__).resolve().parents[1]


class FirmwareFolderTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'validation_runs').mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / 'validation_runs')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'checkout'; self.root.mkdir()
        self.external = self.root.parent / 'outside'; self.external.mkdir()
        self.source = self.root / 'F407Project/Bootloader/release'
        self.source.mkdir(parents=True)
        for name in pub.PAYLOADS | {'SHA256.json', 'BUILD_MANIFEST.json'}:
            shutil.copyfile(ROOT / 'F407Project/Bootloader/release' / name, self.source / name)

    def publish(self):
        with patch.object(pub, 'check_release') as check:
            version = pub.publish(self.root)
        check.assert_called_once_with(self.root)
        return version

    def junction(self, path, target):
        import contextlib
        @contextlib.contextmanager
        def fixture():
            if os.name != 'nt': self.skipTest('Windows junction integration')
            cp = subprocess.run(['cmd', '/c', 'mklink', '/J', str(path), str(target)], capture_output=True)
            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
            try: yield path
            finally: os.rmdir(path)  # 只移除已知junction自身，不递归操作目标。
        return fixture()

    def test_publish_all_nine_payloads_byte_identical(self):
        self.publish(); top = self.root / '固件'
        for name in pub.PAYLOADS:
            folder = 'OTA' if name.endswith('_OTA.bin') else 'STLink'
            self.assertEqual((top / folder / name).read_bytes(), (self.source / name).read_bytes())

    def test_ota_manifest_has_only_three_bin_packages(self):
        self.publish(); manifest = json.loads((self.root / '固件/OTA/SHA256.json').read_text('utf8'))
        self.assertEqual(set(manifest), {name + '_OTA.bin' for name in pub.NAMES})
        self.assertEqual(len(manifest), 3)

    def test_root_manifest_covers_all_thirteen_other_files(self):
        self.publish(); top = self.root / '固件'
        manifest = json.loads((top / 'SHA256.json').read_text('utf8'))
        actual = {p.relative_to(top).as_posix(): p.read_bytes() for p in top.rglob('*')
                  if p.is_file() and p != top / 'SHA256.json'}
        self.assertEqual(len(actual), 13)
        self.assertEqual(manifest, pub.hashes(actual))

    def test_changed_source_rejected_without_creating_delivery(self):
        path = self.source / 'F407_OTA.bin'; path.write_bytes(path.read_bytes() + b'bad')
        with self.assertRaisesRegex(ValueError, 'source payload hash mismatch'): self.publish()
        self.assertFalse((self.root / '固件').exists())

    def test_strict_source_failure_cannot_publish(self):
        with patch.object(pub, 'check_release', side_effect=AssertionError('fixture failed')):
            with self.assertRaisesRegex(AssertionError, 'fixture failed'): pub.publish(self.root)
        self.assertFalse((self.root / '固件').exists())

    def test_modified_delivery_rejected(self):
        self.publish(); path = self.root / '固件/OTA/F407_OTA.bin'
        data = bytearray(path.read_bytes()); data[100] ^= 1; path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'delivery bytes mismatch'): pub.verify_delivery(self.root)

    def test_unknown_user_file_is_not_deleted_or_overwritten(self):
        top = self.root / '固件'; top.mkdir(); path = top / '用户资料.txt'; path.write_text('keep', 'utf8')
        with self.assertRaisesRegex(ValueError, 'unknown firmware file'): self.publish()
        self.assertEqual(path.read_text('utf8'), 'keep')
        self.assertEqual(list(top.iterdir()), [path])

    def test_top_junction_rejected_before_write(self):
        with self.junction(self.root / '固件', self.external):
            with self.assertRaisesRegex(ValueError, 'reparse point'): self.publish()
        self.assertEqual(list(self.external.iterdir()), [])

    def test_nested_junction_rejected_before_write(self):
        top = self.root / '固件'; top.mkdir()
        with self.junction(top / 'OTA', self.external):
            with self.assertRaisesRegex(ValueError, 'reparse point'): self.publish()
        self.assertEqual(list(self.external.iterdir()), [])

    def test_root_junction_rejected_before_strict_check(self):
        with self.junction(self.root.parent / 'alias', self.root) as alias:
            with patch.object(pub, 'check_release') as check:
                with self.assertRaisesRegex(ValueError, 'reparse point'): pub.publish(alias)
            check.assert_not_called()

    def test_repeat_publication_is_idempotent(self):
        self.publish(); top = self.root / '固件'
        before = {p.relative_to(top).as_posix(): p.read_bytes() for p in top.rglob('*') if p.is_file()}
        self.publish()
        self.assertEqual(before, {p.relative_to(top).as_posix(): p.read_bytes() for p in top.rglob('*') if p.is_file()})

    def test_missing_payload_is_not_accepted(self):
        (self.source / 'F103_IMU_OTA.bin').unlink()
        with self.assertRaises(OSError): self.publish()
        self.assertFalse((self.root / '固件').exists())


    def test_operator_jsonl_is_preserved_and_not_published(self):
        self.publish(); log=self.root/'固件/OTA/1.jsonl';log.write_bytes(b'operator original log')
        self.publish();pub.verify_delivery(self.root)
        self.assertEqual(log.read_bytes(),b'operator original log')
        manifest=json.loads((self.root/'固件/SHA256.json').read_text(encoding='utf8'))
        self.assertNotIn('OTA/1.jsonl',manifest)

if __name__ == '__main__': unittest.main()
