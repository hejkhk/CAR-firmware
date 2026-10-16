"""Document guards: disposable root-local copies, ordinary and optimized modes."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
AUDIT = Path("docs/audit/20261011-web-handoff")


class HandoffTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / "validation_runs/web_handoff_tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.temp.name)
        files = [Path("README.md"), Path("交接文档.md"), Path("修改.md"),
                 Path("docs/网页上位机制作交接.md")]
        files += list(p.relative_to(ROOT) for p in (ROOT / "PC").rglob("*.py"))
        files += list(p.relative_to(ROOT) for p in (ROOT / AUDIT).glob("*.*"))
        doc = (ROOT / "docs/网页上位机制作交接.md").read_text(encoding="utf-8")
        for link in re.findall(r"\]\(([^)]+)\)", re.sub(r"```[\s\S]*?```", "", doc)):
            if ":" not in link:
                files.append((ROOT / "docs" / link).resolve().relative_to(ROOT))
        for file in set(files):
            target = self.root / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / file, target)

    def tearDown(self):
        self.temp.cleanup()

    def run_check(self, expected):
        for optimize in ([], ["-OO"]):
            with self.subTest(optimize=optimize):
                cmd = [sys.executable, "-B", "-X", "utf8", *optimize,
                       str(ROOT / AUDIT / "check_handoff.py"), "--root", str(self.root)]
                p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
                if expected:
                    self.assertNotIn("CHECK PASS", p.stdout)

    def change_document(self, old, new):
        p = self.root / "docs/网页上位机制作交接.md"
        b = p.read_bytes()
        self.assertIn(old.encode(), b)
        p.write_bytes(b.replace(old.encode(), new.encode(), 1))

    def test_valid(self):
        self.run_check(0)

    def test_added_source_detected(self):
        (self.root / "PC/new_codec.py").write_text("# unexpected source\n", encoding="utf-8")
        self.run_check(1)

    def test_modified_source_detected(self):
        p = self.root / "PC/vehicle_protocol.py"
        p.write_bytes(p.read_bytes() + b"\n# drift\n")
        self.run_check(1)

    def test_broken_link_detected(self):
        self.change_document("(../PC/vehicle_session.py)", "(../PC/missing.py)")
        self.run_check(1)

    def test_wrong_motor_length_detected(self):
        self.change_document("| 0x31 | 系统参数 | 41 |", "| 0x31 | 系统参数 | 40 |")
        self.run_check(1)

    def test_wrong_golden_crc_detected(self):
        p = self.root / AUDIT / "GOLDEN_VECTORS.json"
        v = json.loads(p.read_text(encoding="utf-8"))
        v["vectors"][0]["frame_hex"] += " 00"
        p.write_text(json.dumps(v), encoding="utf-8")
        self.run_check(1)

    def test_missing_controller_boundary_detected(self):
        self.change_document("不是当前Python服务已有功能", "当前服务能力")
        self.run_check(1)

    def test_history_byte_drift_detected(self):
        p = self.root / "交接文档.md"
        p.write_bytes(p.read_bytes() + b"\nmodified history\n")
        self.run_check(1)


class RecursiveHandoffTests(unittest.TestCase):
    setUp = HandoffTests.setUp
    tearDown = HandoffTests.tearDown
    run_check = HandoffTests.run_check

    def test_nested_source_detected(self):
        for directory in ('bridge','core'):
            p=self.root/'PC'/directory/'new_source.py';p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text('# new module',encoding='utf8')
            self.run_check(1);p.unlink()

    def test_generated_directories_excluded(self):
        for directory in ('__pycache__','.venv','node_modules','dist','build'):
            p=self.root/'PC'/directory/'generated.py';p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text('# excluded generated file',encoding='utf8')
        self.run_check(0)


if __name__ == "__main__":
    unittest.main()
