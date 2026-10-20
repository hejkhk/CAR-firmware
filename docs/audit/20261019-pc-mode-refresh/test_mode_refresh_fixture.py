import unittest,struct,time
from types import SimpleNamespace
from unittest.mock import Mock,patch
from vehicle_session import VehicleSession
from test_vehicle import status
from pc_vqf_module import App
from raw_traffic import TrafficBuffer

class ModeOrderingTests(unittest.TestCase):
 def setUp(self):
  self.now=100.;self.seq=0
  def send(*args):self.seq+=1;return self.seq
  self.s=VehicleSession(send,Mock(),Mock(),clock=lambda:self.now)
 def test_old_normal_request_cannot_replace_new_debug(self):
  a=self.s.request(b'\1');self.now+=.01;b=self.s.request(b'\1');self.now+=.02
  self.assertTrue(self.s.receive(0xc0,b,status(epoch=2,mode=1,stamp=2000000),self.now))
  self.assertFalse(self.s.receive(0xc0,a,status(epoch=1,mode=0,stamp=1000000),self.now))
  self.assertEqual(self.s.status['mode'],1);self.assertEqual(self.s.status['epoch'],2)
 def test_new_request_still_detects_real_reboot(self):
  a=self.s.request(b'\1');self.s.receive(0xc0,a,status(epoch=5,mode=1,stamp=2000000),self.now)
  self.now+=.02;b=self.s.request(b'\1');self.s.receive(0xc0,b,status(epoch=1,mode=0,stamp=1),self.now)
  self.assertEqual(self.s.status['epoch'],1);self.assertEqual(self.s.status['mode'],0)
 def test_disconnect_resets_order_guard(self):
  a=self.s.request(b'\1');self.s.receive(0xc0,a,status(),self.now);self.s.disconnect();self.now=1
  b=self.s.request(b'\1');self.assertTrue(self.s.receive(0xc0,b,status(),self.now))

class ModeGuiTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.a1=patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical IO forbidden'));cls.a2=patch('pc_vqf_module.list_ports.comports',return_value=[])
  cls.a1.start();cls.a2.start();cls.a=App();cls.a.withdraw();cls.a.update()
  for k in cls.a.tk.call('after','info'):cls.a.after_cancel(k)
 @classmethod
 def tearDownClass(cls):
  cls.a.ser=None
  for k in cls.a.tk.call('after','info'):cls.a.after_cancel(k)
  cls.a.destroy();cls.a2.stop();cls.a1.stop()
 def setUp(self):
  a=self.a;s=a.vehicle.session;a.ser=SimpleNamespace(is_open=True);s.jobs.clear();s.lease_until=0;s.transition=False;s.status={'mode':1,'epoch':2,'fatal':0,'motion_flags':0,'caps':1023,'time_us':100,'token':0};s.status_at=s.clock();a.run_mode.set('DEBUG');a.refresh_profile(force=True)
 def test_stable_mode_does_not_rewrite_tk_variable_50hz(self):
  writes=[];a=self.a;h=a.run_mode.trace_add('write',lambda *args:writes.append(1))
  try:
   for _ in range(100):a.refresh_profile()
  finally:a.run_mode.trace_remove('write',h)
  self.assertEqual(writes,[])
 def test_transition_is_not_old_mode_confirmed_and_selector_is_locked(self):
  a=self.a;a.vehicle.session.transition=True;a.refresh_profile()
  self.assertEqual(str(a.mode_selector.cget('state')),'disabled');self.assertNotIn('已确认',a.mode_actual.get())
  a.vehicle.session.transition=False;a.refresh_profile();self.assertEqual(str(a.mode_selector.cget('state')),'readonly')
 def test_mode_change_reentrancy_rejected_before_stop(self):
  a=self.a;a.vehicle.session.transition=True
  with patch.object(a.vehicle,'stop') as stop,self.assertRaises(ValueError):a.vehicle.change_mode()
  stop.assert_not_called()
 def test_missing_status_gets_readonly_poll_without_unlock(self):
  a=self.a;v=a.vehicle;v.online=True;v.session.status=None;v.poll_at=0;v.render_at=time.monotonic()+100
  with patch.object(a,'after'),patch.object(v.session,'request',return_value=1) as req,patch.object(v.session,'tick'),patch.object(v.firmware,'tick'),patch.object(v.versions,'tick'),patch.object(a,'f407_request_time_sync'):
   v.tick()
  self.assertTrue(any(c.args[0]==b'\1' for c in req.call_args_list));self.assertFalse(v.session.lease_until)
 def test_status_timeout_keeps_readonly_recovery_poll_enabled(self):
  v=self.a.vehicle;v.online=True;v.session.status=None;v.event('timeout',1);self.assertTrue(v.online)
 def test_confirm_status_submission_failure_keeps_link_and_allows_recovery(self):
  a=self.a;v=a.vehicle;v.online=True;callbacks={}
  def request(payload,callback=None,**kw):
   if payload==b'\1':raise RuntimeError('fixture full queue')
   callbacks[payload[0]]=callback;return 1
  with patch.object(v.session,'request',side_effect=request):
   v.change_mode();self.assertTrue(v.session.transition)
   callbacks[2](b'\0\2',None)
  self.assertFalse(v.session.transition);self.assertIsNone(v.session.status);self.assertTrue(v.online)
  self.assertFalse(v.session.lease_until)
 def test_log_burst_is_bounded_and_one_tk_batch(self):
  a=self.a;a.__dict__.pop('_motor_log_pending',None);a.__dict__.pop('_motor_log_scheduled',None)
  with patch.object(a,'after') as later,patch.object(a.motor_log,'insert') as insert:
   for n in range(1000):a.motor_append_log(str(n))
   insert.assert_not_called();self.assertEqual(later.call_count,1)
   self.assertLessEqual(len(a._motor_log_pending),256)
   a.flush_motor_log();self.assertEqual(insert.call_count,1)
 def test_ui_log_uses_shared_batch_path(self):
  with patch.object(self.a,'motor_append_log') as log:self.a.motor_ui.append('fixture');log.assert_called_once_with('fixture')
class LatestTrafficTests(unittest.TestCase):
 def test_receive_flood_does_not_hide_sparse_tx_or_keep_old_display_backlog(self):
  b=TrafficBuffer();b.record('TX',1,b'tx')
  for n in range(100):b.record('RX',1,bytes([n]))
  rows,stats=b.drain_latest();self.assertEqual(len(rows),32);self.assertEqual(stats['pending'],0)
  self.assertEqual([r['data'] for r in rows if r['direction']=='TX'],[b'tx'])
  self.assertEqual(rows[-1]['data'],bytes([99]));self.assertEqual(stats['display_drops'],69)
  self.assertEqual(len(b.snapshot()['rows']),101)
 def test_clear_and_zero_budget_never_resurrect_old_rows(self):
  b=TrafficBuffer();b.record('RX',1,b'x');self.assertEqual(b.drain_latest(0)[0],[])
  self.assertEqual(b.drain_latest()[0],[]);b.record('TX',2,b'y');b.clear();self.assertFalse(b.drain_latest()[0])

if __name__=='__main__':unittest.main(verbosity=2)
