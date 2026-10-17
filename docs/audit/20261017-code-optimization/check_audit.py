"""离线审查证据检查：不连接板卡，不运行烧录/复位，不以assert作为门禁。"""
import argparse,hashlib,json,zipfile
from pathlib import Path
A=Path(__file__).resolve().parent

def require(ok,message):
    if not ok:raise RuntimeError(message)
def read(n):return json.loads((A/n).read_text(encoding='utf8'))
def check(root,expect):
    hashes=read('BASELINE_HASHES.json')
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
        require(set(z.namelist())==set(hashes),'baseline archive set')
        for n,h in hashes.items():require(hashlib.sha256(z.read(n)).hexdigest()==h,'baseline archive hash')
    report=read('MODIFIED_FILE.json');require(report['status']=='review_only_no_production_fixes' and report['hardware_io_this_audit'] is False,'review scope')
    require(len(report['findings'])==5 and len(report['optimizations'])==9,'finding counts')
    p=read('PYTHON_PROBES.json');require(p[0]['exit']!=0 and p[1]['exit']==0,'F01 check modes');require(p[2]['lost_valid_frame'] is True,'F02 parser');require(p[3]['accepted'] is True and p[3]['response_read_at']<p[3]['request_created_at'],'F03 lower bound')
    pub=read('PUBLISHER_PROBE.json');require(pub[0]['exit']!=0 and pub[1]['exit']==0 and 'FIRMWARE_FOLDER_CHECK_PASS' in pub[1]['stdout'],'F01 publisher')
    arm=read('ARM_PROBES.json');require(len(arm)==2 and all(x['compile_exit']==0 and x['rc']==0 and x['pc']=='0x30000000' for x in arm),'ARM execution')
    require(arm[0]['observed']=={'gyro_return':0,'gyro_applied':1,'gyro_cached':1,'mag_return':0,'mag_applied':1,'mag_cached':1},'F04 calibration')
    require(arm[1]['observed']=={'submitted':1,'first_in_flight':1,'second_in_flight':1,'remaining':1,'completed':1},'F05 completion ordering')
    reg=read('REGRESSIONS.json');require(len(reg)==17 and all(x['exit']==0 for x in reg),'baseline regressions')
    c=read('UNMUTATED_RELEASE_CONTROL.json');require(c['exit']==0 and 'RELEASE CHECK PASS' in c['stdout'],'clean package control')
    bench=read('CRC_BENCHMARK.json');require(bench['equivalence_vectors']==1288 and bench['classic_check']=='0x29b1','CRC comparison')
    with zipfile.ZipFile(A/'SOURCE_INVENTORY.zip') as z:
        source=json.loads(z.read('SOURCE_SNAPSHOT.json'));require(len(source)==3171,'source count')
    for name in ['README.md','交接文档.md']:
        b=(root/name).read_bytes()
        with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:old=z.read(name)
        if expect=='baseline':require(b==old,'baseline document '+name)
        else:require('## 2026-10-17 全工程综合审查：5项边界缺陷与9项优化建议'.encode() in b[:400] and b.endswith(old.split(b'\n',1)[1]),'new status/history '+name)
    log=(root/'修改.md').read_bytes()
    if expect=='baseline':require(hashlib.sha256(log).hexdigest()==hashes['修改.md'],'baseline log')
    else:
        require('全工程综合审查与优化清单（仅审查，未修正式代码）'.encode() in log,'new change log')
        with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:old=z.read('修改.md')
        mark='## 后续条目模板（新记录插入本模板之前）'.encode();first,last=old.split(mark,1);require(log.startswith(first) and log.endswith(mark+last),'log history')
    print(('BASELINE_AUDIT_PASS' if expect=='baseline' else 'MODIFIED_AUDIT_PASS')+' findings=5 optimizations=9 regressions=17/17 production_fixes=0 hardware_IO=0')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--expect',choices=['baseline','modified'],required=True);a=p.parse_args();check(a.root.resolve(),a.expect)
