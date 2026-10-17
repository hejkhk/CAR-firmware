import sys,json,hashlib,time
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/imu_ota_20261017';sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'))
from pyocd.core.helpers import ConnectHelper
from elftools.elf.elffile import ELFFile
with (R/'103wit/MDK-ARM/103wit/103wit.axf').open('rb') as f:
 e=ELFFile(f);syms={s.name:(s['st_value'],s['st_size']) for s in e.get_section_by_name('.symtab').iter_symbols()}
 codechecks=[]
 raw=(O/'F103_POST_OTA_FLASH_64K.bin').read_bytes()
 for name in ['B_PortInit','OtaHealth_Poll']:
  a,n=syms[name];a&=~1
  for sec in e.iter_sections():
   sa=sec['sh_addr']
   if sa<=a and a+n<=sa+sec['sh_size']:
    b=sec.data()[a-sa:a-sa+n];codechecks.append({'function':name,'address':hex(a),'bytes':n,'match':raw[a-0x08000000:a-0x08000000+n]==b});break
 assert all(c['match'] for c in codechecks),codechecks
s=ConnectHelper.session_with_chosen_probe(blocking=False,unique_id='360051000C0000513751594E',target_override='cortex_m',frequency=1000000,connect_mode='attach',auto_unlock=False,resume_on_disconnect=False,**{'cache.enable_memory':False})
with s as x:
 t=x.target;d={'code_checks':codechecks,'state':str(t.get_state())}
 for name in ['ready','confirmed','boot','uwTick']:
  a,n=syms[name];b=bytes(t.read_memory_block8(a,n));d[name]={'address':hex(a),'size':n,'hex':b.hex()}
 d['tick_start']=t.read32(syms['uwTick'][0]);time.sleep(.1);d['tick_end']=t.read32(syms['uwTick'][0])
 b=bytes(t.read_memory_block8(0x08010000,0x10000));(O/'F103_POST_OTA_FLASH_UPPER_64K.bin').write_bytes(b);d['upper_sha256']=hashlib.sha256(b).hexdigest()
(O/'POST_OTA_APP_HEALTH.json').write_text(json.dumps(d,indent=2),encoding='utf8');print(json.dumps(d,indent=2))
