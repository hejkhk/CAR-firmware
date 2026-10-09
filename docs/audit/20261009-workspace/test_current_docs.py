"""README当前状态回归：只检查文本，不访问串口或修改正式文件。"""
from pathlib import Path
import unittest
from check_records import check_readme_text, check_handoff_text, check_e4_records


ROOT = Path(__file__).resolve().parents[3]


class CurrentDocsTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.handoff = (ROOT / '交接文档.md').read_text(encoding='utf-8')

    def test_current_readme(self):
        check_readme_text(self.text)

    def test_reject_stale_merge_claim(self):
        stale = self.text.replace('## 8. 已知问题与当前验证状态',
                                 '## 8. 已知问题与当前验证状态\n'
                                 '源码与三目标包在独立分支，等待用户批准后合并')
        with self.assertRaises(AssertionError):
            check_readme_text(stale)

    def test_reject_stale_hardware_claim(self):
        stale = self.text.replace('## 8. 已知问题与当前验证状态',
                                 '## 8. 已知问题与当前验证状态\n本轮无烧录/串口实测')
        with self.assertRaises(AssertionError):
            check_readme_text(stale)

    def test_require_deployment_evidence(self):
        with self.assertRaises(AssertionError):
            check_readme_text(self.text.replace('COM8', 'UNKNOWN'))

    def test_require_remaining_acceptance(self):
        with self.assertRaises(AssertionError):
            check_readme_text(self.text.replace('仍待验收', '已验收'))


    def test_current_handoff(self):
        check_handoff_text(self.handoff)

    def test_reject_old_executable_roots(self):
        stale = self.handoff.replace("$R = 'C:\\Users\\Administrator\\Desktop\\407'",
                                     "$R = 'C:\\Users\\Administrator\\Documents\\ChatGPT\\CAR\\CAR-firmware'")
        with self.assertRaises(AssertionError):
            check_handoff_text(stale)

    def test_reject_outputs_outside_workspace(self):
        with self.assertRaises(AssertionError):
            check_handoff_text(self.handoff.replace('--out validation_runs/current', '--out ../old/recheck'))

    def test_reject_stale_arm_guard(self):
        stale = self.handoff.replace('## 生成后必检', '本文复核中 ARM 检查实际退出 1\n## 生成后必检', 1)
        with self.assertRaises(AssertionError):
            check_handoff_text(stale)

    def test_reject_repeat_first_flash_all(self):
        stale = self.handoff.replace('两个F103待硬件齐备', '首烧三个目标')
        with self.assertRaises(AssertionError):
            check_handoff_text(stale)

    def test_require_current_pc_count(self):
        with self.assertRaises(AssertionError):
            check_handoff_text(self.handoff.replace('PC122项', 'PC96项'))

    def test_published_e4_matches_production_builder(self):
        check_e4_records(Path(__file__).resolve().parent, ROOT)


if __name__ == '__main__':
    unittest.main()
