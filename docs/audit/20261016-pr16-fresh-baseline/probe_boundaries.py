"""保留真实生产函数和Tk/协议链路，只替换物理串口与时钟。"""
import sys,struct,json,tempfile,importlib.util,subprocess,os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
root=Path(sys.argv[1]).resolve();expected=sys.argv[2];sys.path.insert(0,str(root/'PC'))
from pc_vqf_module import App
from test_vehicle import status,ota_image
from test_device_versions import protocol
out=Path(__file__).resolve().parents[3]/'validation_runs/pr16_fresh_baseline_20261016'
frames=[];now=[100.]
def send(cmd,payload,context):
 frames.append((cmd,bytes(payload),context));return len(frames)-1
with patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('no physical COM')),patch('pc_vqf_module.list_ports.comports',return_value=[]):
 a=App();a.withdraw();a.update();a.ser=SimpleNamespace(is_open=True)
 try:
  v=a.vehicle.versions;c=a.vehicle.firmware;s=a.vehicle.session
  v.clock=lambda:now[0];v.send=send;s.clock=lambda:now[0];s.send=send
  v.reset(True);v.tick(True);v.receive(0xA1,0,protocol(imu_boot=13),('device_versions',v.generation),100.)
  now[0]=101.;start=len(frames)
  with tempfile.TemporaryDirectory(dir=out) as tmp:
   image=Path(tmp)/'same_build.bin';image.write_bytes(ota_image(1,20261009))
   with patch('firmware_update.filedialog.askopenfilename',return_value=str(image)),patch('firmware_update.messagebox.askyesno',return_value=True),patch('firmware_update.time.perf_counter',side_effect=lambda:now[0]):
    c.burn();index=start;mode=0;steps=0
    while c.flow.phase!='submitted':
     steps+=1
     if steps>100 or index>=len(frames):raise RuntimeError(('flow stalled',c.flow.phase,frames[-2:]))
     cmd,p,ctx=frames[index]
     if cmd==0x21:
      if not v.receive(0xA1,index,protocol(imu_boot=14),ctx,now[0]):raise RuntimeError('fresh protocol rejected')
      c.tick()
     else:
      if p[0]==2:mode=2
      if p[0]==1:answer=status(mode=mode,epoch=2 if mode else 1)
      elif p[0]==0x30:
       answer=bytearray(30);answer[1:6]=bytes([0x30,1,0,1,2]);struct.pack_into('<I',answer,26,512)
      else:answer=bytes([0,p[0]])
      if not s.receive(0xC0,index,answer,received_at=now[0]):raise RuntimeError(('response rejected',p))
     index+=1
    baseline=c.flow.install_baseline['imu_boot'];fresh=sum(cmd==0x21 for cmd,_,_ in frames[start:])
    now[0]=102.;v.reset(True);v.tick(True);seq=len(frames)-1
    v.receive(0xA1,seq,protocol(imu_boot=14),('device_versions',v.generation),102.);c.verify_install()
    phase_b=c.flow.phase
    now[0]=103.;v.reset(True);v.tick(True);seq=len(frames)-1
    v.receive(0xA1,seq,protocol(imu_boot=15),('device_versions',v.generation),103.);c.verify_install()
    result=dict(baseline_imu_boot=baseline,preinstall_fresh_queries=fresh,preexisting_boot_B_completes=phase_b=='complete',actual_new_boot_C_completes=c.flow.phase=='complete',motion_unlocked=a.vehicle.unlocked.get())
 finally:
  a.ser=None
  for timer in a.tk.call('after','info'):a.after_cancel(timer)
  a.destroy()
spec=importlib.util.spec_from_file_location('layout_probe',root/'docs/audit/20261011-workspace-tidy/check_layout.py');layout=importlib.util.module_from_spec(spec);spec.loader.exec_module(layout)
accepted=[]
with tempfile.TemporaryDirectory(dir=out) as tmp:
 parent=Path(tmp);fake=parent/'repo';fake.mkdir();target=parent/'outside_project';target.mkdir()
 for name in layout.CORE_DIRS:(fake/name).mkdir()
 for name in layout.CORE_FILES:(fake/name).write_text('# fixture',encoding='utf8')
 for name in ('PC','F407Project'):
  link=fake/name;link.rmdir()
  cp=subprocess.run(['cmd','/c','mklink','/J',str(link),str(target)],capture_output=True)
  if cp.returncode:raise RuntimeError(cp.stdout+cp.stderr)
  try:
   try:layout.check_root(fake);accepted.append(True)
   except ValueError:accepted.append(False)
  finally:os.rmdir(link);link.mkdir()
result['active_root_junctions_accepted']=accepted
print(json.dumps(result,sort_keys=True))
wanted=dict(baseline_imu_boot=13 if expected=='baseline' else 14,preinstall_fresh_queries=0 if expected=='baseline' else 1,preexisting_boot_B_completes=expected=='baseline',actual_new_boot_C_completes=True,motion_unlocked=False,active_root_junctions_accepted=[expected=='baseline']*2)
if result!=wanted:raise SystemExit('PROBE_MISMATCH: '+repr(wanted))
print(expected.upper()+'_FRESH_BASELINE_AND_ROOT_BEHAVIOR_CONFIRMED')
