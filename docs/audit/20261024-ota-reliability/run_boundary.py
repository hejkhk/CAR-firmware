from pathlib import Path
import sys,importlib.util,unittest
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'PC'))
source=Path(__file__).resolve().parents[3]/'PC/test_ota_fault_isolation.py'
spec=importlib.util.spec_from_file_location('fault_boundary',source)
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
suite=unittest.TestSuite()
for name in (('PollFaultTests','ReconnectAttemptTests') if '--baseline-eight' in sys.argv else
             ('PollFaultTests','ReconnectAttemptTests','SessionAbortTests','RealDispatchIsolationTests','ExtraUsbRaces')):
 suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(getattr(mod,name)))
result=unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
