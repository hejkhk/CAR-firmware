"""离线核验证据和文档；本脚本不打开 COM/SWD，不擦写或复位任何板卡。"""
import argparse,hashlib,json,struct,zipfile,zlib
from pathlib import Path
HERE=Path(__file__).resolve().parent

def require(ok,message):
    if not ok: raise RuntimeError(message)
def sha(data):return hashlib.sha256(data).hexdigest()
def get(name):return json.loads((HERE/name).read_text(encoding='utf8'))
def verify(expect,root):
    hashes=get('BASELINE_HASHES.json')
    with zipfile.ZipFile(HERE/'BASELINE_FILES.zip') as z:
        require(set(z.namelist())==set(hashes),'baseline file set')
        for name,digest in hashes.items():require(sha(z.read(name))==digest,'baseline archive hash: '+name)
    hardware=get('HARDWARE_HASHES.json')
    with zipfile.ZipFile(HERE/'HARDWARE_FILES.zip') as z:
        require(set(z.namelist())==set(hardware),'hardware file set')
        for name,digest in hardware.items():require(sha(z.read(name))==digest,'hardware archive hash: '+name)
        before=z.read('F103_PRE_FLASH_64K.bin');after=z.read('F103_POST_OTA_FLASH_64K.bin');final=z.read('F103_FINAL_FLASH_64K.bin')
        require(after==final,'post-reset internal flash changed')
        require(after[:0x2000]==before[:0x2000] and after[0xfc00:]==before[0xfc00:],'boot or calibration changed')
        for suffix in ['OPTIONS.bin','FLASH_UPPER_64K.bin']:
            require(z.read('F103_PRE_'+suffix)==z.read('F103_POST_OTA_'+suffix)==z.read('F103_FINAL_'+suffix),'protected '+suffix)
    baseline=get('REMOTE_RESET_CURRENT.json');wired=get('REMOTE_RESET_AFTER_WIRE.json')
    require(baseline['imu_boot_changed'] is False and baseline['tick_reset_observed'] is False,'unwired baseline')
    require(wired['imu_boot_changed'] is True and wired['tick_reset_observed'] is True,'wired reset')
    ota=get('PC_REAL_IMU_OTA.json')
    require(ota['result']=='PC_REAL_OTA_COMPLETE' and not ota['dialogs'] and not ota['callback_errors'],'OTA not complete')
    require(ota['before']['imu_build']==20261009 and ota['after']['imu_build']==20261017,'OTA versions')
    require(ota['before']['imu_boot']!=ota['after']['imu_boot'] and ota['before']['boot']==ota['after']['boot'],'target restart identity')
    image=after[0x2000:0x2000+50364]
    require(sha(image)=='fad61aa0297164dcb3ea71886615ec3ec7cab860c2cb9fdd704f111a2d2b982f','application image hash')
    require(struct.unpack_from('<4I',image,len(image)-16)==(0x3241544f,1,0x08002000,20261017),'application tail')
    h=get('FINAL_APP_HEALTH.json');record=bytes.fromhex(h['boot']['hex']);fields=struct.unpack_from('<16I',record)
    require(fields[2:6]==(0,50364,zlib.crc32(image),20261017) and fields[12]==0,'stable metadata')
    require(zlib.crc32(record[:248])==struct.unpack_from('<I',record,248)[0] and struct.unpack_from('<I',record,252)[0]==0xa55ac33c,'metadata CRC/commit')
    require(h['ready']['hex']=='01' and h['confirmed']['hex']=='01','application health confirmation')
    swd=get('FINAL_SWD.json');require(swd['state']=='State.RUNNING' and swd['CFSR']=='0x0' and swd['HFSR']=='0x0' and swd['FLASH_SR']=='0x0','final faults')
    link=get('POST_RESET_LINK.json');require(link['pose_responses']==link['fresh_count']==link['synced_count']==100,'100-pose check')
    require(link['rows'][-3]['protocol']['imu_boot']!=ota['after']['imu_boot'],'new identity after final reset')
    require(link['rows'][-2]['pps']['source']==2 and link['rows'][-1]['status']['fatal']==0 and link['rows'][-1]['status']['lease']==0,'post-reset status')
    if expect=='baseline':
        for name,digest in hashes.items():require(sha((root/name).read_bytes())==digest,'baseline docs: '+name)
        fixture=root/'DEVICE_FLASH_COPY.bin'
        if fixture.exists():require(fixture.read_bytes()==before,'restored device file copy')
        print('BASELINE_PASS docs=3 unwired_reset=false installed_build=20261009')
    else:
        for name in ['README.md','交接文档.md']:
            data=(root/name).read_bytes();head='## 2026-10-17 当前实机状态：103-1补接复位线后完整OTA通过'.encode()
            require(head in data[:400],'current header: '+name)
            with zipfile.ZipFile(HERE/'BASELINE_FILES.zip') as z:old=z.read(name)
            require(data.endswith(old.split(b'\n',1)[1]),'historical body preservation: '+name)
        log=(root/'修改.md').read_bytes()
        require('103-1复位缺线定位、补线后PC OTA与回读验收'.encode() in log,'chronological log')
        imagepath=root/'固件/OTA/F103_IMU_OTA.bin'
        if imagepath.exists():require(imagepath.read_bytes()==image,'delivered image differs')
        print('MODIFIED_PASS reset=true ota=complete build=20261017 stable=0 poses=100/100 docs=3')
    return 0
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--expect',choices=['baseline','modified'],required=True);p.add_argument('--root',type=Path,required=True);a=p.parse_args()
    raise SystemExit(verify(a.expect,a.root.resolve()))
