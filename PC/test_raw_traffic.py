"""原始日志离线验收；真实COM/电机/烧录均禁止。"""
import json
from pathlib import Path
import queue
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import pc_vqf_module as m
from raw_traffic import TrafficBuffer, export_snapshot, format_row


class BufferTests(unittest.TestCase):
    def test_bytes_direction_and_mutable_input_copy(self):
        b = TrafficBuffer(); data = bytearray(b'\xaa\x55\x00')
        b.record('RX', 7, data); data[0] = 0
        b.written(8, b'\x01\x02\x03', 2)
        rows = b.snapshot()['rows']
        self.assertEqual([(r['direction'], r['connection'], r['data']) for r in rows],
                         [('RX', 7, b'\xaa\x55\x00'), ('TX', 8, b'\x01\x02')])
        self.assertIn('AA 55 00', format_row(rows[0]))

    def test_pause_clear_resume_and_empty(self):
        b = TrafficBuffer(); b.record('RX', 1, b'old'); b.set_enabled(False)
        b.record('TX', 1, b'ignored'); b.record('RX', 1, b'')
        self.assertEqual(len(b.snapshot()['rows']), 1)
        b.clear(); self.assertFalse(b.snapshot()['rows']); self.assertFalse(b.drain()[0])
        b.record('RX', 2, b'off'); self.assertFalse(b.snapshot()['rows'])
        b.set_enabled(True); b.record('RX', 2, b'new')
        self.assertEqual([r['data'] for r in b.snapshot()['rows']], [b'new'])

    def test_large_block_exact_reconstruction(self):
        b = TrafficBuffer(); data = bytes(range(256))*16; b.record('RX', 1, data)
        rows = b.snapshot()['rows']
        self.assertEqual(len(rows), 16); self.assertEqual(b''.join(r['data'] for r in rows), data)
        self.assertEqual([r['offset'] for r in rows], list(range(0, 4096, 256)))

    def test_bounded_history_pending_and_drain(self):
        b = TrafficBuffer()
        for i in range(2000): b.record(('TX', 'RX')[i%2], 1, b'x')
        snap = b.snapshot(); self.assertEqual(len(snap['rows']), 1024)
        self.assertEqual(snap['dropped'], {'TX': 488, 'RX': 488})
        self.assertEqual(snap['display_drops'], 976)
        rows, stats = b.drain(); self.assertEqual(len(rows), 32); self.assertEqual(stats['pending'], 992)

    def test_concurrent_capture_snapshot_and_clear(self):
        b = TrafficBuffer()
        def produce(direction):
            for i in range(2000): b.record(direction, 1, bytes([i%256]))
        workers = [threading.Thread(target=produce, args=(d,)) for d in ('TX', 'RX')]
        for worker in workers: worker.start()
        for _ in range(30):
            snap = b.snapshot(); self.assertLessEqual(len(snap['rows']), 1024); b.clear()
        for worker in workers: worker.join()
        ids = [r['id'] for r in b.snapshot()['rows']]
        self.assertEqual(ids, sorted(set(ids)))

    def test_export_exact_bytes_and_error_metadata(self):
        b = TrafficBuffer(); b.record('TX', 3, b'\0\xff', 'write_error', 'timeout')
        b.record('RX', 3, b'\xaa\x55')
        snap = b.snapshot()
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)/'log.jsonl'; export_snapshot(p, snap)
            rows = [json.loads(line) for line in p.read_text('utf-8').splitlines()]
            self.assertEqual(rows[0]['schema'], 'CAR-raw-serial-v1')
            self.assertEqual(rows[1]['hex'], '00 FF'); self.assertEqual(rows[1]['status'], 'write_error')
            self.assertEqual(rows[2]['hex'], 'AA 55')
            with self.assertRaises(OSError): export_snapshot(directory, snap)
        self.assertIsInstance(snap['rows'][0]['data'], bytes)

    def test_unknown_or_zero_write_not_claimed_sent(self):
        b = TrafficBuffer()
        for n in (None, 0, -1, 10): b.written(1, b'xx', n)
        self.assertEqual(b.snapshot()['rows'], [])

    def test_route_stop_export_retains_pre_and_post_after_history_rolls(self):
        b=TrafficBuffer();base=10_000_000_000
        with patch('raw_traffic.time.perf_counter_ns',return_value=base-2_000_000_001) as mono:
            b.record('RX',7,b'too-old')
            mono.return_value=base-1
            b.record('RX',7,b'pre');b.record('RX',8,b'other-pre')
            mono.return_value=base
            b.mark_route_stop(7,'PC：心跳应答超时',{'transport':'WiFi'})
            b.record('TX',7,b'STOP','written')
            mono.return_value=base+4_000_000_000
            b.record('RX',7,b'ack');b.record('RX',8,b'other-post')
            mono.return_value+=1
            for _ in range(b.LIMIT+1):
                b.record('RX',7,b'new');b.record('TX',7,b'new')
        snap=b.snapshot();incident=snap['route_stop']
        self.assertEqual((incident['pre_rows'],incident['post_rows']),(1,2))
        self.assertEqual([r['data'] for r in snap['rows'][:3]],[b'pre',b'STOP',b'ack'])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'stop.jsonl';export_snapshot(path,snap)
            with path.open(encoding='utf-8') as log:
                self.assertEqual(json.loads(log.readline())['route_stop'],incident)
        b.clear();self.assertIsNone(b.snapshot()['route_stop'])


class WorkerTests(unittest.TestCase):
    def app(self):
        return SimpleNamespace(serial_open_token=7, traffic_log=TrafficBuffer(),
            serial_rx_frames=queue.Queue(512), serial_rx_results=queue.Queue(),
            serial_tx_results=queue.Queue(), vehicle=SimpleNamespace(inbox=SimpleNamespace(offer=Mock())))

    def test_tx_records_only_actual_writes_not_cancelled_queue(self):
        a = self.app(); q = queue.Queue(); f = m.build_frame(1, 4, b'ab'); q.put(f); q.put(None)
        port = SimpleNamespace(is_open=True, write=Mock(return_value=len(f)))
        m.App._serial_tx_worker(a, 7, port, q)
        self.assertEqual(a.traffic_log.snapshot()['rows'][0]['data'], f)
        self.assertEqual(a.traffic_log.snapshot()['rows'][0]['status'], 'written')
        a.traffic_log.clear(); q.put(f); q.put(None); a.serial_open_token = 8
        m.App._serial_tx_worker(a, 7, port, q)
        self.assertEqual(a.traffic_log.snapshot()['rows'], [])

    def test_tx_failure_is_explicit_attempt_not_success(self):
        a = self.app(); q = queue.Queue(); f = m.build_frame(1, 5, b'test'); q.put(f)
        port = SimpleNamespace(is_open=True, write=Mock(side_effect=OSError('timeout')))
        m.App._serial_tx_worker(a, 7, port, q)
        row = a.traffic_log.snapshot()['rows'][0]
        self.assertEqual((row['status'], row['data']), ('write_error', f))
        self.assertFalse(a.serial_tx_results.empty())

    def test_rx_all_bytes_before_parser_and_telemetry_coalescing(self):
        a = self.app(); frame = m.build_frame(0x81, 9, b'ok')
        bad = bytearray(frame); bad[-1] ^= 1
        data = b'\0'+bad+frame+m.build_frame(0xE0, 0, b'\1\1')
        parts = [data[:3], data[3:]]
        port = SimpleNamespace(is_open=True, in_waiting=4096)
        def read(_):
            result = parts.pop(0)
            if not parts: port.is_open = False
            return result
        port.read = read
        m.App._serial_rx_worker(a, 7, port)
        self.assertEqual(b''.join(r['data'] for r in a.traffic_log.snapshot()['rows']), data)
        self.assertEqual(a.serial_rx_frames.qsize(), 1); a.vehicle.inbox.offer.assert_called_once()

    def test_read_timestamp_precedes_log_capture(self):
        a = self.app(); port = SimpleNamespace(is_open=True, in_waiting=100)
        def read(_): port.is_open = False; return m.build_frame(0x81, 1, b'x')
        port.read = read
        original = a.traffic_log.record
        with patch.object(m.time, 'perf_counter_ns', return_value=1000000) as clock:
            def log(*args):
                self.assertTrue(clock.called); clock.return_value = 9000000; original(*args)
            a.traffic_log.record = log
            m.App._serial_rx_worker(a, 7, port)
        self.assertEqual(a.serial_rx_frames.get_nowait()[1], 1000)

    def test_handshake_records_tx_rx_without_opening_com(self):
        a = self.app(); a.serial_open_results = queue.Queue()
        raw = m.build_frame(m.RSP_ECHO, 0xFE, b'STM32-GW?')
        port = SimpleNamespace(is_open=True, in_waiting=len(raw), reset_input_buffer=Mock(),
                               write=Mock(side_effect=len), read=Mock(return_value=raw), close=Mock())
        with patch.object(m.serial, 'Serial', return_value=port):
            m.App._serial_open_worker(a, 7, 'FAKE')
        rows = a.traffic_log.snapshot()['rows']
        self.assertEqual([r['direction'] for r in rows], ['TX', 'RX'])
        self.assertEqual(rows[0]['data'], m.build_frame(1, 0xFE, b'STM32-GW?'))
        self.assertEqual(rows[1]['data'], raw); self.assertIsNone(a.serial_open_results.get_nowait()[3])


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial = patch.object(m.serial, 'Serial', side_effect=AssertionError('real COM forbidden'))
        cls.ports = patch.object(m.list_ports, 'comports', return_value=[])
        cls.serial_mock = cls.serial.start(); cls.ports.start(); cls.a = m.App(); cls.a.withdraw()

    @classmethod
    def tearDownClass(cls):
        for timer in cls.a.tk.call('after', 'info'): cls.a.after_cancel(timer)
        cls.a.destroy(); cls.ports.stop(); cls.serial.stop()

    def test_footer_visible_two_directions_and_clear(self):
        a = self.a
        self.assertTrue(hasattr(a, 'traffic_panel'), 'missing permanent TX/RX footer')
        a.traffic_panel.clear(); a.traffic_log.record('TX', 7, b'\x01\xff', 'written')
        a.traffic_log.record('RX', 7, b'\xaa\x55'); a.traffic_panel.refresh()
        self.assertIn('01 FF', a.traffic_panel.boxes['TX'].get('1.0', 'end'))
        self.assertNotIn('AA 55', a.traffic_panel.boxes['TX'].get('1.0', 'end'))
        self.assertIn('AA 55', a.traffic_panel.boxes['RX'].get('1.0', 'end'))
        a.traffic_panel.clear(); self.assertEqual(a.traffic_panel.boxes['TX'].get('1.0', 'end'), '\n')

    def test_minimum_layout_keeps_footer_and_stop_visible(self):
        a = self.a; self.assertTrue(hasattr(a, 'traffic_panel'))
        try:
            a.deiconify(); a.geometry('1050x760'); a.update()
            for widget in (a.traffic_panel, a.stop_button, *a.traffic_panel.boxes.values()):
                self.assertTrue(widget.winfo_ismapped())
                self.assertLessEqual(widget.winfo_rooty()+widget.winfo_height(), a.winfo_rooty()+a.winfo_height())
                self.assertLessEqual(widget.winfo_rootx()+widget.winfo_width(), a.winfo_rootx()+a.winfo_width())
        finally: a.withdraw()

    def test_cancel_and_failed_export_do_not_close_connection(self):
        a = self.a; self.assertTrue(hasattr(a, 'traffic_panel'))
        p = a.traffic_panel
        with patch('raw_traffic.filedialog.asksaveasfilename', return_value=''):
            p.export(); self.assertFalse(p.export_busy)
        with tempfile.TemporaryDirectory() as directory:
            with patch('raw_traffic.filedialog.asksaveasfilename', return_value=directory): p.export()
            deadline = time.monotonic()+2
            while p.export_results.empty() and time.monotonic()<deadline: time.sleep(.01)
            p.refresh(); self.assertFalse(p.export_busy); self.assertIn('导出失败', p.status.get())
        self.serial_mock.assert_not_called()


if __name__ == '__main__': unittest.main()
