"""Reopen live fixes, original backups and the four deliverables; no hardware IO."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import zipfile

A = Path(__file__).resolve().parent
ROOT = A.parents[2]
def require(value, message):
    if not value:raise RuntimeError(message)
report = json.loads((A/'MODIFIED_FILE.json').read_text(encoding='utf-8'))
require(len(report['files'])==38 and len(report['findings'])==5, 'repair counts')
for row in report['files']:
    require(hashlib.sha256((ROOT/row['path']).read_bytes()).hexdigest()==row['after_sha256'], 'modified file drift: '+row['path'])
with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
    hashes=json.loads((A/'BASELINE_HASHES.json').read_text(encoding='utf-8'))
    require(set(z.namelist())==set(hashes) and len(hashes)==33, 'original set')
    for name,sha in hashes.items():require(hashlib.sha256(z.read(name)).hexdigest()==sha, 'original SHA '+name)
require(hashlib.sha256((ROOT/report['user_keil']['path']).read_bytes()).hexdigest()==report['user_keil']['preserved_sha256'], 'user Keil drift')
sys.path.insert(0,str(ROOT/'F407Project/Bootloader'))
from release_inputs import source_inputs
build=json.loads((ROOT/'F407Project/Bootloader/release/BUILD_MANIFEST.json').read_text(encoding='utf-8'))
current=source_inputs(ROOT)
require(set(current)==set(build['source_sha256']), 'active source set differs')
diffs={p for p,h in current.items() if h!=build['source_sha256'][p]}
require(diffs=={report['user_keil']['path']}, 'unexpected source drift '+str(diffs))
reg=json.loads((A/'REGRESSIONS.json').read_text(encoding='utf-8'))
require(len(reg)==19 and all(x['exit']==0 for x in reg), 'final regressions')
arm=json.loads((A/'ARM_MODIFIED.json').read_text(encoding='utf-8'))
require(sum(x['assertions'] for x in arm)==357 and all(x['result']==0 and x['returned'] for x in arm), 'ARM checks')
rollback=json.loads((A/'ROLLBACK_RESULTS.json').read_text(encoding='utf-8'))
require(len(rollback)==3 and all(x['exit']==0 for x in rollback), 'rollback tests')
for name in ['MODIFIED_FILE.json','DIFF_FILE.patch','VERIFICATION.txt','ROLLBACK.sh']:
    data=(A/name).read_bytes();require(bool(data),'empty '+name)
    print('REOPENED',name,'BYTES',len(data),'SHA256',hashlib.sha256(data).hexdigest())
require((A/'ROLLBACK.sh').read_bytes().startswith(b'#!/usr/bin/env bash\n'),'rollback header')
p=subprocess.run(['git','apply','--check','--unidiff-zero','--reverse',str(A/'DIFF_FILE.patch')],cwd=ROOT,capture_output=True,text=True)
require(p.returncode==0,'patch reverse check: '+p.stdout+p.stderr)
print('REPAIR_CHECK_PASS findings=5 files=38 regressions=19/19 ARM_checks=357 user_keil_preserved=1 active_source_exception=known_Keil_only hardware_IO=0')
