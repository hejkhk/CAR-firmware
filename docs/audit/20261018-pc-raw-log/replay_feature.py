import importlib.util, pathlib, sys, unittest
w=pathlib.Path(__file__).resolve().parent
root=pathlib.Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'PC'))
# 新测试工具复用于旧版本：只加载新日志模型，App/协议仍严格从被测root导入。
if not (root/'PC/raw_traffic.py').exists():
 spec=importlib.util.spec_from_file_location('raw_traffic',w/'raw_traffic_fixture.py');mod=importlib.util.module_from_spec(spec);sys.modules['raw_traffic']=mod;spec.loader.exec_module(mod)
spec=importlib.util.spec_from_file_location('test_raw_traffic',w/'test_raw_traffic_fixture.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(mod))
print(f'RAW_TRAFFIC tests={r.testsRun} failures={len(r.failures)} errors={len(r.errors)} physical_IO=0')
sys.exit(not r.wasSuccessful())
