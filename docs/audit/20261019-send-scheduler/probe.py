from pathlib import Path
import sys,json,queue,struct
from types import SimpleNamespace
from unittest.mock import Mock
root=Path(sys.argv[1]).resolve();stage=sys.argv[2];sys.path.insert(0,str(root/'PC'))
import pc_vqf_module as m
from vehicle_session import VehicleSession
if (root/'PC/tx_scheduler.py').is_file():
 from tx_scheduler import TxQueue
else:TxQueue=None
def app():
 a=m.App.__new__(m.App);a.pending={};a._pending_since={};a.seq=0;a.serial_open_token=7;a.ser=SimpleNamespace(is_open=True)
 a.serial_tx_queue=TxQueue() if TxQueue else queue.Queue(128);a.serial_tx_results=queue.Queue();a.log=Mock();a.lbl_conn=Mock();return a
a=app()
for i in range(64):a.send_frame(0x20,b'\4'+struct.pack('<Q',i),('f407_time_sync',i))
for i in range(64):a.send_frame(1,bytes([i]),('echo',i))
control=a.send_frame(0x40,b'\5'+bytes(4),('vehicle',b'\5'+bytes(4)))
first=a.serial_tx_queue.get_nowait();flags={'control_admitted_under_read_load':control is not None,'control_first':first[2]==0x40 and first[6]==5}
a=app();a.pending={i:('old',) for i in range(224)};flags['read_leaves_reserved_ids']=a.send_frame(0x21,b'\1',('versions',)) is None
q=queue.Queue();frame=m.build_frame(1,2,b'example');q.put(frame);q.put(None);accepted=[]
def write(data):n=min(3,len(data));accepted.append(data[:n]);return n
a._serial_tx_worker(7,SimpleNamespace(is_open=True,write=write),q);flags['short_write_completes_exact_frame']=b''.join(accepted)==frame
sent=[]
def send(cmd,p,ctx):sent.append(p);return len(sent)
s=VehicleSession(send,lambda seq:None,Mock())
for i in range(12):s.request(b'\1',lambda *args:None)
try:s.request(b'\x13'+bytes(24));ok=True
except RuntimeError:ok=False
flags['control_preempts_read_transactions']=ok
fake=SimpleNamespace(motor_require_connection=Mock(return_value=True),motor_send_payload=Mock(return_value=None),vehicle=SimpleNamespace(session=SimpleNamespace(halt=Mock())))
m.App.motor_send_raw(fake,bytes.fromhex('C5 01 20 E6 5C'));flags['read_throttle_keeps_motion_lease']=not fake.vehicle.session.halt.called
print(json.dumps(dict(stage=stage,flags=flags,physical_IO=0),sort_keys=True))
expected=stage=='modified';sys.exit(0 if all(v==expected for v in flags.values()) else 1)
