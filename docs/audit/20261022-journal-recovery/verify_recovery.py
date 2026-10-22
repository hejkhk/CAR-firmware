import sys,unittest,importlib.util
from pathlib import Path
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'PC'))
spec=importlib.util.spec_from_file_location('journal_regression',Path(__file__).resolve().parents[3]/'PC/test_journal_recovery.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(m));sys.exit(not r.wasSuccessful())
