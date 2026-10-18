from pathlib import Path
import importlib.util,sys,unittest
w=Path(__file__).resolve().parent;root=Path(sys.argv[1]);sys.path.insert(0,str(root/'PC'))
spec=importlib.util.spec_from_file_location('ota_seq_test',w/'test_ota_sequence_fixture.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(m));print(f'OTA_SEQUENCE tests={r.testsRun} failures={len(r.failures)} errors={len(r.errors)} physical_IO=0');sys.exit(not r.wasSuccessful())
