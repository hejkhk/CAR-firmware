"""PR #2: receipt deadlines and the real UI/serial callback ordering, no hardware."""
import queue
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from vehicle_session import VehicleSession
from pc_vqf_module import App
from vehicle_ui import VehicleUI
from test_vehicle import Clock, status


class ReceiptDeadlineTests(unittest.TestCase):
    def setup_session(self):
        clock = Clock()
        sent, events, callbacks = [], [], []
        app = App.__new__(App)
        app.pending = {}
        app.serial_open_token = 7
        app.serial_rx_frames = queue.Queue(maxsize=512)
        app.log = lambda *args: None
        def send(cmd, payload, context):
            seq = len(sent)
            sent.append((cmd, payload, context))
            app.pending[seq] = context
            return seq
        session = VehicleSession(send, lambda seq: app.pending.pop(seq, None),
                                 lambda *args: events.append(args), clock)
        app.vehicle = SimpleNamespace(session=session)
        seq = session.request(b'\1')
        self.assertTrue(session.receive(0xC0, seq, status()))
        session.start_lease(10, 'test')
        seq = session.request(b'\5' + struct.pack('<I', 1),
                              lambda *args: callbacks.append(args), timeout=.22)
        return app, session, seq, clock, sent, events, callbacks

    def test_on_time_receipt_after_dispatch_deadline(self):
        _, s, seq, clock, sent, events, cb = self.setup_session()
        clock.t = 10.225
        self.assertTrue(s.receive(0xC0, seq, b'\0\5', received_at=10.219))
        self.assertTrue(s.lease_until)
        self.assertEqual(cb, [(b'\0\5', None)])
        self.assertFalse(any(p == b'\3' for _, p, _ in sent))
        self.assertNotIn(('timeout', 5), events)

    def test_deadline_receipt_is_inclusive_despite_dispatch_delay(self):
        _, s, seq, clock, _, _, _ = self.setup_session()
        deadline = s.jobs[seq][1]
        clock.t = deadline + .006
        self.assertTrue(s.receive(0xC0, seq, b'\0\5', received_at=deadline))

    def test_late_receipt_still_stops(self):
        _, s, seq, clock, sent, _, _ = self.setup_session()
        clock.t = 10.225
        self.assertFalse(s.receive(0xC0, seq, b'\0\5', received_at=10.221))
        self.assertFalse(s.lease_until)
        self.assertEqual(sent[-1][1], b'\3')

    def test_invalid_receipt_and_old_queue_still_stop(self):
        for stamp in (float('nan'), float('inf'), 10.226, 9.9):
            with self.subTest(stamp=stamp):
                _, s, seq, clock, _, _, _ = self.setup_session()
                clock.t = 10.225
                self.assertFalse(s.receive(0xC0, seq, b'\0\5', received_at=stamp))
                self.assertFalse(s.lease_until)

    def test_ui_pause_is_not_cured_by_on_time_heartbeat(self):
        _, s, seq, clock, sent, _, _ = self.setup_session()
        clock.t = 10.26
        self.assertFalse(s.receive(0xC0, seq, b'\0\5', received_at=10.219))
        self.assertFalse(s.lease_until)
        self.assertEqual(sent[-1][1], b'\3')

    def test_absolute_lease_expiry_is_not_extended(self):
        _, s, seq, clock, _, _, _ = self.setup_session()
        s.lease_until = 10.224
        clock.t = 10.225
        self.assertFalse(s.receive(0xC0, seq, b'\0\5', received_at=10.219))
        self.assertFalse(s.lease_until)

    def test_status_expiry_still_stops_before_control_callback(self):
        _, s, seq, clock, _, _, _ = self.setup_session()
        s.status_at = 8
        clock.t = 10.225
        self.assertFalse(s.receive(0xC0, seq, b'\0\5', received_at=10.219))
        self.assertFalse(s.lease_until)

    def test_missing_response_times_out_without_grace_extension(self):
        _, s, seq, clock, sent, _, _ = self.setup_session()
        clock.t = 10.225
        s.tick()
        self.assertNotIn(seq, s.jobs)
        self.assertFalse(s.lease_until)
        self.assertEqual(sent[-1][1], b'\3')

    def test_vehicle_tick_drains_queued_reply_before_expiry(self):
        app, s, seq, clock, sent, events, cb = self.setup_session()
        clock.t = 10.225
        app.serial_rx_frames.put((7, 10_219_000, 0xC0, seq, b'\0\5'))
        app.f407_check_sync_freshness = lambda now: None
        app.after = lambda *args: None
        panel = SimpleNamespace(app=app, session=s, arm_diag_until=0,
                                versions=Mock(),version_text=Mock(),
                                unlocked=SimpleNamespace(get=lambda: True),
                                online=False, render_at=100,
                                result=SimpleNamespace(set=lambda x: None))
        panel.tick = lambda: None
        with patch('time.monotonic', return_value=clock.t), \
             patch('time.perf_counter_ns', return_value=10_225_000_000):
            VehicleUI.tick(panel)
        self.assertEqual(cb, [(b'\0\5', None)])
        self.assertTrue(s.lease_until)
        self.assertNotIn(('timeout', 5), events)
        self.assertFalse(any(p == b'\3' for _, p, _ in sent))

    def test_tick_drains_full_existing_queue_not_only_first_128(self):
        app, s, seq, clock, _, _, cb = self.setup_session()
        clock.t = 10.225
        for _ in range(511):
            app.serial_rx_frames.put((6, 10_219_000, 0xC0, seq, b'\0\5'))
        app.serial_rx_frames.put((7, 10_219_000, 0xC0, seq, b'\0\5'))
        with patch('time.perf_counter_ns', return_value=10_225_000_000):
            self.assertTrue(app.drain_serial_frames())
        s.tick()
        self.assertEqual(cb, [(b'\0\5', None)])
        self.assertTrue(s.lease_until)

    def test_stale_connection_reply_cannot_complete_job(self):
        app, s, seq, clock, _, _, cb = self.setup_session()
        clock.t = 10.225
        app.serial_rx_frames.put((6, 10_219_000, 0xC0, seq, b'\0\5'))
        with patch('time.perf_counter_ns', return_value=10_225_000_000):
            app.drain_serial_frames()
        s.tick()
        self.assertFalse(s.lease_until)
        self.assertIsNone(cb[0][0])

    def test_invalid_shape_keeps_job_then_real_reply_completes_once(self):
        _, s, seq, clock, _, _, cb = self.setup_session()
        clock.t = 10.225
        self.assertFalse(s.receive(0xC0, seq, b'\0\5\0', received_at=10.219))
        self.assertIn(seq, s.jobs)
        self.assertTrue(s.receive(0xC0, seq, b'\0\5', received_at=10.219))
        self.assertFalse(s.receive(0xC0, seq, b'\0\5', received_at=10.219))
        self.assertEqual(len(cb), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
