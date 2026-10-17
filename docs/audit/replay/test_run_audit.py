"""审计执行器的超时证据测试，不接串口。"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('run_audit',Path(__file__).with_name('run_audit.py'))
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)

class ReplayTests(unittest.TestCase):
    def test_timeout_retains_argv_partial_bytes_and_exit(self):
        with tempfile.TemporaryDirectory(dir=audit.ROOT/'validation_runs') as tmp:
            logs=[];out=Path(tmp);argv=[sys.executable,'child.py']
            exc=subprocess.TimeoutExpired(argv,180,output=b'partial stdout',stderr=b'partial stderr')
            with patch.object(audit.subprocess,'run',side_effect=exc):
                row=audit.run_command('timeout',argv,out,os.environ,logs)
            saved=json.loads((out/'RESULTS.json').read_text('utf8'))[0]
            self.assertEqual(saved,row);self.assertEqual(row['argv'],argv)
            self.assertEqual((row['exit_status'],row['timed_out'],row['timeout_seconds']),(124,True,180))
            self.assertEqual((row['stdout'],row['stderr']),('partial stdout','partial stderr'))

    def test_real_timeout_has_persisted_partial_output(self):
        with tempfile.TemporaryDirectory(dir=audit.ROOT/'validation_runs') as tmp:
            row=audit.run_command('real_timeout',[sys.executable,'-u','-c',
                'import time;print("before timeout",flush=True);time.sleep(30)'],Path(tmp),os.environ,[],timeout=.5)
            self.assertEqual(row['exit_status'],124);self.assertIn('before timeout',row['stdout'])
            self.assertTrue((Path(tmp)/'RESULTS.json').is_file())

    def test_spawn_failure_is_not_pass(self):
        with tempfile.TemporaryDirectory(dir=audit.ROOT/'validation_runs') as tmp:
            with patch.object(audit.subprocess,'run',side_effect=OSError('fixture missing executable')):
                row=audit.run_command('missing',['MISSING_EXECUTABLE'],Path(tmp),os.environ,[])
            self.assertEqual(row['exit_status'],127)

class ReplayOutputPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=audit.ROOT/'validation_runs')
        self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name)
        self.root=self.base/'checkout';self.root.mkdir()
        self.external=self.base/'outside_checkout';self.external.mkdir()
        self.patch=patch.object(audit,'ROOT',self.root);self.patch.start();self.addCleanup(self.patch.stop)

    def junction(self, link, target):
        import contextlib
        @contextlib.contextmanager
        def fixture():
            if os.name!='nt':self.skipTest('Windows junction integration')
            cp=subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],capture_output=True)
            self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
            try:yield link
            finally:os.rmdir(link)  # 只移除已知junction自身，不递归操作目标。
        return fixture()

    def rejected(self, out):
        before=sorted(p.relative_to(self.external).as_posix() for p in self.external.rglob('*'))
        with self.assertRaisesRegex(ValueError,'reparse point'):audit.prepare_output(out)
        self.assertEqual(before,sorted(p.relative_to(self.external).as_posix() for p in self.external.rglob('*')))

    def test_validation_parent_junction_rejected_before_any_write(self):
        with self.junction(self.root/'validation_runs',self.external) as link:self.rejected(link/'case')

    def test_nested_output_parent_junction_rejected(self):
        v=self.root/'validation_runs';v.mkdir()
        with self.junction(v/'alias',self.external) as link:self.rejected(link/'case')

    def test_output_itself_junction_rejected(self):
        v=self.root/'validation_runs';v.mkdir()
        with self.junction(v/'case',self.external) as link:self.rejected(link)

    def test_root_junction_preserved_and_rejected(self):
        with self.junction(self.base/'alias_root',self.root) as link:
            with patch.object(audit,'ROOT',link):self.rejected(link/'validation_runs/case')
        self.assertFalse((self.root/'validation_runs').exists())

    def test_relative_output_parent_cannot_hide_junction(self):
        with self.junction(self.root/'validation_runs',self.external) as link:
            relative=link.relative_to(Path.cwd())/'case';self.rejected(relative)

    def test_dot_dot_cannot_erase_alias_before_check(self):
        v=self.root/'validation_runs';v.mkdir()
        with self.junction(v/'alias',self.external) as link:self.rejected(link/'..'/'case')

    def test_normal_new_nested_output_allowed(self):
        out=self.root/'validation_runs/deep/case'
        self.assertEqual(audit.prepare_output(out),out.resolve());self.assertTrue(out.is_dir())

    def test_existing_outside_and_bare_parent_rejected(self):
        parent=self.root/'validation_runs';parent.mkdir();existing=parent/'case';existing.mkdir()
        for out in (existing,self.external/'case',parent):
            with self.assertRaisesRegex(ValueError,'fresh path'):audit.prepare_output(out)
        self.assertFalse((self.external/'case').exists())

    def test_main_rejects_before_unpack_or_subprocess(self):
        with self.junction(self.root/'validation_runs',self.external) as link:
            argv=['run_audit.py','--round','20261011','--out',str(link/'case'),'--skip-browser']
            with patch.object(sys,'argv',argv),patch.object(audit,'unpack') as unpack,patch.object(audit,'run_command') as run:
                with self.assertRaisesRegex(ValueError,'reparse point'):audit.main()
            unpack.assert_not_called();run.assert_not_called();self.assertEqual(list(self.external.iterdir()),[])

    def test_real_cli_preserves_default_root_junction(self):
        import shutil
        script=self.root/'docs/audit/replay/run_audit.py';script.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).with_name('run_audit.py'),script)
        with self.junction(self.base/'alias_root',self.root) as link:
            cp=subprocess.run([sys.executable,'-B','-X','utf8',str(link/'docs/audit/replay/run_audit.py'),
                               '--round','20261011','--out',str(link/'validation_runs/case'),'--skip-browser'],capture_output=True,text=True)
            self.assertEqual(cp.returncode,1);self.assertIn('reparse point',cp.stderr)
        self.assertFalse((self.root/'validation_runs').exists())


if __name__=='__main__':unittest.main()
