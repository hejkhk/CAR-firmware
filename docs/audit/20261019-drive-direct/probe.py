from pathlib import Path
import sys,json,struct,time
from types import SimpleNamespace
root=Path(sys.argv[1]).resolve();expected=sys.argv[2]
sys.path.insert(0,str(root/'PC'))
from drive_ui import DriveUI
from vehicle_session import VehicleSession
class Var:
 def __init__(self,v):self.v=v
 def get(self):return self.v
 def set(self,v):self.v=v
sent=[]
def send(cmd,p,ctx):sent.append(bytes(p));return len(sent)
s=VehicleSession(send,lambda seq:None,lambda *a:None);s.status=dict(mode=0,caps=0x7ff,epoch=7,fatal=0,motion_flags=0,token=0);s.status_at=s.clock()
v=SimpleNamespace(session=s,unlocked=Var(False),firmware=SimpleNamespace(flow=SimpleNamespace(busy=False)))
v.movement=lambda mode,source:s.start_lease(10,source)
d=DriveUI.__new__(DriveUI);d.app=SimpleNamespace(serial_open_token=1);d.vehicle=v;d.confirmed=Var(True);d.dirs=[Var(x) for x in (0,0,1,1)];d.speed=Var('.1');d.active=False;d.probing=False;d.generation=0;d.policy_ready_at=time.monotonic();d.policy_identity=(7,0,1);d.feedback=Var('')
error=None
try:d.press('N')
except (ValueError,RuntimeError,OSError) as exc:error=str(exc)
can=(root/'F407Project/Core/Src/motor_can.c').read_text(encoding='utf8');chassis=(root/'F407Project/Core/Src/chassis.c').read_text(encoding='utf8');app=(root/'F407Project/Core/Src/vehicle_app.c').read_text(encoding='utf8')
flags=dict(normal_press_without_toggle=any(p[0]==0x13 for p in sent),atomic_zero_enable_target='MotorCAN_StartSpeedTargets' in can,ordinary_stop_FA='return MotorCAN_DisableNow(g_motor_addresses' in chassis,old_target_dropped='drive_received_ms)>100u' in app)
want=expected=='modified'
print(json.dumps(dict(stage=expected,flags=flags,error=error,physical_IO=0),ensure_ascii=False,sort_keys=True))
if any(v!=want for v in flags.values()):sys.exit(1)
sys.exit(0)
