from pathlib import Path
import sys,importlib.util,unittest
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'PC'))
here=Path(__file__).resolve().parent
suite=unittest.TestSuite()
for name in (('test_upgrade_status_lifecycle',) if '--lifecycle-only' in sys.argv else ('test_upgrade_status_lifecycle','test_firmware_usb_reconnect')):
 spec=importlib.util.spec_from_file_location(name,here.parents[2]/'PC'/(name+'.py'));mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(mod))
r=unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if r.wasSuccessful() else 1)
