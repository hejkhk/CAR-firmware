import sys,time,json,struct,binascii,threading
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/ota_failure_20261017/f407_connected';sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'));sys.path.insert(0,str(R/'PC'))
from pyocd.core.helpers import ConnectHelper
from pyocd.core.target import Target
import serial
from pc_vqf_module import FrameParser,build_frame
from firmware_update import read_image
image=read_image(R/'固件/OTA/F407_OTA.bin',0,bundled=True);report={'activation_sent':False,'breakpoint':'0x08021462','trace':[]};done=threading.Event()
def worker():
 try:
  with serial.Serial('COM8',460800,timeout=.02,write_timeout=.5) as ser:
   parser=FrameParser()
   for seq,p in enumerate([b'\x03',b'\x02\x02',b'\x40'+struct.pack('<BIII',0,len(image['image']),binascii.crc32(image['image']),20261017)],81):
    start=time.perf_counter();row={'seq':seq,'request':p.hex()};report['trace'].append(row);ser.write(build_frame(0x40,seq,p));found=False
    while time.perf_counter()-start<15:
     for c,q,b in parser.feed(ser.read(max(1,min(4096,ser.in_waiting)))):
      if c==0xc0 and q==seq and b[1]==p[0]:row.update(response=b.hex(),elapsed_ms=(time.perf_counter()-start)*1000);found=True
     if found:break
    if not found:raise TimeoutError('response timeout')
    if row['response'][:2]!='00':break
 except Exception as e:report['error']=repr(e)
 finally:done.set()
S=ConnectHelper.session_with_chosen_probe(blocking=False,unique_id='510057000F0000513751594E',target_override='stm32f407vetx',pack=r'C:\Keil_v5\ARM\PACK\Keil\STM32F4xx_DFP\2.11.0',frequency=1000000,connect_mode='attach',auto_unlock=False,resume_on_disconnect=False,**{'cache.enable_memory':False})
with S as s:
 t=s.target;assert t.get_state()==Target.State.RUNNING
 assert bytes(t.read_memory_block8(0x08021462,2))==bytes.fromhex('0646')
 assert t.set_breakpoint(0x08021462,Target.BreakpointType.HW); t.halt(); t.resume(); report['FP_CTRL']=hex(t.read32(0xe0002000)); report['FP_COMP0']=hex(t.read32(0xe0002008))
 w=threading.Thread(target=worker);w.start();start=time.perf_counter()
 try:
  while not done.is_set() and time.perf_counter()-start<18:
   if t.get_state()==Target.State.HALTED:
    pc=t.read_core_register('pc');snap={'pc':hex(pc),'r0_return_from_flash_wait':t.read_core_register('r0'),'r4_sector':t.read_core_register('r4'),'FLASH_SR':hex(t.read32(0x40023c0c)),'FLASH_CR':hex(t.read32(0x40023c10)),'since_start_ms':(time.perf_counter()-start)*1000}
    report['halt_snapshot']=snap;t.remove_breakpoint(0x08021462);t.resume();break
   time.sleep(.005)
 finally:
  t.remove_breakpoint(0x08021462)
  if t.get_state()==Target.State.HALTED and 'halt_snapshot' in report:t.resume()
 w.join(16);report['state_after']=str(t.get_state())
p=O/'ERASE_RETURN_TRACE_ACTIVE.json';p.write_text(json.dumps(report,indent=2),encoding='utf8');print(p.read_text(encoding='utf8'))
