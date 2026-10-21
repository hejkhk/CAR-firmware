"""Run real PC odometry capability route cases against an explicit source root; no hardware IO."""
from pathlib import Path
import argparse,importlib.util,json,subprocess,sys,unittest
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();a.out.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(r/'PC'))
source=Path(__file__).resolve().parents[1]/'PC/test_odometry_capabilities.py'
spec=importlib.util.spec_from_file_location('recovery_fixture',source);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
with (a.out/'DETAILS.log').open('w',encoding='utf8') as log:
 result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(mod.CapabilityRouteTests))
line=f'ODOMETRY_CAPABILITY_ROUTE cases={result.testsRun} failures={len(result.failures)} errors={len(result.errors)} physical_IO=0'
(a.out/'RESULT.json').write_text(json.dumps(dict(root=str(r),cases=result.testsRun,failures=len(result.failures),errors=len(result.errors),physical_IO=0),indent=2),encoding='utf8');print(line)
sys.exit(0 if result.wasSuccessful() else 1)
