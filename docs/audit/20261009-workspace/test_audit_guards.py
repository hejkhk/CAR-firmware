"""审计负例在独立副本运行；不改封存原件，不操作设备。"""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
AUDIT = Path('docs/audit/20261009-workspace')
MODES = (('normal', [], None), ('-O', ['-O'], None),
         ('-OO', ['-OO'], None), ('env', [], '1'))


class AuditGuardTests(unittest.TestCase):
    def setUp(self):
        output = ROOT / 'validation_runs'
        output.mkdir(exist_ok=True)
        # 系统临时目录显式限制在当前工作区，退出测试后只清理本测试副本。
        self.temp = tempfile.TemporaryDirectory(prefix='audit_guard_', dir=output)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.assertTrue(self.root.is_relative_to(output.resolve()))
        shutil.copytree(ROOT / AUDIT, self.root / AUDIT,
                        ignore=shutil.ignore_patterns('__pycache__'))
        for rel in ('.gitignore', 'README.md', '交接文档.md', '修改.md',
                    '103wit/PC/pc_vqf_module.py'):
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, target)

    def run_checker(self, valid):
        for name, flags, optimize in MODES:
            with self.subTest(mode=name):
                env = os.environ.copy()
                env.pop('PYTHONOPTIMIZE', None)
                if optimize is not None:
                    env['PYTHONOPTIMIZE'] = optimize
                result = subprocess.run(
                    [sys.executable, '-B', '-X', 'utf8', *flags,
                     str(AUDIT / 'check_records.py')], cwd=self.root, env=env,
                    capture_output=True, text=True, encoding='utf-8')
                output = result.stdout + result.stderr
                if valid:
                    self.assertEqual(result.returncode, 0, output)
                    self.assertIn('RECORD CHECK PASS:', output)
                else:
                    self.assertNotEqual(result.returncode, 0, output)
                    self.assertNotIn('RECORD CHECK PASS:', output)

    def edit_json(self, name, mutate):
        path = self.root / AUDIT / name
        record = json.loads(path.read_text(encoding='utf-8'))
        mutate(record)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')

    def test_valid_in_all_modes(self):
        self.run_checker(True)

    def test_reject_wrong_size(self):
        self.edit_json('manifest.json', lambda x: x['files'][0].update(bytes=0))
        self.run_checker(False)

    def test_reject_wrong_hash(self):
        self.edit_json('manifest.json', lambda x: x['files'][0].update(sha256='0' * 64))
        self.run_checker(False)

    def test_reject_escaped_manifest_path(self):
        self.edit_json('manifest.json', lambda x: x['files'][0].update(path='../../../README.md'))
        self.run_checker(False)

    def test_reject_failure_even_with_updated_hash(self):
        # 重算清单后仍应拒绝语义失败，不能只依赖文件hash。
        name = 'migration/MODIFIED.json'
        self.edit_json(name, lambda x: x.update(exit=1))
        payload = (self.root / AUDIT / name).read_bytes()
        def update_manifest(record):
            entry = next(x for x in record['files'] if x['path'] == name)
            entry.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        self.edit_json('manifest.json', update_manifest)
        self.run_checker(False)

    def test_reject_stale_readme(self):
        path = self.root / 'README.md'
        path.write_text(path.read_text(encoding='utf-8').replace('COM8', 'UNKNOWN'), encoding='utf-8')
        self.run_checker(False)

    def test_reject_stale_handoff(self):
        path = self.root / '交接文档.md'
        text = path.read_text(encoding='utf-8').replace(
            "$R = 'C:\\Users\\Administrator\\Desktop\\407'",
            "$R = 'C:\\Users\\Administrator\\Documents\\ChatGPT\\CAR\\CAR-firmware'")
        path.write_text(text, encoding='utf-8')
        self.run_checker(False)

    def test_reject_e4_hash(self):
        self.edit_json('e4/manifest.json', lambda x: x.update(sha256='0' * 64))
        self.run_checker(False)

    def test_reject_patch_hash(self):
        self.edit_json('historical_patch.json', lambda x: x.update(sha256='0' * 64))
        self.run_checker(False)

    def test_generated_outputs_ignored_but_published_evidence_visible(self):
        # 单独初始化fixture，排除本机.git/info/exclude和全局忽略的干扰。
        gitroot = self.root / 'ignore_fixture'
        gitroot.mkdir()
        shutil.copyfile(self.root / '.gitignore', gitroot / '.gitignore')
        excludes = self.root / 'empty_global_excludes'
        excludes.write_bytes(b'')
        exclude_option = 'core.excludesFile=' + str(excludes)
        subprocess.run(['git', 'init', '--quiet', str(gitroot)], check=True,
                       capture_output=True)
        generated = ['validation_runs/current/results.json',
                     'validation_runs/current/node_boundaries/harness.c',
                     'validation_runs/current/scanner/results.json',
                     'validation_runs/current/link_boundaries/harness.c']
        for rel in generated:
            path = gitroot / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}', encoding='utf-8')
        command = ['git', '-c', exclude_option, '-C', str(gitroot),
                   'check-ignore', '--no-index', '-z', '--stdin']
        # NUL字节协议避免Windows文本管道将LF变为CRLF、把CR当成路径字符。
        result = subprocess.run(command, input=('\0'.join(generated) + '\0').encode(),
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().rstrip('\0').split('\0'), generated)
        public = str(AUDIT / 'pr5_optimized_review_results.json').replace('\\', '/')
        result = subprocess.run(command, input=(public + '\0').encode(), capture_output=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        result = subprocess.run(['git', '-c', exclude_option, '-C', str(gitroot),
                                 'status', '--porcelain', '--untracked-files=all'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('validation_runs', result.stdout)


if __name__ == '__main__':
    unittest.main()
