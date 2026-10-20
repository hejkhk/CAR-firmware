"""真实writer -> poll -> 旧motor_tick的离线回归；不创建Tk或打开COM。"""
import queue
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import pc_vqf_module as m
from tx_scheduler import TxQueue,TxExpired
from vehicle_session import VehicleSession
from vehicle_ui import VehicleUI
from vehicle_protocol import decode_status
from test_vehicle import status

class LegacyExpiryTests(unittest.TestCase):
    def setUp(self):
        self.now=100.;self.real_monotonic=m.time.monotonic;a=m.App.__new__(m.App);self.a=a
        a.seq=0;a.pending={};a._pending_since={};a.serial_open_token=7;a.serial_opening=False
        a.serial_tx_queue=TxQueue(clock=lambda:self.now)
        for n in ('serial_open_results','serial_tx_results','serial_rx_results'):setattr(a,n,queue.Queue())
        a.ser=SimpleNamespace(is_open=True);a.log=Mock();a.lbl_conn=Mock();a.after=Mock();a.close_serial=Mock();a.drain_serial_frames=Mock()
        a.motor_status_pending=a.motor_rx_pending=False;a.motor_status=Mock();a.motor_armed=Mock();a.motor_armed.get.return_value=True
        a.motor_running=True;a.motor_run_kind='raw';a.motor_tick_generation=9;a.motor_run_can_id=0x1000
        raw=bytes.fromhex('c5 01 f1 00 64 41 20 00 00');raw+=bytes([sum(raw)&255,0x5c]);a.motor_run_raw=raw
        a.motor_left_rpm=Mock();a.motor_right_rpm=Mock();a.motor_accel=Mock()
        a.motor_left_rpm.get.return_value=a.motor_right_rpm.get.return_value='10';a.motor_accel.get.return_value='100'
        a.motor_last_status_request=a.motor_last_rx_request=self.now;a.motor_request_status=Mock();a.motor_request_rx=Mock()
        v=VehicleUI.__new__(VehicleUI);a.vehicle=v;v.app=a;v.result=Mock();v.unlocked=Mock();v.unlocked.get.return_value=True
        v.firmware=SimpleNamespace(flow=SimpleNamespace(busy=False),event=Mock());v.duration=Mock();v.duration.get.return_value='3'
        s=VehicleSession(a.send_frame,a.cancel_pending,v.event,clock=lambda:self.now);v.session=s;self.s=s
        s.status=decode_status(status(mode=1));s.status_at=s.last_tick=self.now;s.lease_until=110.;s.lease_source='legacy';s.heartbeat_at=1000.
        self.clock=patch.object(m.time,'monotonic',side_effect=lambda:self.now);self.clock.start();self.addCleanup(self.clock.stop)
    def submit(self,kind='raw6',fn=0xf1):
        a=self.a
        if kind=='chassis':a.motor_run_kind='chassis';p=b'\2\x64'+struct.pack('<ff',10.,10.);return a.motor_send_payload(p,2,100)
        raw=a.motor_run_raw
        if fn==0xfa:
            raw=bytes.fromhex('c5 01 fa 00 c0 5c');a.motor_running=False
        sub=4 if kind=='raw4' else 6;a.motor_run_can_id=None if sub==4 else 0x1000
        p=bytes([sub,len(raw)])+(struct.pack('<I',0x1000) if sub==6 else b'')+raw
        return a.motor_send_payload(p,sub,fn)
    def expire(self):
        self.now+=.101;port=SimpleNamespace(is_open=False,write=Mock())
        with patch.object(m.time,'monotonic',self.real_monotonic):self.a._serial_tx_worker(7,port,self.a.serial_tx_queue)
        port.write.assert_not_called()
        self.assertEqual(self.a.serial_tx_results.qsize(),1)
    def frames(self):
        return [x for f in self.a.serial_tx_queue.queue if f for x in m.FrameParser().feed(f)]
    def motion_frames(self):
        return [p for cmd,seq,p in self.frames() if cmd==0x30 and (p[0]==2 or p[0] in (4,6) and p[2 if p[0]==4 else 6:][2]==0xf1)]
    def check_stopped(self,seq,old_generation):
        self.a.poll();self.a.motor_tick(old_generation)
        self.a.close_serial.assert_not_called()
        self.assertFalse(self.a.motor_running);self.assertIsNone(self.a.motor_run_kind);self.assertIsNone(self.a.motor_run_raw)
        self.assertGreater(self.a.motor_tick_generation,old_generation);self.assertEqual(self.s.lease_until,0);self.assertIsNone(self.s.lease_source)
        self.assertNotIn(seq,self.a.pending);self.assertNotIn(seq,self.a._pending_since);self.assertEqual(self.motion_frames(),[])
        self.assertTrue(any(cmd==0x40 and p==b'\3' for cmd,_,p in self.frames()))
        self.assertFalse(any(c.args[0]==100 for c in self.a.after.call_args_list))
    def test_expired_raw4_never_retries_after_congestion_clears(self):
        seq=self.submit('raw4');self.expire();self.check_stopped(seq,9)
    def test_expired_raw6_never_retries_after_congestion_clears(self):
        seq=self.submit();self.expire();self.check_stopped(seq,9)
    def test_expired_chassis_speed_revokes_repeat_and_lease(self):
        seq=self.submit('chassis');self.expire();self.check_stopped(seq,9)
    def test_expired_enable_without_vehicle_job_revokes_lease(self):
        seq=self.submit(fn=0xfa);self.expire();self.check_stopped(seq,9)
    def test_expired_one_shot_revokes_lease_even_without_repeat(self):
        seq=self.submit();self.a.motor_running=False;self.expire();self.check_stopped(seq,9)
    def test_vehicle_job_expiration_still_calls_callback_and_halts(self):
        cb=Mock();seq=self.s.request(b'\x13'+bytes(24),cb);self.expire();self.check_stopped(seq,9)
        self.assertEqual(cb.call_count,1);self.assertIn('100ms',str(cb.call_args.args[1]))
    def test_old_connection_event_does_not_touch_current_lease(self):
        seq=self.submit();self.a.serial_tx_queue.get_nowait();self.a.serial_tx_results.put((6,TxExpired(seq,generation=0)))
        self.a.poll();self.assertEqual(self.s.lease_until,110.);self.assertTrue(self.a.motor_running);self.assertIn(seq,self.a.pending)
    def test_obsolete_generation_cleans_own_context_not_new_lease(self):
        seq=self.submit();self.expire();self.a.send_frame(0x40,b'\3',('vehicle',b'\3'))
        self.a.poll();self.assertEqual(self.s.lease_until,110.);self.assertTrue(self.a.motor_running)
        self.assertNotIn(seq,self.a.pending);self.assertNotIn(seq,self.a._pending_since)
        self.now+=.4;self.a.poll();self.assertEqual(self.s.lease_until,110.)
    def test_old_expiry_does_not_cancel_reused_seq_owned_by_new_generation(self):
        seq=self.submit();self.a.serial_tx_queue.get_nowait();self.a._tx_control_generation=1
        self.a.pending[seq]=('motor_cmd',6,0xf1,1);self.a.serial_tx_results.put((7,TxExpired(seq,generation=0)))
        self.a.poll();self.assertEqual(self.s.lease_until,110.);self.assertEqual(self.a.pending[seq][3],1)
    def test_unknown_expiry_does_not_halt_unrelated_current_control(self):
        self.a.serial_tx_results.put((7,TxExpired(99,generation=0)));self.a.poll()
        self.assertEqual(self.s.lease_until,110.);self.assertTrue(self.a.motor_running)
    def test_old_generation_housekeeping_timeout_cannot_halt_new_lease(self):
        seq=self.submit();self.a.serial_tx_queue.get_nowait();self.a._tx_control_generation=1;self.now+=.401
        self.a.poll();self.assertNotIn(seq,self.a.pending);self.assertEqual(self.s.lease_until,110.);self.assertTrue(self.a.motor_running)
    def test_readonly_motor_timeout_does_not_halt_current_control(self):
        seq=self.a.motor_send_payload(bytes.fromhex('04 05 c5 01 29 ef 5c'),4,0x29);self.a.serial_tx_queue.get_nowait();self.now+=.401
        self.a.poll();self.assertNotIn(seq,self.a.pending);self.assertEqual(self.s.lease_until,110.);self.assertTrue(self.a.motor_running)
    def test_config_write_survives_stop_while_expired_motor_cannot_retry(self):
        seq=self.submit();self.expire();cfg=self.a.send_frame(1,b'config',('echo',));self.check_stopped(seq,9)
        self.assertIn(cfg,self.a.pending);self.assertIn(cfg,self.a._seq_tx_pending)
        f=self.frames();self.assertEqual(f[0][0:3:2],(0x40,b'\3'));self.assertEqual(f[1][2],b'config')
    def test_motor_context_records_stop_generation(self):
        seq=self.submit();self.assertEqual(self.a.pending[seq],('motor_cmd',6,0xf1,0));self.assertNotIn(seq,self.s.jobs)
    def test_multiple_expirations_do_not_leave_late_legacy_timeout(self):
        a=self.submit();b=self.submit('raw4');self.now+=.101;port=SimpleNamespace(is_open=False,write=Mock())
        with patch.object(m.time,'monotonic',self.real_monotonic):self.a._serial_tx_worker(7,port,self.a.serial_tx_queue)
        port.write.assert_not_called();self.assertEqual(self.a.serial_tx_results.qsize(),2)
        self.a.poll();self.a.motor_tick(9);self.assertFalse(self.a.motor_running);self.assertEqual(self.s.lease_until,0)
        self.assertNotIn(a,self.a.pending);self.assertNotIn(b,self.a.pending);self.assertEqual(self.motion_frames(),[])

if __name__=='__main__':unittest.main()
