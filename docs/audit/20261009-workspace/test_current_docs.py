"""README当前状态回归：只检查文本，不访问串口或修改正式文件。"""
from pathlib import Path
import unittest
from check_records import check_readme_text


ROOT = Path(__file__).resolve().parents[3]


class CurrentDocsTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / 'README.md').read_text(encoding='utf-8')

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


if __name__ == '__main__':
    unittest.main()
