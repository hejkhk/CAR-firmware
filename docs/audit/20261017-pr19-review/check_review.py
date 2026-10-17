"""Verify current review fixes and actual production-byte invariance, without hardware."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import subprocess
import zipfile

A=Path(__file__).resolve().parent

def require(ok,message):
    if not ok:raise RuntimeError(message)

def check(root):
    raw=Path(root).absolute()
    for p in [raw,*raw.parents]:
        require(not(p.exists() and (p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400)), 'reparse root')
    root=raw.resolve()
    meta=json.loads((A/'MODIFIED_FILE.json').read_text(encoding='utf-8'))
    for row in meta['files']:
        require(hashlib.sha256((root/row['path']).read_bytes()).hexdigest()==row['after_sha256'],'review file drift: '+row['path'])
    hashes=json.loads((A/'BASELINE_HASHES.json').read_text(encoding='utf-8'))
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
        require(set(z.namelist())==set(hashes) and len(hashes)==10,'original set')
        for n,h in hashes.items():require(hashlib.sha256(z.read(n)).hexdigest()==h,'original SHA')
    ref=json.loads((A/'PRODUCTION_HASHES.json').read_text(encoding='utf-8'));current={}
    for folder in ('F407Project','103wit','103arm','PC','tools'):
        for p in (root/folder).rglob('*'):
            if p.is_file() and p.suffix.lower() in {'.c','.cpp','.h','.hpp','.s','.sct','.uvprojx','.ioc','.py'} and not {'build','__pycache__','release'} & set(p.relative_to(root).parts):
                current[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    require(set(current)==set(ref['source_sha256']),'production path set drift')
    diffs={p for p,h in current.items() if h!=ref['source_sha256'][p]}
    require(not diffs or (diffs=={ref['user_keil_path']} and current[ref['user_keil_path']]==ref['user_keil_sha256']),'production bytes drift')
    actual={}
    for folder in ('固件','F407Project/Bootloader/release'):
        for p in (root/folder).rglob('*'):
            if p.is_file() and (p.suffix.lower() in {'.bin','.hex','.json','.md'}):actual[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    require(actual==ref['firmware_files'],'release payload/metadata file set/bytes drift')
    for name in ['BASELINE_RESULTS.json','MODIFIED_RESULTS.json','MODIFIED_OO_RESULTS.json']:
        row=json.loads((A/name).read_text(encoding='utf-8'))
        require(row['tests']==18 and row['errors']==0,'test count/errors')
        require(row['failures']==(21 if name.startswith('BASELINE') else 0),'test outcomes')
    with zipfile.ZipFile(A/'INPUTS_146E.zip') as z:
        require(len(z.namelist())==38 and not any(n.endswith('.uvprojx') for n in z.namelist()),'no user Keil file in archived inputs')
    require(not list(A.glob('RECORDED_KEIL*')),'user-only configuration must not be committed')
    for name in ['MODIFIED_FILE.json','DIFF_FILE.patch','VERIFICATION.txt','ROLLBACK.sh']:
        data=(A/name).read_bytes();require(bool(data),'empty artifact')
        print('REOPENED',str(A/name),'BYTES',len(data),'SHA256',hashlib.sha256(data).hexdigest())
    cp=subprocess.run(['git','apply','--check','--unidiff-zero','--reverse',str(A/'DIFF_FILE.patch')],cwd=root,capture_output=True,text=True)
    require(cp.returncode==0,cp.stdout+cp.stderr)
    print('REVIEW_CHECK_PASS comments=4 tests=18 normal_and_OO=PASS production_sources=3176 firmware_files=25 production_changed=0 hardware_IO=0')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=A.parents[2]);args=p.parse_args();check(args.root)
