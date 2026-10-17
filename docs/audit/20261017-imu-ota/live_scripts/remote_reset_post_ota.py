import sys,time,json,struct
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/imu_ota_20261017';sys.path.insert(0,str(R/'PC'));sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'))
import serial
from pc_vqf_module import build_frame,FrameParser
from vehicle_protocol import decode_status,decode_flash
from pyocd.core.helpers import ConnectHelper
rows=[];seq=150
swd=ConnectHelper.session_with_chosen_probe(blocking=False,unique_id='360051000C0000513751594E',target_override='cortex_m',frequency=1000000,connect_mode='attach',auto_unlock=False,resume_on_disconnect=False,**{'cache.enable_memory':False})
try:
 with swd as x,serial.Serial('COM8',460800,timeout=.005,write_timeout=.5) as ser:
  t=x.target;assert t.read32(0xe0042000)&0xfff==0x410
  parser=FrameParser()
  def call(cmd,p,timeout=3,monitor=False):
   global seq
   seq+=1;row={'cmd':cmd,'seq':seq,'request':p.hex(),'tick_before':t.read32(0x200000f0),'state_before':str(t.get_state())};rows.append(row)
   start=time.perf_counter();ser.write(build_frame(cmd,seq,p));samples=[]
   while time.perf_counter()-start<timeout:
    for c,q,r in parser.feed(ser.read(max(1,min(ser.in_waiting,4096)))):
     if q==seq and c in (cmd|0x80,0xff):
      row.update(response=r.hex(),response_cmd=c,elapsed_ms=(time.perf_counter()-start)*1000)
      if cmd==0x21 and p==b'\x01' and len(r)==64:row['protocol']={'f407_boot':struct.unpack_from('<Q',r,16)[0],'imu_boot':struct.unpack_from('<Q',r,24)[0],'imu_build':struct.unpack_from('<I',r,52)[0],'imu_valid':r[38]}
      if cmd==0x40 and p==b'\x01' and r[0]==0:row['status']=decode_status(r)
      if cmd==0x40 and p==b'\x30' and r[0]==0:row['flash']=decode_flash(r)
    if monitor:
     try:samples.append({'ms':round((time.perf_counter()-start)*1000,3),'tick':t.read32(0x200000f0),'vtor':hex(t.read32(0xe000ed08))})
     except Exception as ex:samples.append({'ms':round((time.perf_counter()-start)*1000,3),'error':repr(ex)})
    elif 'response' in row:break
   row['tick_after']=t.read32(0x200000f0)
   if monitor:row['samples']=samples
   if 'response' not in row:row['error']='timeout'
   print(json.dumps({k:v for k,v in row.items() if k!='samples'},ensure_ascii=False),flush=True)
   return row
  call(0x40,b'\x01');call(0x40,b'\x30');call(0x21,b'\x01');call(0x40,b'\x03');a=call(0x40,b'\x02\x02');assert a.get('response')=='0002',a
  before=call(0x21,b'\x01');reset=call(0x40,b'\x50\x01',timeout=3,monitor=True);after=call(0x21,b'\x01')
  d={'operations':'status, stop, maintenance mode, single remote reset; no firmware writes','rows':rows,'imu_boot_changed':before.get('protocol',{}).get('imu_boot')!=after.get('protocol',{}).get('imu_boot'),'tick_reset_observed':any(y.get('tick',reset['tick_before'])<reset['tick_before'] for y in reset.get('samples',[])),'state_final':str(t.get_state())}
except Exception as ex:
 d={'error':repr(ex),'rows':rows};raise
finally:
 (O/'POST_OTA_REMOTE_RESET.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in d.items() if k!='rows'},ensure_ascii=False))
