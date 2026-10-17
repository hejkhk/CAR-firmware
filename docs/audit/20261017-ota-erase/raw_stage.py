import sys,time,json,struct,binascii,traceback
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/ota_failure_20261017/f407_connected';sys.path.insert(0,str(R/'PC'))
import serial
from pc_vqf_module import build_frame,FrameParser
from firmware_update import read_image
from vehicle_protocol import decode_status,decode_flash
package=read_image(R/'固件/OTA/F407_OTA.bin',0,bundled=True)
assert package['version']==20261017
(O/'MODIFIED_FILE.bin').write_bytes(package['image'])
rows=[];seq=30;result='NOT_STARTED';start_all=time.perf_counter()
try:
 with serial.Serial('COM8',460800,timeout=.02,write_timeout=.5) as s:
  parser=FrameParser()
  def request(p,timeout=2):
   global seq
   assert p[0] in (1,2,3,0x30,0x40,0x41,0x42,0x45),'activation forbidden'
   seq=(seq+1)&255;row={'cmd':64,'seq':seq,'request':p.hex()};rows.append(row)
   begin=time.perf_counter();row['written']=s.write(build_frame(64,seq,p));row['write_ms']=(time.perf_counter()-begin)*1000
   while time.perf_counter()-begin<timeout:
    for c,q,b in parser.feed(s.read(max(1,min(s.in_waiting,4096)))):
     if c==0xc0 and q==seq and len(b)>=2 and b[1]==p[0]:
      row.update(response=b.hex(),elapsed_ms=(time.perf_counter()-begin)*1000)
      if b[0]:raise RuntimeError('DEVICE_RESULT_'+str(b[0]))
      return b
   row['elapsed_ms']=(time.perf_counter()-begin)*1000;raise TimeoutError('response timeout')
  pre=decode_status(request(b'\x01'));assert pre['fatal']==0 and not pre['lease']
  request(b'\x03');request(b'\x02\x02');maint=decode_status(request(b'\x01'));assert maint['mode']==2 and not maint['lease'] and not maint['fatal']
  request(b'\x40'+struct.pack('<BIII',0,len(package['image']),binascii.crc32(package['image']),package['version']),15)
  print('BEGIN_ACCEPTED',round(rows[-1]['elapsed_ms'],3),'ms',flush=True)
  image=package['image']
  for off in range(0,len(image),192):request(b'\x41'+struct.pack('<I',off)+image[off:off+192],8)
  request(b'\x42',15)
  flash=decode_flash(request(b'\x30'));post=decode_status(request(b'\x01'));boot=request(b'\x45')
  assert flash['verified']==1 and flash['staged']==len(image) and post['build']==20261009
  result='STAGING_AND_CRC_PASS_NOT_ACTIVATED'
except Exception as e:
 result='FAILED_'+repr(e);traceback.print_exc()
finally:
 d={'result':result,'duration_ms':(time.perf_counter()-start_all)*1000,'activation_sent':False,'operations':rows}
 p=O/'RAW_STAGE.json';p.write_text(json.dumps(d,indent=2),encoding='utf8');print(json.dumps({k:v for k,v in d.items() if k!='operations'},indent=2));print('COMMANDS',len(rows));print(json.dumps(rows[-4:],indent=2));
 if not result.startswith('STAGING_'):sys.exit(1)
