"""OTA擦除期间的USB发送窗口；所有串口均为可控假对象，不操作设备。"""
import queue
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import pc_vqf_module as m

def begin(target=0):
 return m.build_frame(0x40,5,bytes([0x40,target])+bytes(12))

class TransportTests(unittest.TestCase):
 def run_tx(self,frames,times,blocked_index=None):
  app=SimpleNamespace(serial_open_token=7,serial_tx_results=queue.Queue())
  q=queue.Queue()
  for f in frames:q.put(f)
  q.put(None)
  port=SimpleNamespace(is_open=True,write_timeout=.5,seen=[])
  def write(frame):
   port.seen.append((frame,port.write_timeout))
   if blocked_index==len(port.seen)-1 and port.write_timeout<1.1:raise TimeoutError('simulated USB blackout 1.1s')
   return len(frame)
  port.write=write
  with patch.object(m.time,'monotonic',side_effect=times):m.App._serial_tx_worker(app,7,port,q)
  return app,port
 def test_normal_write_keeps_half_second_bound(self):
  app,p=self.run_tx([m.build_frame(1,1,b'hi')],[100]);self.assertEqual(p.seen[0][1],.5);self.assertTrue(app.serial_tx_results.empty())
 def test_only_f407_begin_opens_five_second_window(self):
  a,p=self.run_tx([begin()],[100]);self.assertEqual(p.seen[0][1],5);self.assertTrue(a.serial_tx_results.empty())
 def test_background_query_survives_1100ms_blackout(self):
  a,p=self.run_tx([begin(),m.build_frame(0x40,6,b'\x01')],[100,100.2],1)
  self.assertTrue(a.serial_tx_results.empty(),'background request must not disconnect during erase')
  self.assertAlmostEqual(p.seen[1][1],4.8)
 def test_stop_has_remaining_window_even_if_stage_was_cancelled(self):
  a,p=self.run_tx([begin(),m.build_frame(0x40,6,b'\x03')],[100,101],1)
  self.assertTrue(a.serial_tx_results.empty());self.assertEqual(p.seen[1][1],4)
 def test_window_expires_without_extending_on_queries(self):
  a,p=self.run_tx([begin(),m.build_frame(0x40,6,b'\x01'),m.build_frame(1,7,b'x')],[100,104,105.1])
  self.assertEqual([v for _,v in p.seen],[5,1,.5])
 def test_f103_begin_does_not_extend_usb_wait(self):
  for target in (1,2):
   _,p=self.run_tx([begin(target)],[100]);self.assertEqual(p.seen[0][1],.5)
 def test_wrong_length_and_wrong_command_do_not_extend(self):
  for frame in (m.build_frame(0x40,1,b'\x40\0'),m.build_frame(0x21,1,b'\x40\0'+bytes(12))):
   _,p=self.run_tx([frame],[100]);self.assertEqual(p.seen[0][1],.5)
 def test_write_failure_remains_reported_no_retry(self):
  a,p=self.run_tx([m.build_frame(1,1,b'x')],[100],0)
  token,error=a.serial_tx_results.get_nowait();self.assertEqual(token,7);self.assertIsInstance(error,TimeoutError);self.assertEqual(len(p.seen),1)
 def test_old_connection_does_not_write(self):
  a=SimpleNamespace(serial_open_token=8,serial_tx_results=queue.Queue());q=queue.Queue();q.put(begin());p=SimpleNamespace(is_open=True,write=unittest.mock.Mock())
  m.App._serial_tx_worker(a,7,p,q);p.write.assert_not_called()

class DisconnectTests(unittest.TestCase):
 def app(self,ack=True,target=0,age=2,waiting=True):
  from unittest.mock import Mock
  a=m.App.__new__(m.App);a.serial_open_token=7;a.log=Mock();a.close_serial=Mock()
  flow=SimpleNamespace(activation_acknowledged=ack,awaiting_install=waiting,package={'target':target},wait_started=100-age)
  a.vehicle=SimpleNamespace(firmware=SimpleNamespace(flow=flow,progress=Mock()))
  return a
 def test_acknowledged_f407_reset_does_not_pop_error_or_claim_complete(self):
  a=self.app()
  with patch.object(m.time,'perf_counter',return_value=100),patch.object(m.messagebox,'showerror') as err:a._handle_serial_failure('RX','reset')
  err.assert_not_called();a.close_serial.assert_called_once_with(_final=True)
  self.assertIn('尚未判定成功',a.vehicle.firmware.progress.set.call_args.args[0])
 def test_no_ack_is_normal_error(self):
  self.normal(self.app(ack=False))
 def test_f103_failure_is_not_expected_usb_reset(self):
  self.normal(self.app(target=1))
 def test_expired_reset_window_is_normal_error(self):
  self.normal(self.app(age=15.001))
 def test_future_started_time_is_not_expected_reset(self):
  self.normal(self.app(age=-1))
 def test_completed_install_does_not_hide_later_disconnect(self):
  self.normal(self.app(waiting=False))
 def test_tx_and_rx_same_connection_only_report_once(self):
  a=self.app(ack=False)
  with patch.object(m.time,'perf_counter',return_value=100),patch.object(m.messagebox,'showerror') as err:
   a._handle_serial_failure('TX','fail');a._handle_serial_failure('RX','fail')
  err.assert_called_once();a.close_serial.assert_called_once_with()
 def normal(self,a):
  with patch.object(m.time,'perf_counter',return_value=100),patch.object(m.messagebox,'showerror') as err:a._handle_serial_failure('RX','failure')
  err.assert_called_once();a.close_serial.assert_called_once_with()

if __name__=='__main__':unittest.main()
