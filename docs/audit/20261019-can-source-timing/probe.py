from pathlib import Path
import sys,unittest,importlib.util
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'PC'))
spec=importlib.util.spec_from_file_location('can_source_probe',str(Path(__file__).with_name('can_source_tests.py')))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromModule(m))
print(f'CAN_SOURCE tests={r.testsRun} failures={len(r.failures)} errors={len(r.errors)}',flush=True)
sys.exit(not r.wasSuccessful())
