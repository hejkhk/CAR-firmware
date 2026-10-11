"""根目录PC迁移回归；只导入/查询帮助，不打开串口或发送命令。"""
from pathlib import Path
import importlib.util
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PCLayoutTests(unittest.TestCase):
    def test_single_current_pc_tree(self):
        self.assertTrue((ROOT / 'PC/run_pc.bat').is_file())
        self.assertTrue((ROOT / 'PC/pc_vqf_module.py').is_file())
        self.assertFalse((ROOT / '103wit/PC/run_pc.bat').exists())
        self.assertFalse((ROOT / 'PC/pc_host.py').exists())

    def test_batch_uses_its_own_directory(self):
        text = (ROOT / 'PC/run_pc.bat').read_text(encoding='utf-8')
        self.assertIn('cd /d "%~dp0"', text)
        self.assertIn('"%VQF_PYTHON%" pc_vqf_module.py', text)
        self.assertNotIn('103wit', text)

    def test_gui_simulation_primes_widgets_before_transactions(self):
        text = (ROOT / 'PC/smoke_arm_gui.py').read_text(encoding='utf-8')
        self.assertLess(text.index('app.update()'), text.index('app.vehicle.connected()'))

    def test_all_pc_python_sources_in_release_snapshot(self):
        spec = importlib.util.spec_from_file_location(
            'layout_release_inputs', ROOT / 'F407Project/Bootloader/release_inputs.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        inputs = module.source_inputs(ROOT)
        expected = {p.relative_to(ROOT).as_posix() for p in (ROOT / 'PC').glob('*.py')}
        actual = {name for name in inputs if name.startswith('PC/')}
        self.assertGreater(len(expected), 10)
        self.assertEqual(actual, expected)
        self.assertFalse(any(name.startswith('103wit/PC/') for name in inputs))

    def test_cli_help_from_different_working_directory(self):
        output = ROOT / 'validation_runs'
        output.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='pc_layout_', dir=output) as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(output.resolve()))
            p = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                                str(ROOT / 'F407Project/vehicle_cli.py'), '--help'],
                               cwd=folder, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn('usage:', p.stdout)

    def test_gui_module_import_from_different_working_directory(self):
        # 只导入模块，不实例化App或创建串口；验证搬迁后同目录导入仍可用。
        code = ('import sys; sys.path.insert(0, sys.argv[1]); '
                'import pc_vqf_module, vehicle_ui, vehicle_protocol, arm_info; '
                'print("PC IMPORT PASS: no App created, no serial opened")')
        p = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', code,
                            str(ROOT / 'PC')], cwd=ROOT / '103arm',
                           capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('PC IMPORT PASS', p.stdout)

    def test_active_documentation_entry(self):
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('PC/requirements.txt', readme)
        self.assertIn('PC/run_pc.bat', readme)
        self.assertNotIn('103wit/PC/run_pc.bat', readme)
        handoff = (ROOT / '交接文档.md').read_text(encoding='utf-8').split('# 历史审查证据')[0]
        self.assertIn('PC\\run_pc.bat', handoff)


if __name__ == '__main__':
    unittest.main()
