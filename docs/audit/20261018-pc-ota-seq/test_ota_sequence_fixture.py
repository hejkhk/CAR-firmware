"""Real allocator + VehicleSession full bundled OTA chain; simulated ACKs, no board IO."""
from pathlib import Path
import queue
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import pc_vqf_module as m
from vehicle_session import VehicleSession
from test_vehicle import status


class OtaSequenceTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.clock = patch.object(m.time, 'perf_counter', side_effect=lambda: self.now)
        self.clock.start(); self.addCleanup(self.clock.stop)
        self.a = m.App.__new__(m.App)
        self.a.pending = {}; self.a._pending_since = {}; self.a.seq = 0
        self.a.ser = SimpleNamespace(is_open=True)
        self.a.serial_tx_queue = queue.Queue(128)
        self.a.serial_tx_results = queue.Queue(); self.a.serial_open_token = 7
        self.a.log = Mock(); self.a.lbl_conn = Mock()

    def complete(self, seq):
        self.a.serial_tx_queue.get_nowait()
        self.a.pending.pop(seq, None)
        self.a._seq_tx_pending.discard(seq)

    def test_normal_rate_wrap_does_not_artificially_exhaust_all_ids(self):
        for i in range(768):
            seq = self.a.send_frame(1, b'x', ('echo',))
            self.assertIsNotNone(seq, f'false pool exhaustion at request {i}, elapsed={self.now-100:.3f}s')
            self.complete(seq); self.now += .020

    def test_prior_background_traffic_does_not_block_upgrade_start(self):
        for _ in range(256):
            seq = self.a.send_frame(1, b'background', ('echo',))
            self.assertIsNotNone(seq); self.complete(seq); self.now += .05
        session = VehicleSession(self.a.send_frame, lambda seq: self.a.pending.pop(seq, None), Mock(), lambda: self.now)
        try:
            seq = session.request(b'\x03')
        except RuntimeError as error:
            self.fail('background wrap blocked next upgrade prepare request: '+str(error))
        self.assertIsNotNone(seq)

    def upload(self, target, filename):
        image = (Path(m.__file__).resolve().parents[1]/'固件/OTA'/filename).read_bytes()
        version = struct.unpack_from('<I', image, len(image)-4)[0]
        events = []; s = VehicleSession(self.a.send_frame, lambda seq: self.a.pending.pop(seq, None),
                                      lambda *args: events.append(args), lambda: self.now)
        from vehicle_protocol import decode_status
        s.status = decode_status(status(mode=2)); s.status_at = self.now
        s.begin_stage(image, target, version)
        chunks = []; offsets = []; requests = []; guard = 0
        while s.stage is not None:
            guard += 1; self.assertLess(guard, 2000)
            self.assertFalse(self.a.serial_tx_queue.empty(), 'staging pending without queued request')
            raw = self.a.serial_tx_queue.queue[0]; seq = raw[3]
            payload = raw[6:-2]; requests.append(payload[0])
            if payload[0] == 0x41:
                offsets.append(struct.unpack_from('<I', payload, 1)[0]); chunks.append(payload[5:])
            self.complete(seq); self.now += .020
            self.assertTrue(s.receive(0xC0, seq, bytes([0, payload[0]]), received_at=self.now))
        self.assertIsNotNone(s.verified_image, f'OTA failed after {len(chunks)} chunks: {events[-2:]}')
        self.assertEqual(b''.join(chunks), image)
        self.assertEqual(offsets, list(range(0, len(image), 192)))
        self.assertEqual(requests.count(0x40), 1); self.assertEqual(requests.count(0x42), 1)
        self.assertNotIn(0x43, requests, 'test must not activate firmware')
        print(f'OTA_SEQ target={target} bytes={len(image)} chunks={len(chunks)} requests={len(requests)} verified=1 simulated_ACK=1 physical_IO=0')

    def test_full_f407_ota_more_than_256_transactions(self):
        self.upload(0, 'F407_OTA.bin')

    def test_full_imu_ota_more_than_256_transactions(self):
        self.upload(1, 'F103_IMU_OTA.bin')

    def test_full_arm_ota(self):
        self.upload(2, 'F103_ARM_OTA.bin')

    def test_pending_or_tx_blocked_id_does_not_start_retirement_early(self):
        seq = self.a.send_frame(1, b'x', ('echo',)); self.now += 10
        self.a._allocate_seq()
        self.assertIsNone(self.a._seq_quarantine_until[seq])
        self.a.pending.pop(seq); self.a._allocate_seq()
        self.assertIsNone(self.a._seq_quarantine_until[seq])
        self.a.serial_tx_queue.get_nowait(); self.a._seq_tx_pending.discard(seq)
        self.a._allocate_seq()
        self.assertEqual(self.a._seq_quarantine_until[seq], self.now+.25)

    def test_swept_guard_still_rejects_exact_boundary_and_accepts_after(self):
        seq = self.a.send_frame(1, b'x', ('echo',)); self.complete(seq)
        self.a._allocate_seq(); self.now += .25
        self.a.seq = seq; self.assertNotEqual(self.a._allocate_seq(), seq)
        self.now += .000001; self.a.seq = seq; self.assertEqual(self.a._allocate_seq(), seq)


if __name__ == '__main__': unittest.main()
