"""本地链接正反例，不依赖Windows仓库外文件恰好存在。"""
from pathlib import Path
import tempfile
import unittest
from check_links import check_document, local_references, main, RELATED_DOCUMENTS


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

    def test_old_plain_text_pc_entry_rejected(self):
        _, errors = self.write('PC主入口仍为相邻103wit/PC/pc_vqf_module.py。')
        self.assertIn('obsolete PC entry', errors[0])

    def test_current_pc_entry_target_checked(self):
        self.assertTrue(self.write('[PC](pc_vqf_module.py)')[1])
        (self.pc / 'pc_vqf_module.py').write_text('# fixture', encoding='utf-8')
        self.assertEqual(self.write('[PC](pc_vqf_module.py)'), (1, []))

    def test_required_sync_document_in_layout_regression(self):
        self.write('# PC guide')
        for relative in RELATED_DOCUMENTS:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('# fixture', encoding='utf-8')
        sync = self.root / 'F407Project/IMU联动与同步验收-20261003.md'
        sync.write_text('PC主入口103wit/PC/pc_vqf_module.py', encoding='utf-8')
        self.assertEqual(main(['--root', str(self.root)]), 1)
        (self.pc / 'pc_vqf_module.py').write_text('# fixture', encoding='utf-8')
        sync.write_text('[当前PC](../PC/pc_vqf_module.py)', encoding='utf-8')
        self.assertEqual(main(['--root', str(self.root)]), 0)

    def test_missing_related_document_rejected(self):
        self.write('# PC guide')
        self.assertEqual(main(['--root', str(self.root)]), 1)

    def module_check(self, text):
        module = self.root / '103wit/README_模块使用.md'
        module.parent.mkdir(exist_ok=True)
        module.write_text(text, encoding='utf-8')
        return check_document(self.root, module)

    def test_module_inline_launcher_rejected(self):
        count, errors = self.module_check('双击 `PC/run_pc.bat`。')
        self.assertEqual(count, 1)
        self.assertIn('not root PC entry', errors[0])

    def test_module_inline_directory_rejected(self):
        _, errors = self.module_check('在 `PC` 目录执行程序。')
        self.assertIn('not root PC entry', errors[0])

    def test_module_correct_inline_entries(self):
        (self.pc / 'run_pc.bat').write_text('@echo off', encoding='utf-8')
        self.assertEqual(self.module_check('双击 `../PC/run_pc.bat`，或在 `../PC` 目录执行 `python pc_vqf_module.py`。'), (2, []))

    def test_module_windows_relative_entries(self):
        (self.pc / 'run_pc.bat').write_text('@echo off', encoding='utf-8')
        self.assertEqual(self.module_check(r'双击 `..\PC\run_pc.bat`，或在 `..\PC` 目录执行程序。'), (2, []))

    def test_old_existing_module_pc_decoy_rejected(self):
        decoy = self.root / '103wit/PC'
        decoy.mkdir(parents=True)
        (decoy / 'run_pc.bat').write_text('old fixture', encoding='utf-8')
        count, errors = self.module_check('`PC/run_pc.bat` 与 `PC`。')
        self.assertEqual(count, 2)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all('not root PC entry' in e for e in errors))

    def test_missing_root_launcher_rejected(self):
        _, errors = self.module_check('双击 `../PC/run_pc.bat`。')
        self.assertIn('missing target', errors[0])

    def test_required_module_guide_in_layout_regression(self):
        self.write('# PC guide')
        for relative in RELATED_DOCUMENTS:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('# fixture', encoding='utf-8')
        self.assertIn('103wit/README_模块使用.md', RELATED_DOCUMENTS)
        self.module_check('`PC/run_pc.bat`，在 `PC` 目录启动。')
        self.assertEqual(main(['--root', str(self.root)]), 1)
        (self.pc / 'run_pc.bat').write_text('@echo off', encoding='utf-8')
        self.module_check('`../PC/run_pc.bat`，在 `../PC` 目录启动。')
        self.assertEqual(main(['--root', str(self.root)]), 0)


class PortableLinkTests(unittest.TestCase):
    setUp = MovedLinkTests.setUp
    write = MovedLinkTests.write

    def test_windows_absolute_pcb_link_rejected_even_if_local_file_exists(self):
        _,errors=self.write('[pcb](C:/Users/Administrator/Desktop/407/103-1-PCB.json)')
        self.assertTrue(any('absolute local link' in e for e in errors),errors)


if __name__ == '__main__':
    unittest.main()
