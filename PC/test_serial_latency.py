"""后台读、UI排队与诊断节流边界；此文件不打开真实COM。"""
import queue
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pc_vqf_module as m


class RxTests(unittest.TestCase):
    def app(self):
        return SimpleNamespace(serial_open_token=7, serial_rx_frames=queue.Queue(512),
                               serial_rx_results=queue.Queue(),
                               vehicle=SimpleNamespace(inbox=SimpleNamespace(offer=Mock())))

    def serial(self, data, waiting=0):
        s = SimpleNamespace(is_open=True, in_waiting=waiting, sizes=[])
        remaining = bytearray(data)
        def read(size):
            s.sizes.append(size)
            result = bytes(remaining[:size]); del remaining[:size]
            if not remaining: s.is_open = False
            return result
        s.read = read
        return s

    def run_rx(self, a, s):
        with patch.object(m.time, 'sleep', side_effect=AssertionError('RX must wait in read, not sleep')):
            m.App._serial_rx_worker(a, 7, s)

    def test_zero_in_waiting_reads_first_byte_instead_of_sleeping(self):
        a = self.app(); s = self.serial(m.build_frame(0x81, 42, b'hi'))
        self.run_rx(a, s)
        self.assertFalse(a.serial_rx_frames.empty(), 'first byte must wake a blocking read')
        token, stamp, cmd, seq, p = a.serial_rx_frames.get_nowait()
        self.assertEqual((token, cmd, seq, p), (7, 0x81, 42, b'hi'))
        self.assertGreater(stamp, 0); self.assertEqual(set(s.sizes), {1})
        self.assertTrue(a.serial_rx_results.empty())

    def test_empty_timeout_is_not_a_frame_or_disconnect(self):
        a = self.app(); s = SimpleNamespace(is_open=True, in_waiting=0)
        reads = []
        def read(n):
            reads.append(n)
            if len(reads) == 2: s.is_open = False
            return b'' if len(reads) == 1 else m.build_frame(0x81, 9, b'ok')
        s.read = read; self.run_rx(a, s)
        self.assertEqual(reads, [1, 1]); self.assertEqual(a.serial_rx_frames.qsize(), 1)
        self.assertTrue(a.serial_rx_results.empty())

    def test_cached_batch_is_bounded_and_keeps_read_completion_stamp(self):
        a = self.app(); s = self.serial(m.build_frame(0x81, 9, b'ok'), waiting=10000)
        with patch.object(m.time, 'perf_counter_ns', return_value=123456789000):
            self.run_rx(a, s)
        self.assertEqual(s.sizes, [4096])
        self.assertEqual(a.serial_rx_frames.get_nowait()[:2], (7, 123456789))

    def test_bad_crc_then_fragmented_good_frame(self):
        bad = bytearray(m.build_frame(0x81, 8, b'bad')); bad[-1] ^= 1
        a = self.app(); s = self.serial(bad + m.build_frame(0x81, 9, b'good'))
        self.run_rx(a, s); self.assertEqual(a.serial_rx_frames.qsize(), 1)
        self.assertEqual(a.serial_rx_frames.get_nowait()[3:], (9, b'good'))

    def test_telemetry_keeps_connection_token_and_receive_stamp(self):
        a = self.app(); s = self.serial(m.build_frame(0xE0, 0, b'\x01\x01'))
        with patch.object(m.time, 'perf_counter_ns', return_value=1234000): self.run_rx(a, s)
        a.vehicle.inbox.offer.assert_called_once_with(7, 1234, b'\x01\x01')
        self.assertTrue(a.serial_rx_frames.empty())

    def test_queue_overflow_reports_failure_not_silent_loss(self):
        a = self.app(); a.serial_rx_frames = queue.Queue(1); a.serial_rx_frames.put(None)
        s = self.serial(m.build_frame(0x81, 9, b'ok'), waiting=100)
        self.run_rx(a, s); token, error = a.serial_rx_results.get_nowait()
        self.assertEqual(token, 7); self.assertIsInstance(error, BufferError)

    def test_old_connection_worker_exits_without_read(self):
        a = self.app(); a.serial_open_token = 8
        s = self.serial(b'ignored'); self.run_rx(a, s)
        self.assertFalse(s.sizes); self.assertTrue(a.serial_rx_results.empty())

    def test_close_during_read_error_does_not_poison_new_connection(self):
        a = self.app(); s = SimpleNamespace(is_open=True, in_waiting=0)
        def read(_):
            a.serial_open_token = 8
            raise OSError('cancelled old read')
        s.read = read; self.run_rx(a, s)
        self.assertTrue(a.serial_rx_results.empty())
        self.assertEqual(a.serial_open_token, 8)

    def test_successful_old_read_does_not_overwrite_new_connection_inbox(self):
        a = self.app(); s = SimpleNamespace(is_open=True, in_waiting=0)
        def read(_):
            a.serial_open_token = 8; s.is_open = False
            return m.build_frame(0xE0, 0, b'\x01\x01')
        s.read = read; self.run_rx(a, s)
        a.vehicle.inbox.offer.assert_not_called()
        self.assertTrue(a.serial_rx_frames.empty())

    def test_handshake_configures_bounded_blocking_read_after_echo(self):
        a = SimpleNamespace(serial_open_results=queue.Queue())
        s = SimpleNamespace(in_waiting=999, timeout=0, reset_input_buffer=Mock(),
                            write=Mock(), close=Mock())
        s.read = lambda _: m.build_frame(m.RSP_ECHO, 0xFE, b'STM32-GW?')
        with patch.object(m.serial, 'Serial', return_value=s): m.App._serial_open_worker(a, 7, 'FAKE')
        token, port, candidate, error = a.serial_open_results.get_nowait()
        self.assertEqual((token, port), (7, 'FAKE')); self.assertIsNone(error)
        self.assertIs(candidate, s); self.assertAlmostEqual(s.timeout, .02)
        s.close.assert_not_called()


class TextTests(unittest.TestCase):
    def test_unchanged_system_text_does_not_repeat_tk_set(self):
        a = m.App.__new__(m.App)
        a.f407_protocol_summary = 'protocol'; a.f407_diag_summary = 'diag'
        a.f407_recovery_diag_summary = 'uart'; a.f407_system_text = Mock()
        a.f407_pps_text = Mock(return_value='PPS locked')
        a.refresh_f407_system_text(); a.refresh_f407_system_text()
        self.assertEqual(a.f407_system_text.set.call_count, 1)
        a.f407_pps_text.return_value = 'PPS expired'
        a.refresh_f407_system_text()
        self.assertEqual(a.f407_system_text.set.call_count, 2)
        self.assertIn('PPS expired', a.f407_system_text.set.call_args[0][0])

    def test_expired_pc_mapping_removes_old_valid_display(self):
        from test_sync_lifetime import SyncLifetimeTests
        a = SyncLifetimeTests().warm(); a.f407_link_text = Mock()
        a.f407_link_text.get.return_value = '全链同步：有效'
        self.assertFalse(a.f407_check_sync_freshness(104))
        a.f407_link_text.set.assert_called()
        self.assertIn('失效', a.f407_link_text.set.call_args[0][0])
        self.assertNotIn('全链同步：有效', a.f407_link_text.set.call_args[0][0])


class ViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ports = patch.object(m.list_ports, 'comports', return_value=[])
        cls.serial = patch.object(m.serial, 'Serial', side_effect=AssertionError('real serial forbidden'))
        cls.ports.start(); cls.serial.start(); cls.a = m.App(); cls.a.withdraw(); cls.a.update()
    @classmethod
    def tearDownClass(cls):
        for timer in cls.a.tk.call('after', 'info'): cls.a.after_cancel(timer)
        cls.a.destroy(); cls.serial.stop(); cls.ports.stop()
    def setUp(self):
        a = self.a; a.f407_pc_sync_valid = True; a.f407_pc_sync_last_good_at = 100
        a.f407_pc_sync_samples = [(200, 0, 100)]; a.f407_minus_pc_us = 0
        a._f407_detail_next = 0
        self.p = bytearray(232); self.p[2:4] = bytes([3, 0x50]); self.p[94] = 6
        struct.pack_into('<4f', self.p, 32, 1, 0, 0, 0)
        struct.pack_into('<3f', self.p, 96, 1, 1, 1)
    def render(self, now=100, fresh=True, source=1_000_000):
        with patch.object(m.time, 'monotonic', return_value=now), patch.object(m.time, 'perf_counter_ns', return_value=1_100_000_000):
            self.a.update_f407_pose_view(self.p, 0, fresh, 15000, 200, True, source, 5000)
    def test_age_labels_separate_device_queue_and_total_age(self):
        self.render(); text = self.a.f407_link_text.get()
        self.assertIn('F407缓存年龄：10.00 ms', text)
        self.assertIn('PC排队：5.00 ms', text)
        self.assertIn('PC采样总年龄：100.00 ms', text)
    def test_details_throttled_but_angles_and_sample_mapping_update(self):
        self.render(); old = self.a.f407_health.get()
        struct.pack_into('<I', self.p, 8, 999); struct.pack_into('<f', self.p, 48, .2)
        self.render(100.01, source=1_010_000)
        self.assertEqual(self.a.f407_health.get(), old)
        self.assertEqual(self.a.f407_sample_pc_us, 1_010_000)
        self.assertIn('+11.46', self.a.f407_vars['roll'].get())
        self.render(100.11, source=1_020_000)
        self.assertNotEqual(self.a.f407_health.get(), old)
    def test_freshness_change_bypasses_text_throttle(self):
        self.render(); self.render(100.01, fresh=False)
        self.assertIn('缓存：过期', self.a.f407_link_text.get())
    def test_sensor_fault_bypasses_text_throttle(self):
        self.render(); self.p[2] |= 0x20; self.render(100.01)
        self.assertIn('I2C故障', self.a.f407_status.get())


if __name__ == '__main__': unittest.main()
