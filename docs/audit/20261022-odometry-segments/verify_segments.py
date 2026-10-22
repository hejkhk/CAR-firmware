from pathlib import Path
import argparse,sys,unittest,importlib.util
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args()
sys.path.insert(0,str(a.root.resolve()/'PC'))
test=Path(__file__).resolve().parents[3]/'PC/test_odometry_segments.py'
s=importlib.util.spec_from_file_location('segment_regression',test);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(m));sys.exit(not r.wasSuccessful())
