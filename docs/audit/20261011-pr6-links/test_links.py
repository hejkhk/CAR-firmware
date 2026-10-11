"""本地链接正反例，不依赖Windows仓库外文件恰好存在。"""
from pathlib import Path
import tempfile
import unittest
from check_links import check_document, local_references, main


class MovedLinkTests(unittest.TestCase):
    def setUp(self):
        out = Path(__file__).resolve().parents[3] / 'validation_runs'
        out.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='pc_doc_links_', dir=out)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pc = self.root / 'PC'
        self.pc.mkdir()
        self.document = self.pc / 'guide.md'
        self.target = self.root / 'F407Project/Bootloader/README-OTA-20261003.md'
        self.target.parent.mkdir(parents=True)
        self.target.write_text('guide', encoding='utf-8')

    def write(self, text):
        self.document.write_text(text, encoding='utf-8')
        return check_document(self.root, self.document)

    def test_fixed_relative_link(self):
        self.assertEqual(self.write('[boot](../F407Project/Bootloader/README-OTA-20261003.md)'), (1, []))

    def test_old_inline_path_rejected(self):
        count, errors = self.write('`../../F407Project/Bootloader/README-OTA-20261003.md`')
        self.assertEqual(count, 1)
        self.assertIn('outside repository', errors[0])

    def test_old_markdown_path_rejected(self):
        _, errors = self.write('[boot](../../F407Project/Bootloader/README-OTA-20261003.md)')
        self.assertIn('outside repository', errors[0])

    def test_missing_target_rejected(self):
        _, errors = self.write('[x](missing.md)')
        self.assertIn('missing target', errors[0])

    def test_fragment_and_percent_encoded_path(self):
        (self.pc / '中文说明.md').write_text('ok', encoding='utf-8')
        self.assertEqual(self.write('[x](%E4%B8%AD%E6%96%87%E8%AF%B4%E6%98%8E.md#heading)'), (1, []))

    def test_remote_links_and_code_examples_ignored(self):
        self.assertEqual(list(local_references('[x](https://example.com/a.md) [x](#heading)\n```text\n`missing.md`\n```')), [])

    def test_cli_empty_scope_rejected(self):
        # 空PC不能冒充迁移文档都通过。
        empty = self.root / 'empty'
        empty.mkdir()
        self.assertEqual(main(['--root', str(empty)]), 1)


if __name__ == '__main__':
    unittest.main()
