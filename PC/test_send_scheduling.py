"""真实发送器/调度器压力回归；不打开COM，不发送硬件运动。"""
import queue,struct,time,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import pc_vqf_module as m
from tx_scheduler import TxQueue,TxExpired,priority
from vehicle_session import VehicleSession
class SendSchedulingTests(unittest.TestCase):
 def app(self):
  a=m.App.__new__(m.App);a.pending={};a._pending_since={};a.seq=0;a.serial_open_token=7
  a.ser=SimpleNamespace(is_open=True);a.serial_tx_queue=TxQueue();a.serial_tx_results=queue.Queue()
  a.log=Mock();a.lbl_conn=Mock();return a
 def frame(self,cmd,p,seq=1):return m.build_frame(cmd,seq,p)
 def test_control_overtakes_full_background_lane(self):
  a=self.app()
  for i in range(32):self.assertIsNotNone(a.send_frame(0x20,b'\4'+struct.pack('<Q',i),('f407_time_sync',i)))
  for i in range(80):self.assertIsNotNone(a.send_frame(1,bytes([i]),('echo',i)))
  self.assertIsNone(a.send_frame(1,b'full'))
  seq=a.send_frame(0x40,b'\5'+bytes(4),('vehicle',b'\5'+bytes(4)));self.assertIsNotNone(seq)
  f=a.serial_tx_queue.get_nowait();self.assertEqual((f[2],f[3],f[6]),(0x40,seq,5));self.assertEqual(a.serial_tx_queue.qsize(),112)
 def test_stop_flushes_background_and_writes(self):
  a=self.app()
  for i in range(32):a.send_frame(0x20,b'\4'+struct.pack('<Q',i),('f407_time_sync',i))
  seq=a.send_frame(0x40,b'\3',('vehicle',b'\3'));self.assertIsNotNone(seq)
  self.assertEqual(a.serial_tx_queue.qsize(),1);self.assertEqual(a.serial_tx_queue.get_nowait()[3],seq)
 def test_background_ids_do_not_take_control_reserve(self):
  a=self.app();a.pending={i:('old',) for i in range(224)}
  self.assertIsNone(a.send_frame(0x21,b'\1',('device_versions',)))
  seq=a.send_frame(0x40,b'\5'+bytes(4),('vehicle',b'\5'+bytes(4)))
  self.assertIsNotNone(seq);self.assertGreaterEqual(seq,224);self.assertEqual(len(a.pending),225)
 def test_identical_queued_query_does_not_accumulate(self):
  a=self.app();first=a.send_frame(0x21,b'\1',('device_versions',))
  for _ in range(100):self.assertIsNone(a.send_frame(0x21,b'\1',('device_versions',)))
  self.assertEqual(a.serial_tx_queue.qsize(),1);self.assertEqual(list(a.pending),[first])
 def test_same_lane_writes_preserve_order(self):
  q=TxQueue();frames=[self.frame(0x40,bytes([0x41])+struct.pack('<I',i)+b'data',i) for i in range(8)]
  for f in frames:q.put_nowait(f)
  self.assertEqual([q.get_nowait() for _ in frames],frames)
 def test_only_unwritten_cancel_releases_tx_reservation(self):
  a=self.app();seq=a.send_frame(0x21,b'\1',('versions',));a.cancel_pending(seq)
  self.assertTrue(a.serial_tx_queue.empty());self.assertNotIn(seq,a._seq_tx_pending)
  seq=a.send_frame(0x21,b'\1',('versions',));a.serial_tx_queue.get_nowait();a.cancel_pending(seq)
  self.assertIn(seq,a._seq_tx_pending,'in-flight id released early')
 def test_session_control_preempts_read_jobs_not_writes(self):
  sent=[];forgot=[]
  def send(cmd,p,ctx):sent.append(p);return len(sent)
  s=VehicleSession(send,forgot.append,Mock())
  for i in range(12):s.request(b'\1',lambda *args:None)
  control=s.request(b'\x13'+bytes(24));self.assertEqual(control,13);self.assertEqual(len(s.jobs),12);self.assertEqual(forgot,[1])
 def test_stop_has_transaction_slot_when_writes_are_full(self):
  s=VehicleSession(lambda *a:len(s.jobs)+1,lambda seq:None,Mock())
  for i in range(12):s.request(b'\x41'+bytes([i]))
  seq=s.request(b'\3');self.assertEqual(seq,13);self.assertEqual(len(s.jobs),13)
  with self.assertRaises(RuntimeError):s.request(b'\3')
 def test_read_throttle_does_not_stop_driving(self):
  a=SimpleNamespace(motor_require_connection=Mock(return_value=True),motor_send_payload=Mock(return_value=None),vehicle=SimpleNamespace(session=SimpleNamespace(halt=Mock())))
  raw=bytes.fromhex('C5 01 20 E6 5C');m.App.motor_send_raw(a,raw);a.vehicle.session.halt.assert_not_called()
 def test_short_writes_continue_remaining_bytes_only(self):
  a=self.app();q=queue.Queue();f=self.frame(1,b'payload');q.put(f);q.put(None);accepted=[];attempts=[]
  def write(p):
   attempts.append(p);n=min(3,len(p));accepted.append(p[:n]);return n
  port=SimpleNamespace(is_open=True,write=write)
  a._serial_tx_worker(7,port,q);self.assertEqual(b''.join(accepted),f)
  self.assertEqual(attempts[1],f[3:]);self.assertTrue(a.serial_tx_results.empty())
 def test_zero_write_is_not_reported_as_success(self):
  a=self.app();q=queue.Queue();q.put(self.frame(1,b'x'));port=SimpleNamespace(is_open=True,write=Mock(return_value=0))
  a._serial_tx_worker(7,port,q);self.assertFalse(a.serial_tx_results.empty());port.write.assert_called_once()
 def test_expired_control_is_never_written_or_replayed(self):
  clock=[0.];a=self.app();q=TxQueue(clock=lambda:clock[0]);q.put(self.frame(0x40,b'\x13'+bytes(24)));clock[0]=.101
  port=SimpleNamespace(is_open=False,write=Mock());a._serial_tx_worker(7,port,q)
  port.write.assert_not_called();token,error=a.serial_tx_results.get_nowait();self.assertIsInstance(error,TxExpired)
 def test_control_at_100ms_boundary_is_not_prematurely_dropped(self):
  clock=[0.];a=self.app();q=TxQueue(clock=lambda:clock[0]);f=self.frame(0x40,b'\5'+bytes(4));q.put(f);clock[0]=.1
  port=SimpleNamespace(is_open=False,write=Mock(return_value=len(f)))
  with patch.object(m.time,'perf_counter',return_value=100):a._serial_tx_worker(7,port,q)
  port.write.assert_called_once_with(f);self.assertTrue(a.serial_tx_results.empty())
 def test_stop_does_not_expire_in_control_lane(self):
  clock=[0.];q=TxQueue(clock=lambda:clock[0]);f=self.frame(0x40,b'\3');q.put(f);clock[0]=10
  a=self.app();port=SimpleNamespace(is_open=False,write=Mock(return_value=len(f)));a._serial_tx_worker(7,port,q)
  port.write.assert_called_once_with(f)
 def test_write_failure_after_prefix_never_retries_whole_command(self):
  a=self.app();q=queue.Queue();f=self.frame(1,b'abcd');q.put(f);parts=[]
  def write(data):
   parts.append(data)
   if len(parts)==1:return 3
   raise OSError('partial injected')
  a._serial_tx_worker(7,SimpleNamespace(is_open=True,write=write),q)
  self.assertEqual(parts,[f,f[3:]]);self.assertFalse(a.serial_tx_results.empty())
 def test_movement_and_flash_not_classified_replaceable(self):
  for p in (b'\x13'+bytes(24),b'\x12'+bytes(5),b'\x41'+bytes(192),b'\x43'+bytes(8)):
   self.assertLess(priority(0x40,p),3)
 def test_deferred_read_does_not_revoke_lease(self):
  from tx_scheduler import ReadDeferred
  a=self.app();s=VehicleSession(a.send_frame,a.cancel_pending,Mock());s.lease_until=1000;s.lease_source='drive'
  for i in range(12):s.jobs[i]=(b'\x41',2000,None,0,0,2000)
  with self.assertRaises(ReadDeferred):s.request(b'\x01')
  self.assertEqual(s.lease_until,1000);self.assertEqual(s.lease_source,'drive')
 def test_queue_full_read_is_deferral_not_motion_error(self):
  from tx_scheduler import ReadDeferred
  a=self.app();s=VehicleSession(a.send_frame,a.cancel_pending,Mock())
  for i in range(32):a.send_frame(0x20,b'\4'+struct.pack('<Q',i),('f407_time_sync',i))
  with self.assertRaises(ReadDeferred):s.request(b'\x01')
  self.assertIsNotNone(s.request(b'\x13'+bytes(24)))
 def test_broken_read_callback_does_not_block_control(self):
  sent=[]
  def send(cmd,p,ctx):sent.append(p);return len(sent)
  s=VehicleSession(send,lambda seq:None,Mock())
  def broken(*a):raise RuntimeError('injected read callback')
  for i in range(12):s.request(b'\1',broken)
  self.assertEqual(s.request(b'\x13'+bytes(24)),13)
  self.assertEqual(s.last_read_callback_error,'injected read callback')
 def test_stop_drain_cannot_replace_writer_local_queue_age(self):
  clock=[0.];q=TxQueue(clock=lambda:clock[0]);old=self.frame(0x40,b'\x13'+bytes(24));q.put(old);clock[0]=.2
  frame,age=q.get_timed();self.assertEqual(frame,old)
  q.put(self.frame(0x21,b'\1'));q.get_nowait()
  self.assertEqual(age,.2,'another consumer must not overwrite stale control age')
 def test_stop_cancels_control_already_selected_but_not_written(self):
  a=self.app();q=queue.Queue();f=self.frame(0x40,b'\x13'+bytes(24));q.put(f);q.put(None);written=[]
  class Port:
   is_open=True
   @property
   def write_timeout(self):return .5
   @write_timeout.setter
   def write_timeout(self,v):a._tx_control_generation=a.__dict__.get('_tx_control_generation',0)+1
   def write(self,data):written.append(data);return len(data)
  a._serial_tx_worker(7,Port(),q);self.assertFalse(written)
  self.assertIsInstance(a.serial_tx_results.get_nowait()[1],TxExpired)
if __name__=='__main__':unittest.main()
