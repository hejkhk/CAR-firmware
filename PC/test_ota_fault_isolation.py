"""Fault injection at the real polling/open-worker boundaries; no physical IO."""
import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import pc_vqf_module as m
from test_firmware_usb_reconnect import ID,port

class PollFaultTests(unittest.TestCase):
    def app(self):
        a=m.App.__new__(m.App);a.serial_open_token=7;a.serial_opening=False
        a.serial_open_results=queue.Queue();a.serial_tx_results=queue.Queue();a.serial_rx_results=queue.Queue()
        a.ser=SimpleNamespace(is_open=True);a.close_serial=Mock();a.log=Mock();a.after=Mock()
        a.drain_serial_frames=Mock(return_value=True);a._handle_application_failure=Mock()
        a._handle_serial_failure=Mock();a._pending_since={};a.pending={}
        a.motor_status_pending=False;a.motor_rx_pending=False
        return a
    def test_ui_typeerror_does_not_disconnect_healthy_port(self):
        a=self.app();a.drain_serial_frames.side_effect=TypeError('callback changed status')
        a.poll();a.close_serial.assert_not_called();a._handle_application_failure.assert_called_once();a.after.assert_called_once()
    def test_worker_typeerror_is_not_reported_as_io_failure(self):
        for name in ('serial_rx_results','serial_tx_results'):
            a=self.app();getattr(a,name).put((7,TypeError('internal codec')))
            a.poll();a._handle_serial_failure.assert_not_called();a._handle_application_failure.assert_called_once()
    def test_real_io_error_keeps_transport_failure_path(self):
        a=self.app();error=OSError('device removed');a.serial_rx_results.put((7,error))
        a.poll();a._handle_serial_failure.assert_called_once();a._handle_application_failure.assert_not_called()

class ReconnectAttemptTests(unittest.TestCase):
    def app(self):
        a=m.App.__new__(m.App);a.serial_open_token=7;a.serial_opening=True;a.serial_open_deadline=5
        a.serial_open_results=queue.Queue();a.serial_tx_results=queue.Queue();a.serial_rx_results=queue.Queue()
        a.ser=None;a.log=Mock();a.close_serial=Mock();a.after=Mock();a.btn_conn=Mock();a.lbl_conn=Mock()
        a.drain_serial_frames=Mock(return_value=True);a._pending_since={};a.pending={}
        a.motor_status_pending=False;a.motor_rx_pending=False
        a.vehicle=SimpleNamespace(firmware=SimpleNamespace(progress=Mock(),flow=SimpleNamespace(generation=3,awaiting_install=True)))
        t=dict(flow=a.vehicle.firmware.flow,generation=3,identity=ID,port='COM8',deadline=130.)
        a._firmware_reconnect=t;return a,t
    def test_five_second_attempt_timeout_preserves_total_ticket(self):
        a,t=self.app()
        with patch.object(m.time,'monotonic',return_value=6),patch.object(m.time,'perf_counter',return_value=106),patch.object(m.messagebox,'showerror') as err:a.poll()
        self.assertIs(a.__dict__.get('_firmware_reconnect'),t);self.assertFalse(a.serial_opening)
        self.assertEqual(a.serial_open_token,8);err.assert_not_called()
        self.assertTrue(any(call.args[0]==500 for call in a.after.call_args_list))
    def test_late_candidate_from_timed_out_attempt_is_closed(self):
        a,t=self.app();candidate=SimpleNamespace(close=Mock())
        with patch.object(m.time,'monotonic',return_value=6),patch.object(m.time,'perf_counter',return_value=106),patch.object(m.messagebox,'showerror'):a.poll()
        a._finish_serial_open(7,'COM8',candidate,None);candidate.close.assert_called_once();self.assertIsNone(a.ser)
    def worker(self,after):
        a=SimpleNamespace(serial_open_token=7,serial_open_results=queue.Queue())
        reply=m.build_frame(0x81,0xfe,b'STM32-GW?')
        c=SimpleNamespace(reset_input_buffer=Mock(),write=Mock(side_effect=len),in_waiting=len(reply),read=Mock(return_value=reply),close=Mock())
        with patch.object(m.list_ports,'comports',side_effect=[[port()],after]),patch.object(m.serial,'Serial',return_value=c):m.App._serial_open_worker(a,7,'COM8',ID)
        return a.serial_open_results.get_nowait(),c
    def test_identity_changed_after_handshake_rejects_candidate(self):
        result,c=self.worker([port(identity=(0x0483,0x5740,'other-board'))])
        self.assertIsNone(result[2]);self.assertIsInstance(result[3],OSError);c.close.assert_called_once()
    def test_identity_disappeared_after_handshake_rejects_candidate(self):
        result,c=self.worker([]);self.assertIsNone(result[2]);self.assertIsInstance(result[3],OSError);c.close.assert_called_once()
    def test_identity_enumeration_error_after_handshake_rejects_candidate(self):
        result,c=self.worker(OSError('enumeration failed'));self.assertIsNone(result[2]);self.assertIsInstance(result[3],OSError);c.close.assert_called_once()


class SessionAbortTests(unittest.TestCase):
    def session(self):
        from vehicle_session import VehicleSession
        from test_vehicle import Clock,status
        sent=[];c=Clock();event=Mock()
        def send(cmd,p,context):sent.append(p);return len(sent)-1
        s=VehicleSession(send,Mock(),event,c);q=s.request(b'\1');s.receive(0xc0,q,status())
        return s,sent,event
    def test_revoke_motion_and_submit_stop_without_ui_callback(self):
        s,sent,event=self.session();s.start_lease(10,'drive');event.reset_mock()
        self.assertEqual(s.abort_application(),[])
        self.assertEqual(s.lease_until,0);self.assertIsNone(s.status);self.assertEqual(sent[-1],b'\3');event.assert_not_called()
    def test_admitted_chunk_ack_does_not_resume_pipeline_after_abort(self):
        s,sent,event=self.session();callback=Mock();seq=s.request(b'\x41\0\0\0\0x',callback)
        s.stage={'generation':1};s.verified_image={'image':b'x'};s.abort_application();count=len(sent)
        self.assertIn(seq,s.jobs);self.assertIsNone(s.jobs[seq][2]);self.assertIsNone(s.stage);self.assertIsNone(s.verified_image)
        self.assertTrue(s.receive(0xc0,seq,b'\0\x41'));self.assertEqual(len(sent),count);callback.assert_not_called()
    def test_bad_forget_callback_still_submits_stop(self):
        s,sent,event=self.session();s.request(b'\x15');s.forget.side_effect=KeyError('broken cancel view')
        errors=s.abort_application();self.assertEqual(sent[-1],b'\3');self.assertTrue(errors);self.assertIsNone(s.status)
    def test_failed_stop_is_reported_without_reauthorizing(self):
        s,sent,event=self.session();s.start_lease(10,'drive');s.send=Mock(side_effect=OSError('queue unavailable'))
        errors=s.abort_application();self.assertEqual(s.lease_until,0);self.assertIsNone(s.status);self.assertIn('STOP submission',errors[-1])

class RealDispatchIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a=m.App();cls.a.withdraw()
    @classmethod
    def tearDownClass(cls):
        cls.a.ser=None
        for job in cls.a.tk.call('after','info'): cls.a.after_cancel(job)
        cls.a.destroy()
    def setUp(self):
        from tx_scheduler import TxQueue
        a=self.a;a.ser=SimpleNamespace(is_open=True);a.serial_tx_queue=TxQueue(maxsize=128)
        a._seq_tx_pending=set();a._seq_quarantine_until={};a.pending.clear();a._pending_since.clear()
        a.vehicle.session.jobs.clear();a.vehicle.session.status=None;a.vehicle.session.lease_until=0
        a.vehicle.firmware.flow.phase='idle';a.vehicle.firmware.flow.install_authorization=None
        a.__dict__.pop('_last_application_fault',None);a.__dict__.pop('_application_errors',None)
        while not a.serial_rx_frames.empty():a.serial_rx_frames.get_nowait()
    def tearDown(self):
        self.a.ser=None;self.a.serial_tx_queue=None;self.a.vehicle.session.disconnect()
    def inject(self):
        import time
        from test_vehicle import status
        def broken_view(p,e):raise KeyError('deliberate callback fault')
        s=self.a.vehicle.session;seq=s.request(b'\1',broken_view)
        self.a.serial_rx_frames.put((self.a.serial_open_token,time.perf_counter_ns()//1000,0xc0,seq,status()))
        self.a.drain_serial_frames()
    def test_actual_response_callback_fault_keeps_port_and_revokes_control(self):
        a=self.a;a.vehicle.unlocked.set(True);a.motor_running=True
        a.drive_ui.active=True;a.motor_armed.set(True)
        with patch.object(a,'close_serial') as close:self.inject()
        close.assert_not_called();self.assertTrue(a.ser.is_open);self.assertFalse(a.motor_running)
        self.assertFalse(a.drive_ui.active);self.assertFalse(a.motor_armed.get());self.assertFalse(a.vehicle.unlocked.get())
        self.assertIsNone(a.vehicle.session.status);self.assertEqual(a.vehicle.session.lease_until,0)
        self.assertTrue(a.vehicle.session.has(3));self.assertIn('broken_view',a._application_errors[-1]['traceback'])
    def test_route_capture_before_application_stop(self):
        a=self.a;r=a.route_ui;r.active=True;r.stop_cause=None
        r.run_connection=a.serial_open_token;r.run_transport='USB';a.traffic_log.clear()
        session=a.vehicle.session;abort=session.abort_application
        def check_capture():
            self.assertFalse(r.active)
            self.assertIn('上位机异常',a.traffic_log.snapshot()['route_stop']['reason'])
            return abort()
        with patch.object(session,'abort_application',side_effect=check_capture):self.inject()
        self.assertTrue(session.has(3));self.assertFalse(a._application_errors[-1]['cleanup_errors'])
    def test_route_capture_before_transport_close(self):
        a=self.a;r=a.route_ui;r.active=True;r.stop_cause=None
        r.run_connection=a.serial_open_token;r.run_transport='WiFi';a.traffic_log.clear()
        a.ser._car_wifi=True;a.__dict__.pop('_serial_error_token',None)
        def check_capture():
            self.assertFalse(r.active)
            self.assertIn('通信中断',a.traffic_log.snapshot()['route_stop']['reason'])
        with patch.object(a,'close_serial',side_effect=check_capture) as close,patch.object(m.messagebox,'showerror'):
            a._handle_serial_failure('RX',OSError('deliberate disconnect'));close.assert_called_once_with()
    def test_broken_error_view_does_not_prevent_stop(self):
        a=self.a;c=a.vehicle.firmware;c.flow.phase='upload';c.flow.install_authorization=('old',)
        with patch.object(a,'log',side_effect=TypeError('log widget broken')),patch.object(c,'render',side_effect=AttributeError('view broken')):
            self.inject()
        self.assertEqual(c.flow.phase,'error');self.assertIsNone(c.flow.install_authorization)
        self.assertTrue(a.vehicle.session.has(3));self.assertGreaterEqual(len(a._application_errors[-1]['cleanup_errors']),2)
    def test_activation_callback_fault_keeps_install_unknown_and_does_not_replay(self):
        a=self.a;c=a.vehicle.firmware;c.flow.phase='activate';c.flow.wait_started=None;c.flow.install_authorization=('old',)
        self.inject();self.assertEqual(c.flow.phase,'unknown');self.assertTrue(c.flow.awaiting_install)
        self.assertIsNone(c.flow.install_authorization)
        self.assertFalse(any(j[0][0] in (0x40,0x41,0x42,0x43) for j in a.vehicle.session.jobs.values()))
    def test_repeated_fault_is_bounded_without_stop_flood(self):
        a=self.a
        with patch.object(m.time,'perf_counter',return_value=100):
            for _ in range(20):a._handle_application_failure('same view',TypeError('repeat'))
        self.assertEqual(len(a._application_errors),1);self.assertEqual(a._application_errors[0]['repeats'],19)
        self.assertEqual(sum(j[0]==b'\3' for j in a.vehicle.session.jobs.values()),1)

class ExtraUsbRaces(unittest.TestCase):
    def test_expired_open_does_not_reset_buffer_or_send_echo(self):
        a=SimpleNamespace(serial_open_token=7,serial_open_results=queue.Queue())
        c=SimpleNamespace(reset_input_buffer=Mock(),write=Mock(),close=Mock())
        def delayed(*args,**kwargs):a.serial_open_token=8;return c
        with patch.object(m.list_ports,'comports',return_value=[port()]),patch.object(m.serial,'Serial',side_effect=delayed):
            m.App._serial_open_worker(a,7,'COM8',ID)
        c.close.assert_called_once();c.write.assert_not_called();c.reset_input_buffer.assert_not_called()
    def test_post_handshake_duplicate_identity_is_rejected(self):
        result,c=ReconnectAttemptTests().worker([port(),port('COM11')])
        self.assertIsNone(result[2]);c.close.assert_called_once()
    def test_second_drop_does_not_extend_total_recovery_deadline(self):
        from test_firmware_usb_reconnect import FirmwareUsbReconnectTests
        a=FirmwareUsbReconnectTests().app();flow=a.vehicle.firmware.flow
        flow.wait_started=80;flow.usb_reconnect_deadline=120
        with patch.object(m.time,'perf_counter',return_value=110),patch.object(m.messagebox,'showerror') as err:
            a._handle_serial_failure('RX',OSError('second drop'))
        err.assert_not_called();self.assertEqual(a._firmware_reconnect['deadline'],120)
        self.assertTrue(flow.awaiting_install)
    def test_expired_total_window_does_not_restart_after_second_drop(self):
        from test_firmware_usb_reconnect import FirmwareUsbReconnectTests
        a=FirmwareUsbReconnectTests().app();flow=a.vehicle.firmware.flow
        flow.wait_started=80;flow.usb_reconnect_deadline=120
        with patch.object(m.time,'perf_counter',return_value=121),patch.object(m.messagebox,'showerror') as err:a._handle_serial_failure('RX',OSError('late drop'))
        err.assert_called_once();self.assertNotIn('_firmware_reconnect',a.__dict__)
    def test_flow_changed_while_open_was_pending_rejects_candidate(self):
        a,t=ReconnectAttemptTests().app();c=SimpleNamespace(close=Mock(),_car_usb_identity=ID)
        a.vehicle.firmware.flow.generation+=1
        a._finish_serial_open(7,'COM8',c,None);c.close.assert_called_once();self.assertIsNone(a.ser)
        self.assertNotIn('_firmware_reconnect',a.__dict__)

if __name__=='__main__':unittest.main()
