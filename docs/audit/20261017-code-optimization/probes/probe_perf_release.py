import sys,subprocess,json,time,statistics,random,binascii,hashlib
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/code_optimization_20261017';D=O/'baseline';sys.path.insert(0,str(D/'PC'))
from pc_vqf_module import crc16_ccitt
rng=random.Random(20261017);inputs=[b'',b'123456789',bytes(range(256))]+[rng.randbytes(n) for n in range(257) for _ in range(5)]
for b in inputs:
 if crc16_ccitt(b)!=binascii.crc_hqx(b,0xffff):raise RuntimeError('CRC differs')
input_data=bytes(range(256));bench={}
for name,fn in [('production_python',crc16_ccitt),('stdlib_crc_hqx',lambda b:binascii.crc_hqx(b,0xffff))]:
 runs=[]
 for _ in range(3):
  t=time.perf_counter()
  for i in range(3000):fn(input_data)
  runs.append(time.perf_counter()-t)
 bench[name]={'calls_per_run':3000,'bytes_per_call':256,'run_seconds':runs,'median_us_per_call':statistics.median(runs)*1000000/3000}
d={'equivalence_vectors':len(inputs),'classic_check':hex(crc16_ccitt(b'123456789')),'bench':bench,'speedup_this_host':bench['production_python']['median_us_per_call']/bench['stdlib_crc_hqx']['median_us_per_call'],'note':'microbenchmark only; not measured end-to-end UI/USB latency improvement; production files unchanged'}
(O/'CRC_BENCHMARK.json').write_text(json.dumps(d,indent=2),encoding='utf8');print(json.dumps(d,indent=2))
# Exercise the real publisher under optimization too; added C is fixture-only and always removed.
probe=D/'103arm/Core/Src/audit_unlisted_source.c';probe.write_text('/* fixture-only unlisted source */\n',encoding='utf8');rows=[]
try:
 for mode,flags in [('normal',[]),('optimized',['-OO'])]:
  cmd=[sys.executable,'-B',*flags,'-X','utf8',str(D/'tools/publish_firmware.py'),'--root',str(D)];p=subprocess.run(cmd,cwd=D,capture_output=True)
  rows.append({'mode':mode,'argv':cmd,'exit':p.returncode,'stdout':p.stdout.decode('utf8',errors='replace'),'stderr':p.stderr.decode('utf8',errors='replace')})
finally:probe.unlink()
(O/'PUBLISHER_PROBE.json').write_text(json.dumps(rows,indent=2),encoding='utf8');print(json.dumps(rows,indent=2))
if not(rows[0]['exit']!=0 and rows[1]['exit']==0):raise RuntimeError('publisher probe differs')
print('CRC_EQUIVALENCE_PASS vectors='+str(len(inputs))+'; PUBLISHER_GUARD_REPRO normal_reject=1 optimized_accept=1')
