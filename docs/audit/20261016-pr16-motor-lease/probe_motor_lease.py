"""实际DEBUG ACK窗口→常用速度→repeat队列探针；禁止物理COM。"""
import sys,json,queue,tempfile,subprocess,importlib.util,os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
root=Path(sys.argv[1]).resolve();expect=sys.argv[2];sys.path.insert(0,str(root/'PC'))
from pc_vqf_module import App,FrameParser
from test_vehicle import status
from vehicle_protocol import decode_status
out=Path(__file__).resolve().parents[3]/'validation_runs/pr16_motor_lease_20261016'
now=[100.];parsed=[];scheduled=[]
with patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical COM prohibited')),patch('pc_vqf_module.list_ports.comports',return_value=[]):
 a=App();a.withdraw();a.update()
 try:
  for timer in a.tk.call('after','info'):a.after_cancel(timer)
  a.ser=SimpleNamespace(is_open=True);a.serial_tx_queue=queue.Queue()
  v=a.vehicle;s=v.session;s.clock=lambda:now[0];s.last_tick=100.
  s.status=decode_status(status());s.status_at=100.;v.mode.set('DEBUG')
  with patch.object(a,'after',side_effect=lambda ms,fn=None,*args:scheduled.append((ms,fn))),patch('pc_vqf_module.time.monotonic',side_effect=lambda:now[0]):
   v.change_mode();seq=next(k for k,j in s.jobs.items() if j[0][0]==2)
   if not s.receive(0xC0,seq,b'\0\2',100.):raise RuntimeError('mode ACK rejected')
   if s.status is not None:raise RuntimeError('did not reach status window')
   a.motor_armed.set(True);v.unlocked.set(False);v.duration.set('1')
   rejected=False
   try:a.motor_ui.basic_speed()
   except ValueError:rejected=True
   had_lease=bool(s.lease_until);generation=a.motor_tick_generation
   for i in range(1,22):
    now[0]=100.+i/10;s.tick();a.motor_tick(generation)
   parser=FrameParser()
   while not a.serial_tx_queue.empty():parsed.extend(parser.feed(a.serial_tx_queue.get_nowait()))
   raw=[p for cmd,_,p in parsed if cmd==0x30 and p and p[0] in (4,6) and len(p)>(4 if p[0]==4 else 8) and p[4 if p[0]==4 else 8]==0xF1]
   result=dict(start_rejected=rejected,motion_frame_count=len(raw),pc_lease_created=had_lease,
               still_repeating_past_1s=a.motor_running,second_unlock=v.unlocked.get())
 finally:
  a.ser=None
  for timer in a.tk.call('after','info'):a.after_cancel(timer)
  a.destroy()
spec=importlib.util.spec_from_file_location('layout',root/'docs/audit/20261011-workspace-tidy/check_layout.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
accepted=[]
with tempfile.TemporaryDirectory(dir=out) as tmp:
 p=Path(tmp);fake=p/'repo';fake.mkdir();target=p/'outside';target.mkdir()
 for name in m.CORE_DIRS:(fake/name).mkdir()
 for name in m.CORE_FILES:(fake/name).write_text('# fixture','utf8')
 for name in ('archive','validation_runs'):
  link=fake/name;cp=subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],capture_output=True)
  if cp.returncode:raise RuntimeError(cp.stdout+cp.stderr)
  try:
   try:m.check_root(fake);accepted.append(True)
   except ValueError:accepted.append(False)
  finally:os.rmdir(link)
result['optional_root_junctions_accepted']=accepted
print(json.dumps(result,sort_keys=True))
wanted=dict(start_rejected=False,motion_frame_count=22,pc_lease_created=False,still_repeating_past_1s=True,second_unlock=False,optional_root_junctions_accepted=[True,True]) if expect=='baseline' else dict(start_rejected=True,motion_frame_count=0,pc_lease_created=False,still_repeating_past_1s=False,second_unlock=False,optional_root_junctions_accepted=[False,False])
if result!=wanted:raise SystemExit('PROBE_MISMATCH '+repr(wanted))
print(expect.upper()+'_MOTOR_LEASE_AND_OPTIONAL_ROOT_BEHAVIOR_CONFIRMED')
