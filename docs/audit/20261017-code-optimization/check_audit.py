"""离线审查证据检查：不连接板卡，不运行烧录/复位，不以assert作为门禁。"""
import argparse,hashlib,json,zipfile
from pathlib import Path
A=Path(__file__).resolve().parent

def require(ok,message):
    if not ok:raise RuntimeError(message)
def read(n):return json.loads((A/n).read_text(encoding='utf8'))

def verify_root(root, expected_source):
    raw = Path(root).absolute()
    for p in [raw, *raw.parents]:
        if p.exists() and (p.is_symlink() or getattr(p.lstat(), 'st_file_attributes', 0) & 0x400):
            raise RuntimeError('reparse root rejected')
    root = raw.resolve()
    actual = {}
    suffixes = {'.c', '.cpp', '.h', '.hpp', '.s', '.sct', '.uvprojx', '.ioc', '.py'}
    for folder in ('F407Project', '103wit', '103arm', 'PC', 'tools'):
        require((root/folder).is_dir(), 'missing source folder: '+folder)
        for p in (root/folder).rglob('*'):
            if p.is_symlink() or getattr(p.lstat(), 'st_file_attributes', 0) & 0x400:
                raise RuntimeError('reparse source rejected')
            if p.is_file() and p.suffix.lower() in suffixes and not {'build', '__pycache__', 'release'} & set(p.relative_to(root).parts):
                actual[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    require(set(actual)==set(expected_source), 'historical source path set differs')
    differences = {p for p,h in actual.items() if h!=expected_source[p]}
    protection = read('SOURCE_PROTECTION.json')
    if differences:
        known = 'F407Project/MDK-ARM/F407Project.uvprojx'
        require(differences=={known} and actual[known]==protection['user_keil_sha256'],
                'historical source bytes differ')
    # 只允许记录过的那个本机Keil差异，不把任意工程变化一律豁免。
    frozen = read('ROOT_SCOPE.json')['firmware_files']
    actual_firmware = {}
    for folder in ('固件', 'F407Project/Bootloader/release'):
        for p in (root/folder).rglob('*'):
            if p.is_file():actual_firmware[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    require(actual_firmware==frozen, 'historical firmware file set/bytes differ')
    require(all(actual_firmware.get(p)==h for p,h in protection['nine_payloads'].items()), 'historical payload drift')
    return root

def check(root,expect):
    with zipfile.ZipFile(A/'SOURCE_INVENTORY.zip') as z:
        source=json.loads(z.read('SOURCE_SNAPSHOT.json'))
    root=verify_root(root,source)
    hashes=read('BASELINE_HASHES.json')
    with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
        require(set(z.namelist())==set(hashes),'baseline archive set')
        for n,h in hashes.items():require(hashlib.sha256(z.read(n)).hexdigest()==h,'baseline archive hash')
    report=read('MODIFIED_FILE.json');require(report['status']=='review_only_no_production_fixes' and report['hardware_io_this_audit'] is False,'review scope')
    require(len(report['findings'])==5 and len(report['optimizations'])==9,'finding counts')
    coverage=read('COVERAGE_METRICS.json')['anchors']
    require(set(coverage)=={x['id'] for x in report['findings']+report['optimizations']}, 'coverage id set differs')
    for item in report['optimizations']:
        require(coverage[item['id']]['path'] in item['location'], 'optimization anchor id mismatch: '+item['id'])
    for item in coverage.values():
        for location in [item,*item.get('related_locations',[])]:
            path=location['path']
            require(location['source_sha256']==source[path], 'anchor snapshot hash differs')
            lines=(root/path).read_text(encoding='utf-8').splitlines()
            for anchor in location['anchors']:
                require(bool(anchor['lines']) and anchor['lines']==[i+1 for i,line in enumerate(lines) if anchor['needle'] in line], 'anchor line/needle differs')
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
    print(('BASELINE_AUDIT_PASS' if expect=='baseline' else 'MODIFIED_AUDIT_PASS')+' findings=5 optimizations=9 regressions=17/17 production_fixes=0 hardware_IO=0 root_source_and_firmware_verified=1')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--expect',choices=['baseline','modified'],required=True);a=p.parse_args();check(a.root,a.expect)
