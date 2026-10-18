import sys,unittest,importlib.util
from pathlib import Path
r=Path(sys.argv[1]).resolve();sys.path.insert(0,str(r/'PC'))
spec=importlib.util.spec_from_file_location('review_tests',Path(__file__).parent/'test_review_pc.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(m));print('PR20_PC_REVIEW tests='+str(r.testsRun)+' failures='+str(len(r.failures))+' errors='+str(len(r.errors)));sys.exit(not r.wasSuccessful())
