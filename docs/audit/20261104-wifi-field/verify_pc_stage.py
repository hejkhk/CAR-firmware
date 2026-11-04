"""Offline PC ACK/readiness regression against baseline/current/restored modules."""
from pathlib import Path
import sys,zipfile,importlib.util,unittest
root=Path(__file__).resolve().parents[3];audit=Path(__file__).parent;sys.path.insert(0,str(root/'PC'));mode=sys.argv[1]
assert mode in ('BASELINE','MODIFIED','ROLLBACK')
if mode!='MODIFIED':
 if mode=='BASELINE':
  base=audit/'baseline_pc_modules';base.mkdir(exist_ok=True)
  with zipfile.ZipFile(audit/'BASELINE_FILES.zip') as z:
   for name in ('wifi_transport','drive_ui'):(base/(name+'.py')).write_bytes(z.read('PC/'+name+'.py'))
 else:base=audit/'rollback_workspace/PC'
 for name in ('wifi_transport','drive_ui'):
  spec=importlib.util.spec_from_file_location(name,base/(name+'.py'));module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
import test_wifi_route as cases
suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (cases.ImmediateAckTests,cases.WirelessReadyTests))
result=unittest.TextTestRunner(verbosity=1).run(suite)
print('PC_ACK_READY tests='+str(result.testsRun)+' failures='+str(len(result.failures))+' errors='+str(len(result.errors))+' physical_IO=0')
sys.exit(0 if result.wasSuccessful() else 1)
