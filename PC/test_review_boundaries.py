import sys,unittest,struct,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import pc_vqf_module as m
import vehicle_ui as ui
from vehicle_session import VehicleSession
from test_vehicle import Clock,status
from test_arm_info import sample

class Sink:
 def set(self,x):self.value=x

class NewTimestampChecks(unittest.TestCase):
 def test_status_reply_queued_five_seconds_cannot_be_fresh(self):
  clock=Clock();a=m.App.__new__(m.App);a.pending={};seqs=[]
  def send(cmd,p,context):
   seq=len(seqs);seqs.append(seq);a.pending[seq]=context;return seq
  s=VehicleSession(send,lambda seq:a.pending.pop(seq,None),lambda *a:None,clock)
  a.vehicle=SimpleNamespace(session=s);a.log=lambda *a:None
  seq=s.request(b'\1');clock.t=15
  with patch.object(m.time,'perf_counter_ns',return_value=15_000_000_000):
   a.handle(0xC0,seq,status(),rx_pc_us=10_001_000)
  print(f'STATUS_PROBE current=15.0 rx=10.001 status_at={s.status_at} ready={s.status is not None}',flush=True)
  with self.assertRaises(ValueError,msg='5-second-old status became ready again'):s.ready()

 def test_pose_reply_queued_five_seconds_cannot_render_fresh(self):
  a=m.App.__new__(m.App);a.f407_pending_seq=9;a.f407_request_pending=True
  a.f407_protocol_received=True;a.f407_protocol_compatible=True;a.f103_protocol_compatible=True
  a.f407_sample_pc_us=None;a.f407_status=Sink()
  calls=[];a.update_f407_pose_view=lambda *args:calls.append(args)
  p=bytearray(256);p[1]=m.F407_SUB_GET;p[2]=1;p[5]=1;p[7]=1
  struct.pack_into('<II',p,8,1000,200);struct.pack_into('<Q',p,248,1_000_000)
  p[16:20]=bytes([0,9,3,0x50]);struct.pack_into('<4f',p,48,1,0,0,0)
  struct.pack_into('<3f',p,112,1,1,1)
  with patch.object(m.time,'perf_counter_ns',return_value=6_000_000_000):
   a.handle_f407_response(9,p,('f407_pose',),rx_pc_us=1_000_000)
  print(f'POSE_PROBE queued_us=5000000 render_calls={len(calls)} cache_fresh={calls[0][2] if calls else None}',flush=True)
  self.assertFalse(calls and calls[0][2], '5-second-old P3 pose rendered as fresh')

 def test_coalescing_cannot_restore_previous_boot(self):
  q=ui.TelemetryInbox()
  def record(node,boot):
   p=bytearray(sample(node,0x20));struct.pack_into('<Q',p,12,boot);return p
  q.offer(1,1_000_000,record(1,42));q.offer(1,1_001_000,record(2,42))
  q.offer(1,1_002_000,record(1,43))
  panel=SimpleNamespace(app=SimpleNamespace(f407_pc_sync_valid=False),snapshots={},result=Sink(),sync_good_at=0)
  records=q.drain()
  for token,stamp,p in records:ui.VehicleUI.telemetry(panel,stamp,p)
  boots=[x['boot_id'] for x in panel.snapshots.values()]
  print(f'BOOT_PROBE drain_stamps={[x[1] for x in records]} final_boot={panel.arm_record_boot} cached_boots={boots}',flush=True)
  self.assertEqual(panel.arm_record_boot,43,'latest inbox replacement reordered boot generations')
  self.assertTrue(all(x==43 for x in boots))

class AdditionalBoundaryChecks(unittest.TestCase):
 def session(self):
  clock=Clock();sent=[];events=[]
  def send(cmd,p,ctx):sent.append((cmd,p,ctx));return len(sent)
  s=VehicleSession(send,lambda seq:None,lambda *e:events.append(e),clock)
  return s,clock,events

 def test_status_age_is_receive_age_not_dispatch_age(self):
  s,clock,_=self.session();seq=s.request(b'\1');clock.t=10.1
  self.assertTrue(s.receive(0xC0,seq,status(),received_at=10.01))
  self.assertEqual(s.status_at,10.01);s.ready()

 def test_expired_job_with_new_receive_stamp_is_rejected(self):
  s,clock,events=self.session();seq=s.request(b'\1',timeout=.05);clock.t=10.1
  self.assertFalse(s.receive(0xC0,seq,status(),received_at=10.099))
  self.assertIsNone(s.status);self.assertNotIn(seq,s.jobs)
  self.assertIn(('timeout',1),events)

 def test_future_nan_and_excess_queue_are_rejected(self):
  for received_at in (10.101,float('nan'),9.8):
   s,clock,_=self.session();seq=s.request(b'\1');clock.t=10.1
   self.assertFalse(s.receive(0xC0,seq,status(),received_at=received_at))
   self.assertIsNone(s.status)

 def test_invalid_shape_does_not_consume_job(self):
  s,_,_=self.session();seq=s.request(b'\1')
  self.assertFalse(s.receive(0xC0,seq,b'\0\1',received_at=10))
  self.assertIn(seq,s.jobs)

 def test_queue_boundary_and_deadline_boundary_are_inclusive(self):
  s,clock,_=self.session();seq=s.request(b'\1',timeout=.25);clock.t=10.25
  self.assertTrue(s.receive(0xC0,seq,status(),received_at=10))
  self.assertEqual(s.status_at,10)

 def test_arm_status_ui_uses_validated_receive_stamp(self):
  panel=SimpleNamespace(session=SimpleNamespace(response_received_at=10.01,lease_source=None),
    versions=Mock(),response_rx_us=10_010_000,result=Sink(),arm_text=Sink(),actual=[Sink() for _ in range(6)])
  with patch.object(ui.vp,'decode_arm',return_value={'q':[0]*6,'dq':[0]*6,'fault':0x40}):
   ui.VehicleUI.event(panel,'response',(0x24,b'',None))
  self.assertEqual(panel.arm_at,10.01)
  panel.versions.arm_status.assert_called_once_with(panel.arm,10.01)

 def record(self,node,boot):
  p=bytearray(sample(node,0x20));struct.pack_into('<Q',p,12,boot);return p

 def panel(self):
  return SimpleNamespace(app=SimpleNamespace(f407_pc_sync_valid=False),snapshots={},result=Sink(),sync_good_at=0)

 def test_retired_boot_cannot_return_even_with_later_receive_stamp(self):
  panel=self.panel()
  for stamp,boot in [(100,42),(101,43),(102,42)]:
   ui.VehicleUI.telemetry(panel,stamp,self.record(1,boot))
  self.assertEqual(panel.arm_record_boot,43)
  self.assertEqual({d['boot_id'] for d in panel.snapshots.values()},{43})

 def test_new_boot_can_have_lower_numeric_identity(self):
  panel=self.panel()
  ui.VehicleUI.telemetry(panel,100,self.record(1,99))
  ui.VehicleUI.telemetry(panel,101,self.record(2,2))
  self.assertEqual(panel.arm_record_boot,2);self.assertIn(99,panel.arm_retired_boots)

 def test_out_of_order_receive_stamp_does_not_change_boot(self):
  panel=self.panel()
  ui.VehicleUI.telemetry(panel,102,self.record(1,43))
  ui.VehicleUI.telemetry(panel,101,self.record(2,42))
  self.assertEqual(panel.arm_record_boot,43)

 def test_reconnect_resets_boot_generation_guard(self):
  panel=self.panel();ui.VehicleUI.telemetry(panel,100,self.record(1,43))
  panel.session=SimpleNamespace(disconnect=lambda:None,request=lambda p:None)
  panel.arm_diag=Sink();panel.inbox=ui.TelemetryInbox();panel.versions=Mock();panel.version_text=Sink()
  ui.VehicleUI.connected(panel)
  self.assertIsNone(panel.arm_record_boot);self.assertFalse(panel.snapshots)
  panel.versions.reset.assert_called_once_with(connected=True)
  ui.VehicleUI.telemetry(panel,200,self.record(1,42))
  self.assertEqual(panel.arm_record_boot,42)

 def test_pose_queue_age_is_added_to_reported_age(self):
  for rx,reported,fresh in [(995000,190000,True),(990000,195000,False),(1000001,0,None)]:
   a=m.App.__new__(m.App);a.f407_pending_seq=9;a.f407_request_pending=True
   a.f407_protocol_received=True;a.f407_protocol_compatible=True;a.f103_protocol_compatible=True
   a.f407_sample_pc_us=None;a.f407_status=Sink();calls=[]
   a.update_f407_pose_view=lambda *args:calls.append(args)
   p=bytearray(256);p[1]=m.F407_SUB_GET;p[2]=1;p[5]=1;p[7]=1
   struct.pack_into('<II',p,8,reported,200);struct.pack_into('<Q',p,248,1000)
   with patch.object(m.time,'perf_counter_ns',return_value=1000000000):
    a.handle_f407_response(9,p,('f407_pose',),rx_pc_us=rx)
   if fresh is None:self.assertFalse(calls)
   else:
    self.assertEqual(calls[0][2],fresh);self.assertEqual(calls[0][3],reported+1000000-rx)

if __name__=='__main__':unittest.main(verbosity=2)
