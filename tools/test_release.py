"""Rehashed malformed release fixtures must fail semantic checks; never touch real packages."""
from pathlib import Path
import os
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REL = Path('F407Project/Bootloader/release')


def decode_hex(path):
    data, upper = {}, 0
    for line in path.read_text().splitlines():
        rec = bytes.fromhex(line[1:])
        if rec[3] == 4:
            upper = int.from_bytes(rec[4:6], 'big') << 16
        elif rec[3] == 0:
            start = upper + int.from_bytes(rec[1:3], 'big')
            data.update((start + i, b) for i, b in enumerate(rec[4:-1]))
    return data


def write_hex(path, data):
    lines, upper, block, start = [], None, [], None
    def record(addr, kind, payload):
        raw = bytes([len(payload), addr >> 8, addr & 255, kind]) + bytes(payload)
        return ':' + raw.hex().upper() + f'{(-sum(raw)) & 255:02X}'
    def flush():
        nonlocal upper, block
        if not block:
            return
        if start >> 16 != upper:
            upper = start >> 16
            lines.append(record(0, 4, struct.pack('>H', upper)))
        lines.append(record(start & 65535, 0, block))
        block = []
    for addr, b in sorted(data.items()):
        if block and (len(block) == 16 or addr != start + len(block) or addr >> 16 != start >> 16):
            flush()
        if not block:
            start = addr
        block.append(b)
    flush()
    lines.append(':00000001FF')
    path.write_text('\n'.join(lines) + '\n', encoding='ascii')


class ReleaseSemanticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='car-release-check-')
        cls.base = Path(cls.temp.name) / 'base'
        build = json.loads((ROOT / REL / 'BUILD_MANIFEST.json').read_text(encoding='utf-8'))
        # Use the frozen package's complete snapshot; copy unlisted source too so positive
        # verification detects stale packages instead of silently hiding new inputs.
        for folder in ('F407Project', '103wit', '103arm', 'PC', 'tools'):
            for p in (ROOT / folder).rglob('*'):
                if (p.is_file() and p.suffix.lower() in
                    {'.c', '.cpp', '.h', '.hpp', '.s', '.sct', '.uvprojx', '.ioc', '.py'} and
                    not {'build', '__pycache__', 'release'} & set(p.relative_to(ROOT).parts)):
                    dest = cls.base / p.relative_to(ROOT)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, dest)
        for name in ['BUILD_MANIFEST.json', 'SHA256.json', *build['artifacts']]:
            dest = cls.base / REL / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / REL / name, dest)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.fixture = Path(self.temp.name) / self._testMethodName
        shutil.copytree(self.base, self.fixture)

    def check(self, good=False):
        d = self.fixture / REL
        manifest = json.loads((d / 'SHA256.json').read_text())
        for name in manifest:
            b = (d / name).read_bytes()
            manifest[name] = {'size': len(b), 'sha256': hashlib.sha256(b).hexdigest()}
        (d / 'SHA256.json').write_text(json.dumps(manifest), encoding='utf-8')
        build = json.loads((d / 'BUILD_MANIFEST.json').read_text(encoding='utf-8'))
        build['artifacts'] = manifest
        (d / 'BUILD_MANIFEST.json').write_text(json.dumps(build), encoding='utf-8')
        # 必须显式启动真实优化子进程；父进程-OO不会自动传递给子解释器。
        modes = [('normal', [], None), ('-O', ['-O'], None),
                 ('-OO', ['-OO'], None), ('PYTHONOPTIMIZE=2', [], '2')]
        for label, flags, optimize in modes:
            with self.subTest(interpreter=label):
                env = os.environ.copy();env.pop('PYTHONOPTIMIZE', None)
                if optimize:env['PYTHONOPTIMIZE'] = optimize
                p = subprocess.run([sys.executable, '-B', *flags, '-X', 'utf8',
                                    str(self.fixture / 'tools/check_release.py')],
                                   cwd=self.fixture, env=env, capture_output=True,
                                   text=True, encoding='utf-8')
                if good:
                    self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                    self.assertIn('RELEASE CHECK PASS', p.stdout)
                else:
                    self.assertNotEqual(p.returncode, 0, 'Malformed rehashed fixture accepted: ' + p.stdout)
                if self._testMethodName == 'test_new_source_not_in_manifest':
                    # 同样测试真实发布入口，防止只修检查器但发布器绕过门禁。
                    p = subprocess.run([sys.executable, '-B', *flags, '-X', 'utf8',
                                        str(self.fixture / 'tools/publish_firmware.py'),
                                        '--root', str(self.fixture)], cwd=self.fixture,
                                       env=env, capture_output=True, text=True, encoding='utf-8')
                    self.assertNotEqual(p.returncode, 0, 'Publisher accepted stale source: ' + p.stdout)
                    self.assertFalse((self.fixture / '固件').exists())

    def mutate_hex(self, name, mutate):
        p = self.fixture / REL / name
        b = decode_hex(p)
        mutate(b)
        write_hex(p, b)

    def test_valid_current_package(self):
        self.check(good=True)

    def test_new_source_not_in_manifest(self):
        (self.fixture / '103arm/Core/Src/new_unlisted.c').write_text('int new_input;\n')
        self.check()

    def test_new_checker_source_not_in_manifest(self):
        (self.fixture / 'tools/new_guard.py').write_text('value=1\n')
        self.check()

    def test_new_pc_source_not_in_manifest(self):
        (self.fixture / 'PC/new_unlisted.py').write_text('value=1\n')
        self.check()

    def test_deleted_pc_source(self):
        (self.fixture / 'PC/vehicle_protocol.py').unlink()
        self.check()

    def test_deleted_source(self):
        (self.fixture / '103arm/Core/Src/arm_motor.c').unlink()
        self.check()

    def test_renamed_source(self):
        p = self.fixture / '103arm/Core/Src/arm_motor.c'
        p.rename(p.with_name('renamed_motor.c'))
        self.check()

    def test_changed_source_bytes(self):
        p = self.fixture / '103arm/Core/Src/arm_motor.c'
        p.write_bytes(p.read_bytes() + b'\n/*changed*/\n')
        self.check()

    def test_missing_entire_metadata(self):
        self.mutate_hex('F407_FIRST_INSTALL.hex', lambda b: [b.pop(a) for a in range(0x08008000, 0x08010000)])
        self.check()

    def test_missing_one_metadata_byte(self):
        self.mutate_hex('F407_FIRST_INSTALL.hex', lambda b: b.pop(0x08008001))
        self.check()

    def test_non_ff_metadata(self):
        self.mutate_hex('F407_FIRST_INSTALL.hex', lambda b: b.update({0x08008000: 0}))
        self.check()

    def test_extra_f407_reserved_address(self):
        self.mutate_hex('F407_FIRST_INSTALL.hex', lambda b: b.update({0x08010000: 0xA5}))
        self.check()

    def test_extra_f103_address(self):
        self.mutate_hex('F103_ARM_FIRST_INSTALL.hex', lambda b: b.update({0x0800FC00: 0xA5}))
        self.check()

    def test_boot_hole(self):
        for n in ['F407_BOOT.hex', 'F407_FIRST_INSTALL.hex']:
            self.mutate_hex(n, lambda b: b.pop(0x08000020))
        self.check()

    def test_boot_extra_separate_address(self):
        for n in ['F407_BOOT.hex', 'F407_FIRST_INSTALL.hex']:
            self.mutate_hex(n, lambda b: b.update({0x08007FFF: 0xA5}))
        self.check()

    def test_invalid_boot_vector(self):
        for n in ['F103_ARM_BOOT.hex', 'F103_ARM_FIRST_INSTALL.hex']:
            self.mutate_hex(n, lambda b: b.update({0x08000000 + i: 0 for i in range(4)}))
        self.check()

    def test_manifest_version_differs_from_all_tails(self):
        p = self.fixture / REL / 'BUILD_MANIFEST.json'
        b = json.loads(p.read_text(encoding='utf-8'))
        b['package_version'] += 1
        p.write_text(json.dumps(b), encoding='utf-8')
        self.check()

    def test_each_target_tail_must_match_package(self):
        for name in ['F407', 'F103_IMU', 'F103_ARM']:
            with self.subTest(target=name):
                p = self.fixture / REL / (name + '_OTA.bin')
                old = p.read_bytes()
                changed = old[:-4] + struct.pack('<I', struct.unpack_from('<I', old, len(old)-4)[0] + 1)
                p.write_bytes(changed)
                base = 0x08020000 if name == 'F407' else 0x08002000
                self.mutate_hex(name + '_FIRST_INSTALL.hex', lambda b: b.update(enumerate(changed, base)))
                self.check()
                p.write_bytes(old)
                self.mutate_hex(name + '_FIRST_INSTALL.hex', lambda b: b.update(enumerate(old, base)))

    def test_hex_duplicate_address(self):
        p = self.fixture / REL / 'F407_BOOT.hex'
        lines = p.read_text().splitlines();lines.insert(2, lines[1])
        p.write_text('\n'.join(lines)+'\n');self.check()

    def test_hex_bad_checksum(self):
        p = self.fixture / REL / 'F407_BOOT.hex'
        lines = p.read_text().splitlines();lines[1] = lines[1][:-2] + '00'
        p.write_text('\n'.join(lines)+'\n');self.check()

    def test_hex_missing_eof(self):
        p = self.fixture / REL / 'F407_BOOT.hex'
        p.write_text('\n'.join(p.read_text().splitlines()[:-1])+'\n');self.check()

    def test_hex_record_after_eof(self):
        p = self.fixture / REL / 'F407_BOOT.hex'
        p.write_text(p.read_text()+':00000001FF\n');self.check()

    def test_hex_empty(self):
        (self.fixture / REL / 'F407_BOOT.hex').write_text(':00000001FF\n');self.check()

    def test_hex_truncated_record(self):
        (self.fixture / REL / 'F407_BOOT.hex').write_text(':01\n');self.check()

    def test_app_vector_invalid_even_when_rehashed(self):
        p = self.fixture / REL / 'F103_IMU_OTA.bin'
        changed = bytes(4) + p.read_bytes()[4:];p.write_bytes(changed)
        self.mutate_hex('F103_IMU_FIRST_INSTALL.hex', lambda b:b.update(enumerate(changed,0x08002000)))
        self.check()


if __name__ == '__main__':
    unittest.main(verbosity=2)
