"""PR20审核回归：真实事务/解包函数，不连接串口。"""
import math,struct,time,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from drive_ui import DriveUI
from vehicle_session import VehicleSession
from vehicle_ui import TelemetryInbox,VehicleUI
from pc_vqf_module import App

class Var:
 def __init__(self,v):self.v=v
 def get(self):return self.v
 def set(self,v):self.v=v

class LeaseTests(unittest.TestCase):
 def driver(self,fail='none',active=False):
  self.sent=[];clock=lambda:10.
  def send(cmd,p,context):
   self.sent.append(p)
   if p[0]!=3:
    if fail=='os':raise OSError('closed port')
    if fail=='value':raise ValueError('SEQ exhausted')
    return None
   return len(self.sent)
  session=VehicleSession(send,lambda s:None,lambda *x:None,clock)
  session.status=dict(mode=0,caps=0x7ff,epoch=7,fatal=0,motion_flags=0,token=0)
  session.status_at=10
  vehicle=SimpleNamespace(session=session,unlocked=Var(True),firmware=SimpleNamespace(flow=SimpleNamespace(busy=False)))
  vehicle.movement=lambda mode,source:session.start_lease(10,source)
  d=DriveUI.__new__(DriveUI);d.vehicle=vehicle;d.confirmed=Var(True);d.probing=False;d.speed=Var('.1');d.dirs=[Var(x) for x in (0,0,1,1)];d.active=active;d.feedback=Var('');d.app=SimpleNamespace();d.generation=0;d.policy_identity=(7,0,None);d.policy_ready_at=time.monotonic()
  if active:session.start_lease(10,'drive')
  return d,session
 def check_failed(self,fn,fail,active):
  d,s=self.driver(fail,active)
  with self.assertRaises((RuntimeError,ValueError,OSError)):fn(d)
  self.assertEqual(s.lease_until,0,'failed queue retained heartbeat lease')
  self.assertFalse(d.active);self.assertFalse(d.vehicle.unlocked.get())
  self.assertTrue(any(p==b'\3' for p in self.sent),'STOP was never attempted')
  count=len(self.sent);s.tick();self.assertEqual(len(self.sent),count)
 def test_press_queue_fail_all_paths(self):
  for fail in ('none','os','value'):
   for active in (False,True):
    with self.subTest(fail=fail,active=active):self.check_failed(lambda d:d.press('N'),fail,active)
 def test_enable_queue_fail_all_paths(self):
  for fail in ('none','os','value'):
   for active in (False,True):
    with self.subTest(fail=fail,active=active):self.check_failed(lambda d:d.enable(1),fail,active)
 def test_gate_reject_without_authorization_does_not_cancel_upgrade(self):
  d,s=self.driver('none',False);d.vehicle.firmware.flow.busy=True
  s.jobs[99]=(b'\x40',20,None,10,10,20)
  with self.assertRaises(ValueError):d.press('N')
  self.assertEqual(self.sent,[]);self.assertIn(99,s.jobs);self.assertFalse(s.lease_until)
 def test_stop_queue_failure_still_revokes(self):
  d,s=self.driver('none',True);s.send=lambda *x:None
  with self.assertRaises(RuntimeError):d.press('N')
  self.assertFalse(s.lease_until);self.assertFalse(d.active)
 def test_token_failure_cancels_existing_target(self):
  d,s=self.driver('none',True);s.token=0x7ffffffe
  with self.assertRaises(ValueError):d.press('N')
  self.assertFalse(s.lease_until);self.assertFalse(d.active)


def reply(code=0x31,node=1):
 size=41 if code==0x31 else 45
 data=bytearray([0xc5,node,code,1])+bytearray(size-1)+bytearray(2)
 data[-2]=sum(data[:-2])&255;data[-1]=0x5c;return bytes(data)
def packet(parts,seq=0):
 p=bytearray([3,1,len(parts),seq])
 for part in parts:
  rec=bytearray(24);struct.pack_into('<QI',rec,0,1000,1);rec[12]=len(part);rec[13:13+len(part)]=part;p+=rec
 return bytes(p)
class CanFIFOTests(unittest.TestCase):
 def panel(self):
  motor=SimpleNamespace(on_protocol_frame=Mock(),debug_cache={},outputs={},slot_online=[],status_var=Var(''))
  app=SimpleNamespace(motor_rx_streams={},motor_ui=motor,motor_append_log=Mock(),f407_pc_sync_valid=False)
  app.motor_feed_protocol_bytes=lambda b,i:App.motor_feed_protocol_bytes(app,b,i)
  panel=VehicleUI.__new__(VehicleUI);panel.app=app;panel.session=SimpleNamespace(status=dict(mode=1,caps=0x3ff));panel.snapshots={};panel.result=Var('');panel.sync_good_at=0
  return panel
 def test_two_packets_reassemble_full_snapshot(self):
  p=self.panel();inbox=TelemetryInbox();raw=reply();parts=[raw[i:i+8] for i in range(0,len(raw),8)]
  inbox.offer(1,999000,packet(parts[:4],1));inbox.offer(1,999001,packet(parts[4:],2))
  with patch('vehicle_ui.time.perf_counter_ns',return_value=1000000000):
   for token,stamp,data in inbox.drain():p.telemetry(stamp,data)
  p.app.motor_ui.on_protocol_frame.assert_called_once_with(raw,1)
 def test_fifo_is_bounded_and_loss_accounted(self):
  q=TelemetryInbox()
  for i in range(1000):q.offer(1,i,packet([b'12345678'],i&255))
  data=q.drain();self.assertLessEqual(len(data),128)
  self.assertEqual(len(data)+q.can_drops,1000);self.assertGreater(q.can_loss_generation,0)
 def test_can_not_coalesced_but_pose_still_coalesced(self):
  q=TelemetryInbox()
  for i in range(20):q.offer(1,i,packet([bytes(8)],i));q.offer(1,i,b'\1\1\0\0'+bytes(52))
  data=q.drain();self.assertEqual(sum(x[2][0]==3 for x in data),20)
  self.assertEqual(sum(x[2][0]==1 for x in data),1)
 def test_gap_resets_partial_reassembly(self):
  p=self.panel();raw=reply();parts=[raw[i:i+8] for i in range(0,len(raw),8)]
  with patch('vehicle_ui.time.perf_counter_ns',return_value=1000000000):
   p.telemetry(999000,packet(parts[:4],1));self.assertTrue(p.app.motor_rx_streams)
   p.telemetry(999001,packet(parts[4:],3))
  p.app.motor_ui.on_protocol_frame.assert_not_called();self.assertGreater(p.can_stream_losses,0)
 def test_sequence_wrap_preserves_continuity(self):
  p=self.panel();raw=reply();parts=[raw[i:i+8] for i in range(0,len(raw),8)]
  with patch('vehicle_ui.time.perf_counter_ns',return_value=1000000000):
   p.telemetry(999000,packet(parts[:4],255));p.telemetry(999001,packet(parts[4:],0))
  p.app.motor_ui.on_protocol_frame.assert_called_once()
 def test_stale_packet_discards_partial_state(self):
  p=self.panel();raw=reply()
  with patch('vehicle_ui.time.perf_counter_ns',return_value=1000000000):
   p.telemetry(600000,packet([raw[:8]],1))
  self.assertFalse(p.app.motor_rx_streams)
if __name__=='__main__':unittest.main()
