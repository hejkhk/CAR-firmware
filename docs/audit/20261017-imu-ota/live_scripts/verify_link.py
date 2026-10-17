import sys,time,json,struct,statistics,math
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/imu_ota_20261017';sys.path.insert(0,str(R/'PC'))
import serial
from pc_vqf_module import build_frame,FrameParser
from vehicle_protocol import decode_status,decode_flash
from pps_diag import decode_pps
rows=[];seq=30
with serial.Serial('COM8',460800,timeout=.02,write_timeout=.5) as s:
 parser=FrameParser()
 def call(c,p):
  global seq
  seq=(seq+1)&255;t=time.perf_counter();s.write(build_frame(c,seq,p));row={'cmd':c,'seq':seq,'request':p.hex()};rows.append(row)
  while time.perf_counter()-t<2:
   for cc,q,r in parser.feed(s.read(max(1,min(4096,s.in_waiting)))):
    if q==seq and cc in(c|0x80,0xff):
     row.update(response=r.hex(),response_cmd=cc,rtt_ms=(time.perf_counter()-t)*1000)
     if c==0x20 and p==b'\1' and len(r)==256:row['pose']={'result':r[0],'fresh':r[2],'synced':r[5],'enabled':r[6],'compatible':r[7],'age_us':struct.unpack_from('<I',r,8)[0],'sample_mapped_us':struct.unpack_from('<Q',r,248)[0]}
     if c==0x40 and p==b'\1' and r[0]==0:row['status']=decode_status(r)
     if c==0x40 and p==b'\x30' and r[0]==0:row['flash']=decode_flash(r)
     if c==0x21 and p==b'\1' and len(r)==64:row['protocol']={'f407_boot':struct.unpack_from('<Q',r,16)[0],'imu_boot':struct.unpack_from('<Q',r,24)[0],'imu_build':struct.unpack_from('<I',r,52)[0],'imu_valid':r[38],'imu_compatible':r[61]}
     if c==0x21 and p==b'\4':row['pps']=decode_pps(r)
     return row
  row['error']='timeout';return row
 call(0x21,b'\1');call(0x40,b'\1');call(0x40,b'\x30')
 start=time.perf_counter()
 for i in range(100):
  call(0x20,b'\1');time.sleep(max(0,start+(i+1)*.1-time.perf_counter()))
 call(0x21,b'\1');call(0x21,b'\4');call(0x40,b'\1')
poses=[x['pose'] for x in rows if 'pose' in x];ages=[x['age_us'] for x in poses]
d={'duration_s':time.perf_counter()-start,'pose_responses':len(poses),'fresh_count':sum(p['fresh']==1 for p in poses),'synced_count':sum(p['synced']==1 for p in poses),'age_ms_min':min(ages)/1000 if ages else None,'age_ms_max':max(ages)/1000 if ages else None,'rows':rows}
(O/'POST_RESET_LINK.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps({k:v for k,v in d.items() if k!='rows'},ensure_ascii=False));print(json.dumps([x for x in rows if 'pose' not in x],ensure_ascii=False,indent=2))
assert len(poses)==100 and all(x['fresh']==1 and x['compatible']==1 for x in poses)
assert rows[-1]['status']['fatal']==0 and rows[-1]['status']['lease']==0
assert rows[-3]['protocol']['imu_build']==20261017 and rows[-3]['protocol']['imu_valid']==1
print('POST_RESET_LINK_PASS 100/100 fresh, build=20261017, fatal=0, lease=0')
