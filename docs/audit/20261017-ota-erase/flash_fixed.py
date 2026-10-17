"""经用户明确批准后的F407配套首装；完整读回、范围外保持、选项字节保持。"""
import sys,time,json,hashlib,struct
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/ota_failure_20261017/f407_connected';sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'))
from pyocd.core.helpers import ConnectHelper
from pyocd.flash.file_programmer import FileProgrammer
from intelhex import IntelHex

def require(v,msg):
 if not v:raise RuntimeError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def save(n,o):(O/n).write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding='utf8')
checks=json.loads((R/'validation_runs/ota_failure_20261017/TEST_RESULTS.json').read_text('utf8'))
require(all(r['exit_status']==0 for r in checks),'offline tests failed')
require(any(r['label']=='FULL_REGRESSIONS_17' for r in checks),'full regressions incomplete')
require(any(r['label']=='WEB_HANDOFF' for r in checks),'validation script incomplete')
require(not (O/'PROGRAM.json').exists(),'do not flash twice')
source=R/'固件/STLink/F407_FIRST_INSTALL.hex';manifest=json.loads((source.parent/'SHA256.json').read_text('utf8'));require(sha(source.read_bytes())==manifest[source.name]['sha256'],'image hash mismatch')
(O/'MODIFIED_FILE.hex').write_bytes(source.read_bytes());ih=IntelHex(str(source));addresses=ih.addresses();segments=ih.segments()
require(segments[0][0]==0x08000000 and segments[0][1]<0x08008000 and segments[1]==(0x08008000,0x08010000) and segments[2][0]==0x08020000 and segments[2][1]<=0x08040000,'unexpected HEX ranges')
S=ConnectHelper.session_with_chosen_probe(blocking=False,unique_id='510057000F0000513751594E',target_override='stm32f407vetx',pack=r'C:\Keil_v5\ARM\PACK\Keil\STM32F4xx_DFP\2.11.0',frequency=1000000,connect_mode='attach',auto_unlock=False,resume_on_disconnect=False,**{'cache.enable_memory':False})
with S as s:
 t=s.target;uid=bytes(t.read_memory_block8(0x1fff7a10,12)).hex();require(uid=='580033000851343039363234' and t.read32(0xe0042000)&0xfff==0x413 and t.read16(0x1fff7a22)==512,'wrong device')
 opt=bytes(t.read_memory_block8(0x1fffc000,16));require((t.read32(0x40023c14)>>8)&255==0xaa,'read protection changed')
 freeze=t.read32(0xe0042008);t.write32(0xe0042008,freeze|0x1000);t.halt()
 def dump():return b''.join(bytes(t.read_memory_block8(a,4096)) for a in range(0x08000000,0x08080000,4096))
 old=dump();require(dump()==old,'preflash readbacks differ');(O/'PRE_INSTALL_FLASH.bin').write_bytes(old);(O/'PRE_INSTALL_OPTIONS.bin').write_bytes(opt)
 expected=bytearray(old)
 for a in addresses:expected[a-0x08000000]=ih[a]
 (O/'EXPECTED_FLASH.bin').write_bytes(expected)
 save('PROGRAM_BASELINE.json',dict(uid=uid,original_sha256=sha(old),expected_sha256=sha(expected),image_sha256=sha(source.read_bytes()),hex_segments=segments,user_approved=True,scope='F407 Bootloader+application; keep_unwritten sector erase; no option byte writes'))
 t.reset_and_halt();t.write_core_register('primask',1)
 print('F407_PROGRAM_START sector erase, keep unwritten, no option writes',flush=True)
 FileProgrammer(s,chip_erase='sector',smart_flash=True,trust_crc=False,keep_unwritten=True).program(str(source))
 t.halt();after=dump();(O/'PROGRAMMED_FLASH_READBACK.bin').write_bytes(after);require(after==expected,'full Flash readback mismatch');require(bytes(t.read_memory_block8(0x1fffc000,16))==opt,'options changed')
 # Restore debug-only watchdog freeze configuration before resetting into normal execution.
 t.write32(0xe0042008,freeze);save('PROGRAM.json',dict(all_524288_bytes_match=True,options_unchanged=True,sha256=sha(after),boot_and_application_installed=True,activation_via_OTA=False,exit_status=0));t.reset()
print('F407_PROGRAM_PASS all 524288 bytes verified; options unchanged; reset started',flush=True)
