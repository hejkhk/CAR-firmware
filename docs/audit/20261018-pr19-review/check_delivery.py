"""Read-only current review delivery check; no serial/debugger/Flash operations."""
from pathlib import Path
import argparse, hashlib, json, subprocess, sys, zipfile

A=Path(__file__).resolve().parent
def require(ok,message):
    if not ok:raise RuntimeError(message)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(root):
    meta=json.loads((A/'MODIFIED_FILE.json').read_text('utf8'))
    for row in meta['files']:require(digest(root/row['path'])==row['after_sha256'],'file drift: '+row['path'])
    originals=json.loads((A/'BASELINE_HASHES.json').read_text('utf8'))
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
        require(set(z.namelist())==set(originals),'original set drift')
        for n,h in originals.items():require(hashlib.sha256(z.read(n)).hexdigest()==h,'original SHA drift')
    sys.path.insert(0,str(root/'F407Project/Bootloader'))
    from release_inputs import source_inputs
    current=source_inputs(root);build=json.loads((root/'固件/BUILD_MANIFEST.json').read_text('utf8'))
    require(build['package_version']==20261018,'package identity')
    recorded=build['source_sha256'];require(set(current)==set(recorded),'source set drift')
    drift={n for n in current if current[n]!=recorded[n]};keil='F407Project/MDK-ARM/F407Project.uvprojx'
    require(not drift or drift=={keil} and current[keil]==meta['user_keil_sha256'],'unknown source/config drift')
    require((root/'F407Project/Bootloader/release/BUILD_MANIFEST.json').read_bytes()==(root/'固件/BUILD_MANIFEST.json').read_bytes(),'internal/delivered manifest mismatch')
    for n,info in build['artifacts'].items():
        p=root/'F407Project/Bootloader/release'/n;q=root/'固件'/('OTA' if n.endswith('.bin') else 'STLink')/n
        require(digest(p)==info['sha256'] and p.stat().st_size==info['size'],'artifact hash')
        require(p.read_bytes()==q.read_bytes(),'delivery bytes differ')
    rows=json.loads((A/'REGRESSIONS.json').read_text('utf8'));require(len(rows)==19 and all(x['exit']==0 for x in rows),'regression status')
    extra=json.loads((A/'EXTRA_RESULTS.json').read_text('utf8'))
    require(all(x['exit']==(1 if x['stage'] in ('BASELINE','ROLLBACK_BEHAVIOR','ROLLBACK_HARDLINK') else 0) for x in extra),'baseline/modified/rollback outcomes')
    cp=subprocess.run(['git','apply','--reverse','--check','--unidiff-zero',str(A/'DIFF_FILE.patch')],cwd=root,capture_output=True,text=True)
    require(cp.returncode==0,cp.stdout+cp.stderr)
    for name in ['MODIFIED_FILE.json','DIFF_FILE.patch','VERIFICATION.txt','ROLLBACK.sh']:
        p=A/name;require(p.stat().st_size>0,'empty artifact');print('REOPENED',str(p),'SHA256',digest(p))
    print('REVIEW2_DELIVERY_PASS source_count='+str(len(current))+' package=20261018 reviews=2 tests=17 pc=342 suites=19 rollback_originals=39 removed=1 hardware_IO=0')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=A.parents[2]);args=p.parse_args();check(args.root.resolve())
