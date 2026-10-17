import sys,json,hashlib,struct,zlib
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/ota_failure_20261017/f407_connected';sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'))
from pyocd.core.helpers import ConnectHelper
S=ConnectHelper.session_with_chosen_probe(blocking=False,unique_id='510057000F0000513751594E',target_override='stm32f407vetx',pack=r'C:\Keil_v5\ARM\PACK\Keil\STM32F4xx_DFP\2.11.0',frequency=1000000,connect_mode='attach',auto_unlock=False,resume_on_disconnect=False,**{'cache.enable_memory':False})
image=(R/'固件/OTA/F407_OTA.bin').read_bytes();pre=(O/'PROGRAMMED_FLASH_READBACK.bin').read_bytes()
with S as s:
 t=s.target;d={'state':str(t.get_state()),'VTOR':hex(t.read32(0xe000ed08)),'CFSR':hex(t.read32(0xe000ed28)),'HFSR':hex(t.read32(0xe000ed2c)),'FLASH_SR':hex(t.read32(0x40023c0c))}
 b=b''.join(bytes(t.read_memory_block8(a,4096)) for a in range(0x08000000,0x08080000,4096));(O/'POST_OTA2_FLASH.bin').write_bytes(b)
 d.update(app_equals_delivered_ota=b[0x20000:0x20000+len(image)]==image,candidate_equals_delivered_ota=b[0x40000:0x40000+len(image)]==image,backup_equals_previous_image=b[0x60000:0x60000+len(image)]==pre[0x20000:0x20000+len(image)],boot_region_unchanged=b[:0x8000]==pre[:0x8000],option_bytes_unchanged=bytes(t.read_memory_block8(0x1fffc000,16))==(O/'PRE_INSTALL_OPTIONS.bin').read_bytes(),image_size=len(image),image_crc=zlib.crc32(image),image_sha256=hashlib.sha256(image).hexdigest())
 records=[]
 for off in range(0x8000,0x10000,256):
  r=b[off:off+256]
  if struct.unpack_from('<I',r)[0]==0x3241544f and zlib.crc32(r[:248])==struct.unpack_from('<I',r,248)[0] and struct.unpack_from('<I',r,252)[0]==0xa55ac33c:
   vals=struct.unpack_from('<16I',r);records.append(dict(address=hex(0x8000000+off),seq=vals[1],state=vals[2],current_size=vals[3],current_crc=vals[4],current_version=vals[5],new_version=vals[8],attempts=vals[12]))
 d['latest_metadata']=max(records,key=lambda r:r['seq']);d['record_count']=len(records)
 checks=['app_equals_delivered_ota','candidate_equals_delivered_ota','backup_equals_previous_image','boot_region_unchanged','option_bytes_unchanged']
 if not all(d[k] for k in checks) or d['latest_metadata']['state']!=0 or d['CFSR']!='0x0' or d['HFSR']!='0x0':raise RuntimeError(d)
p=O/'POST_OTA2_SWD.json';p.write_text(json.dumps(d,indent=2),encoding='utf8');print(p.read_text(encoding='utf8'));print('F407_OTA_READBACK_PASS')
