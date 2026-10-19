from pathlib import Path
import contextlib,hashlib,importlib.util,io,json,sys,unittest
A=Path(__file__).resolve().parent;ROOT=A.parents[2]
def main(label):
 w=ROOT/'validation_runs/pc_mode_refresh_20261019'
 targets={'BASELINE':w/'baseline','MODIFIED':ROOT,'ROLLBACK':w/'rollback_fixture'}
 root=targets[label];sys.path.insert(0,str(root/'PC'))
 spec=importlib.util.spec_from_file_location('mode_probe',(A/'test_mode_refresh_fixture.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (m.ModeOrderingTests,m.LatestTrafficTests))
 stream=io.StringIO();result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
 (A/(label+'_PROBE.log')).write_text(stream.getvalue(),encoding='utf-8')
 got=(result.testsRun,len(result.failures),len(result.errors));expected=(5,0,0) if label=='MODIFIED' else (5,1,2)
 if got!=expected:raise RuntimeError('unexpected probe result '+str(got))
 manifest=json.loads((A/'MODIFIED_FILE.json').read_text(encoding='utf-8'))
 if label=='ROLLBACK':
  for n,h in manifest['original_hashes'].items():
   if hashlib.sha256((root/n).read_bytes()).hexdigest()!=h:raise RuntimeError('rollback original drift')
  if (root/'PC/test_mode_refresh.py').exists():raise RuntimeError('new test not removed')
 if label=='MODIFIED':
  for x in manifest['files']:
   if hashlib.sha256((root/x['path']).read_bytes()).hexdigest()!=x['after_sha256']:raise RuntimeError('active modified drift')
 child_exit=0 if result.wasSuccessful() else 1
 print(f'{label} tests={got[0]} failures={got[1]} errors={got[2]} unittest_result={child_exit} verified=1')
if __name__=='__main__':main(sys.argv[1])
