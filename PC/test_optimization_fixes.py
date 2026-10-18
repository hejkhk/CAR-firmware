"""坏帧恢复与请求前已read回复的回归；真实PC实现，不访问串口。"""
import queue
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
from pc_vqf_module import FrameParser, build_frame, App
from vehicle_session import VehicleSession
from test_vehicle import Clock, status


class ParserResyncTests(unittest.TestCase):
    def test_bad_candidate_enclosing_valid_frame(self):
        good = build_frame(0xc0, 23, b'\0\3')
        data = bytes.fromhex('aa5599010600') + good
        self.assertEqual(FrameParser().feed(data), [(0xc0, 23, b'\0\3')])

    def test_bad_candidate_every_split(self):
        good = build_frame(0xc0, 23, b'\0\3')
        data = bytes.fromhex('aa5599010600') + good
        for n in range(len(data)+1):
            with self.subTest(split=n):
                p = FrameParser()
                self.assertEqual(p.feed(data[:n])+p.feed(data[n:]), [(0xc0, 23, b'\0\3')])

    def test_good_payload_can_include_frame_header(self):
        embedded = build_frame(1, 2, b'\x00')
        self.assertEqual(FrameParser().feed(build_frame(3, 4, embedded)), [(3, 4, embedded)])

    def test_corrupt_crc_then_good_and_split_head(self):
        bad = bytearray(build_frame(2, 3, b'broken'));bad[-1] ^= 1
        p = FrameParser()
        self.assertEqual(p.feed(bytes(bad)+b'garbage\xaa'), [])
        good = build_frame(0xc0, 5, b'\0\3')
        self.assertEqual(p.feed(good[1:]), [(0xc0, 5, b'\0\3')])

    def test_invalid_length_and_garbage_bounded(self):
        p = FrameParser()
        self.assertEqual(p.feed(b'X'*100000 + bytes.fromhex('aa550102ffff0000')), [])
        self.assertLessEqual(len(p.buf), 1)
        self.assertEqual(p.feed(build_frame(1, 2, b'')), [(1, 2, b'')])

    def test_all_payload_sizes_fragmented(self):
        for n in range(257):
            with self.subTest(size=n):
                payload = bytes((i*37+n) & 255 for i in range(n))
                frame = build_frame(0xC0, n & 255, payload)
                p = FrameParser();out=[]
                for i in range(0, len(frame), 3):out += p.feed(frame[i:i+3])
                self.assertEqual(out, [(0xC0, n & 255, payload)])
                self.assertEqual(len(p.buf), 0)


class RequestStartTests(unittest.TestCase):
    def session(self):
        self.clock = Clock();self.clock.t = 100
        self.events=[];self.callbacks=[]
        self.s = VehicleSession(lambda *args: 7, lambda seq: None, lambda *args:self.events.append(args), self.clock)
        return self.s.request(b'\1', lambda *args:self.callbacks.append(args))

    def test_reply_read_before_request_rejected(self):
        seq = self.session()
        self.assertFalse(self.s.receive(0xc0, seq, status(), received_at=99.9))
        self.assertIsNone(self.s.status)
        self.assertIsNotNone(self.callbacks[0][1])

    def test_exact_start_and_deadline_accepted(self):
        for stamp in (100.0, 101.0):
            seq = self.session();self.clock.t = stamp+.006
            self.assertTrue(self.s.receive(0xc0, seq, status(), received_at=stamp))

    def test_send_delay_does_not_reset_start(self):
        self.session()
        def send(*args):self.clock.t += .1;return 8
        self.s.send = send
        seq = self.s.request(b'\1')
        self.assertFalse(self.s.receive(0xc0, seq, status(), received_at=99.99))

    def test_same_connection_seq_rollover_queue_dispatch(self):
        seq = self.session()
        self.s.receive(0xc0, seq, status(), received_at=100)
        app = App.__new__(App);app.pending={};app.log=lambda *a:None
        app.serial_open_token=7;app.serial_rx_frames=queue.Queue(maxsize=512)
        app.vehicle=SimpleNamespace(session=self.s)
        count = [7]
        def send(cmd,payload,context):
            count[0]=(count[0]+1)&255
            app.pending[count[0]]=context
            return count[0]
        self.s.send=send;self.s.forget=lambda seq:app.pending.pop(seq,None)
        # 已read旧回复留在同连接队列，再复用完整一圈8位SEQ。
        app.serial_rx_frames.put((7, 100_000_000, 0xc0, 7, status()))
        for _ in range(255):
            n=self.s.request(b'\1');self.s.receive(0xc0,n,status(),received_at=100)
            app.pending.pop(n,None)
        self.clock.t=100.1
        self.assertEqual(self.s.request(b'\1'),7)
        self.s.status=None
        with patch('time.perf_counter_ns',return_value=100_100_000_000):
            app.drain_serial_frames()
        self.assertIsNone(self.s.status)
        self.assertNotIn(7,self.s.jobs)

    def test_quantized_monotonic_does_not_reject_timely_read(self):
        seq = self.session()
        self.s.receipt_clock = lambda: 100.005
        # 同一粗tick内，旧锚点换算会把合法100.003读时戳算成99.998。
        self.assertTrue(self.s.receive(0xc0, seq, status(), received_at=99.998,
                                      received_pc_us=100_003_000))

    def test_raw_clock_window_rejects_old_future_late_nan(self):
        for stamp in (99_999_999, 101_000_001, 101_020_001, float('nan')):
            seq = self.session();self.clock.t=101.02
            self.assertFalse(self.s.receive(0xc0, seq, status(), received_at=101.0,
                                           received_pc_us=stamp))


class CalibrationFailureTextTests(unittest.TestCase):
    def test_old_firmware_failure_does_not_promise_unapplied(self):
        from pc_vqf_module import JY_SUB_VQF_TUNING
        app = SimpleNamespace(pose_cal_text=Mock(), pose_status=Mock())
        p = bytes([1, JY_SUB_VQF_TUNING, 1])+struct.pack('<3f', 1, 1, 1)
        App.handle_jy_response(app, 0, p, ('vqf_tuning', 1))
        text = app.pose_cal_text.set.call_args[0][0]
        self.assertIn('重新读取', text)
        self.assertNotIn('未应用', text)


if __name__ == '__main__':unittest.main(verbosity=2)
