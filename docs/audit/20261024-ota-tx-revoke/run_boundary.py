from pathlib import Path
import sys,unittest,importlib.util
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'PC'))
source=Path(__file__).resolve().parents[3]/'PC/test_ota_tx_revocation.py'
spec=importlib.util.spec_from_file_location('ota_revoke_boundary',source);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
cls=mod.OtaTxRevocationTests
names=('test_queued_activation_is_removed_before_usb_write','test_taken_activation_is_cancelled_before_first_write','test_partial_activation_finishes_frame_but_stays_unknown','test_non_ota_config_write_is_preserved')
suite=unittest.TestSuite(cls(n) for n in names) if '--baseline-four' in sys.argv else unittest.defaultTestLoader.loadTestsFromTestCase(cls)
result=unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
