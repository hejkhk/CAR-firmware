import sys,json,hashlib,time
from pathlib import Path
R=Path.cwd(); O=R/'validation_runs/imu_ota_20261017';sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'))
from pyocd.core.helpers import ConnectHelper
p=ConnectHelper.get_all_connected_probes(blocking=False)
d={'probes':[x.unique_id for x in p]}
assert len(p)==1,d
s=ConnectHelper.session_with_chosen_probe(blocking=False,unique_id=p[0].unique_id,target_override='cortex_m',frequency=1000000,connect_mode='attach',auto_unlock=False,resume_on_disconnect=False,**{'cache.enable_memory':False})
with s as x:
 t=x.target;d.update(state=str(t.get_state()),idcode=hex(t.read32(0xe0042000)),VTOR=hex(t.read32(0xe000ed08)),CFSR=hex(t.read32(0xe000ed28)),HFSR=hex(t.read32(0xe000ed2c)))
 assert int(d['idcode'],16)&0xfff==0x410,d
 for k,a in [('GPIOA_IDR',0x40010808),('GPIOA_ODR',0x4001080c),('RCC_CFGR',0x40021004),('RCC_CSR',0x40021024),('FLASH_SR',0x4002200c),('USART1_SR',0x40013800),('USART1_BRR',0x40013808),('USART1_CR1',0x4001380c),('TIM1_CNT',0x40012c24)]:d[k]=hex(t.read32(a))
 b=bytes(t.read_memory_block8(0x08000000,0x10000));(O/'F103_POST_OTA_FLASH_64K.bin').write_bytes(b);d['flash_sha256']=hashlib.sha256(b).hexdigest()
 b=bytes(t.read_memory_block8(0x1ffff800,16));(O/'F103_POST_OTA_OPTIONS.bin').write_bytes(b);d['options']=b.hex()
 (O/'POST_OTA_SWD.json').write_text(json.dumps(d,indent=2),encoding='utf8');print(json.dumps(d,indent=2))
