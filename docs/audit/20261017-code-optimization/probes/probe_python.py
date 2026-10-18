import sys,json,time,struct,subprocess,hashlib
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/code_optimization_20261017';D=O/'baseline';P=sys.executable
sys.path.insert(0,str(D/'PC'))
from pc_vqf_module import FrameParser,build_frame
from vehicle_session import VehicleSession
rows=[]
# R1: actual release checker, same frozen fixture, extra source only, no firmware bytes changed.
probe=D/'103arm/Core/Src/audit_unlisted_source.c';probe.write_text('/* audit fixture only: unlisted snapshot input */\n',encoding='utf8')
try:
 for mode,flags in [('normal',[]),('optimized',['-OO'])]:
  args=[P,'-B',*flags,'-X','utf8',str(D/'tools/check_release.py')];p=subprocess.run(args,cwd=D,capture_output=True)
  rows.append({'id':'F01','case':'new_C_not_in_source_snapshot','mode':mode,'argv':args,'exit':p.returncode,'stdout':p.stdout.decode('utf8',errors='replace'),'stderr':p.stderr.decode('utf8',errors='replace')})
finally:probe.unlink()
# R2: bad candidate CRC encloses a complete correct following response.
good=build_frame(0xc0,23,b'\x00\x03');bad_prefix=b'\xaa\x55\x99\x01\x06\x00';stream=bad_prefix+good
parser=FrameParser();out=parser.feed(stream);plain=FrameParser().feed(good)
rows.append({'id':'F02','input_hex':stream.hex(),'good_frame_hex':good.hex(),'good_alone':[list(x[:2])+[x[2].hex()] for x in plain],'actual_good_responses':[list(x[:2])+[x[2].hex()] for x in out],'remaining_hex':parser.buf.hex(),'lost_valid_frame':len(plain)==1 and not out})
# R3: actual session accepts a read timestamp from before this request was created.
clock=lambda:100.0;events=[];session=VehicleSession(lambda *args:7,lambda seq:None,lambda *args:events.append(args),clock=clock)
s=session.request(b'\x01');payload=bytearray(80);payload[:4]=b'\x00\x01\x01\x00';struct.pack_into('<IQ',payload,4,20261017,1000000);struct.pack_into('<I',payload,76,0xff)
accepted=session.receive(0xc0,s,bytes(payload),received_at=99.9)
rows.append({'id':'F03','request_created_at':100.0,'response_read_at':99.9,'dispatch_at':100.0,'seq':s,'accepted':accepted,'status_at':session.status_at,'condition':'queued older reply and reused same 8-bit SEQ/subcommand; no wire generation in this response'})
(O/'PYTHON_PROBES.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
for r in rows:print(json.dumps(r,ensure_ascii=False),flush=True)
if not(rows[0]['exit']!=0 and rows[1]['exit']==0 and rows[2]['lost_valid_frame'] and rows[3]['accepted']):raise RuntimeError('unexpected probe result')
print('AUDIT_PYTHON_REPRO_PASS findings=3 normal_release_reject=1 optimized_release_accept=1 lost_good_frame=1 pre_request_reply_accepted=1')
