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

if __name__=='__main__':unittest.main()
