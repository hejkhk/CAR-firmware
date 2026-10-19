import unittest,struct
from unittest.mock import Mock
from types import SimpleNamespace
import pc_vqf_module as m
class CanSourceTests(unittest.TestCase):
 def app(self,mode=1,caps=0x7ff):
  a=m.App.__new__(m.App);a.vehicle=SimpleNamespace(session=SimpleNamespace(status=dict(mode=mode,caps=caps)))
  a.ser=SimpleNamespace(is_open=True);a.motor_rx_streams={1:bytearray(b'old half')};a.motor_rx_seq=None;a.motor_rx_pending=False
  a.cancel_pending=Mock();a.send_frame=Mock(return_value=7);a.after=Mock();a.motor_append_log=Mock();a.motor_feed_protocol_bytes=Mock();a.motor_status=Mock()
  return a
 def pop(self,raw):return bytes([0,5,len(raw),1])+struct.pack('<II',1,100)+raw+bytes(8-len(raw))
 def test_debug_push_does_not_start_pop(self):
  a=self.app();self.assertIsNone(a.motor_request_rx());a.send_frame.assert_not_called()
 def test_pending_pop_cancel_keeps_inflight_ID_policy(self):
  a=self.app();a.motor_rx_pending=True;a.motor_rx_seq=23;a.motor_request_rx();a.cancel_pending.assert_called_once_with(23);self.assertFalse(a.motor_rx_pending)
 def test_inflight_pop_not_injected_or_rescheduled(self):
  a=self.app();a.handle_motor_response(7,self.pop(bytes.fromhex('c5 01 29 01 00 00 f0 5c')),('motor_rx',5))
  a.motor_feed_protocol_bytes.assert_not_called();a.after.assert_not_called()
 def test_normal_legacy_pop_remains(self):
  a=self.app(0);self.assertEqual(a.motor_request_rx(),7);a.send_frame.assert_called_once();self.assertTrue(a.motor_rx_pending)
 def test_older_gateway_without_push_remains(self):
  a=self.app(1,0x3f);self.assertEqual(a.motor_request_rx(),7)
 def test_source_switch_clears_half_packets(self):
  a=self.app(0);self.assertFalse(a.motor_can_push());a.motor_rx_streams[1]=bytearray(b'half');a.vehicle.session.status['mode']=1;self.assertTrue(a.motor_can_push());self.assertFalse(a.motor_rx_streams)
 def test_stable_source_keeps_pending_half(self):
  a=self.app();a.motor_can_push();a.motor_rx_streams[1]=bytearray(b'half');a.motor_can_push();self.assertTrue(a.motor_rx_streams)
 def test_no_cache_clears_legacy_half(self):
  a=self.app(0);a.motor_can_push();a.motor_rx_streams[1]=bytearray(b'half');a.handle_motor_response(1,bytes([10,5])+bytes(18),('motor_rx',5));self.assertFalse(a.motor_rx_streams)
 def test_short_error_frames_do_not_wait_for_success_length(self):
  for fn in (0xfa,0x31,0x32):
   a=self.app();a.motor_rx_streams={};a.motor_ui=SimpleNamespace(on_protocol_frame=Mock())
   q=bytes([0xc5,1,fn,0xe4]);q+=bytes([sum(q)&255,0x5c]);m.App.motor_feed_protocol_bytes(a,q[:4]);a.motor_ui.on_protocol_frame.assert_not_called();m.App.motor_feed_protocol_bytes(a,q[4:]);a.motor_ui.on_protocol_frame.assert_called_once_with(q,0x1000)
 def test_error_followed_by_success_stays_in_sync(self):
  a=self.app();a.motor_rx_streams={};a.motor_ui=SimpleNamespace(on_protocol_frame=Mock())
  q=bytes.fromhex('c5 01 fa e3 a3 5c');q=q[:-2]+bytes([sum(q[:-2])&255,0x5c]);ok=bytes.fromhex('c5 01 29 01 00 00 f0 5c')
  m.App.motor_feed_protocol_bytes(a,q+ok);self.assertEqual(a.motor_ui.on_protocol_frame.call_count,2);self.assertFalse(a.motor_rx_streams[0x1000])
if __name__=='__main__':unittest.main()
