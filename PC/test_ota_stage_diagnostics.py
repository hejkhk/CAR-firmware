"""OTA阶段/只读诊断离线回归；不打开COM、不复位、不擦写实物。"""
import struct
import unittest

from firmware_update import UpgradeFlow, OneClickUpgrade, decode_ota_diagnostics
from vehicle_session import VehicleSession


class Clock:
    def __init__(self): self.t = 10.0
    def __call__(self): return self.t


def image(size=512, target=1, version=7):
    p = bytearray(size)
    struct.pack_into('<II', p, 0, 0x20001000, 0x08002009)
    struct.pack_into('<4I', p, size-16, 0x3241544F, target, 0x08002000, version)
    return bytes(p)


def diagnostic(node=1, stage=3, error=4, command=1, flags=9):
    p = bytearray(32)
    p[:12] = bytes((0, 0x46, 1, node, stage, error, command, 6, 7, 8, 0xE1, command))
    struct.pack_into('<HH4I', p, 12, 24, flags, 123, 6000, 0xAABBCCDD, 8)
    return bytes(p)


class DecodeTests(unittest.TestCase):
    def test_exact_schema_fields_and_units(self):
        d = decode_ota_diagnostics(diagnostic())
        self.assertEqual((d['node'], d['stage'], d['error'], d['command']), (1, 3, 4, 1))
        self.assertEqual((d['received_len'], d['flags'], d['rx_bytes'], d['elapsed_ms']), (24, 9, 123, 6000))
        self.assertEqual((d['detail'], d['last_hal_error']), (0xAABBCCDD, 8))
        self.assertEqual((d['expected_seq'], d['received_seq'], d['received_cmd'], d['received_sub']), (7, 8, 0xE1, 1))

    def test_shape_schema_enumeration_and_reserved_bits(self):
        good = diagnostic()
        bad = [good[:-1], good+b'\0']
        for index, value in ((0, 6), (1, 0x45), (2, 2), (3, 3), (4, 9), (5, 8), (14, 16)):
            p = bytearray(good); p[index] = value; bad.append(p)
        for payload in bad:
            with self.subTest(payload=bytes(payload).hex()):
                with self.assertRaises(ValueError): decode_ota_diagnostics(payload)


class StageTests(unittest.TestCase):
    def setUp(self):
        self.sent = []; self.messages = []; self.clock = Clock()
        self.s = VehicleSession(self.send, lambda _: None, self.event, self.clock)
        self.s.status = dict(mode=2, caps=0xFF)
        self.s.status_at = self.clock()
        self.flow = UpgradeFlow(self.s, lambda *v: self.messages.append(v))
        self.package = dict(image=image(), target=1, version=7, path='app.bin')

    def send(self, cmd, payload, context):
        self.sent.append((cmd, bytes(payload))); return len(self.sent)-1

    def event(self, kind, value):
        self.flow.event(kind, value)

    def start(self):
        self.flow.package = self.package
        self.flow.start_stage(self.package)

    def reply(self, payload=None):
        seq = len(self.sent)-1
        sub = self.sent[-1][1][0]
        if payload is None: payload = bytes((0, sub))
        self.assertTrue(self.s.receive(0xC0, seq, payload))

    def fail_begin(self):
        self.start(); self.reply(b'\x06\x40')
        self.assertEqual(self.flow.phase, 'error')
        self.assertEqual(self.sent[-1][1], b'\x46')

    def test_begin_failure_context_and_read_only_diagnostic(self):
        self.fail_begin()
        self.assertEqual([p for _, p in self.sent if p[:1] == b'\x46'], [b'\x46'])
        self.assertEqual([p[0] for _, p in self.sent], [0x40, 0x46])
        self.assertEqual({k:self.flow.failure[k] for k in ('phase','command','offset','confirmed','total')},
                         dict(phase='BEGIN', command=0x40, offset=0, confirmed=0, total=512))
        self.assertIn('进入升级程序/准备候选区失败', self.messages[-1][1])
        self.assertIn('子命令0x40', self.messages[-1][1])
        self.assertNotIn('检查 F407 PC0', self.messages[-1][1])
        self.assertIsNone(self.s.stage); self.assertIsNone(self.s.verified_image)

    def test_first_write_failure_is_not_begin_or_confirmed(self):
        self.start(); self.reply()
        self.assertEqual(self.s.stage['confirmed'], 0)
        self.reply(b'\x06\x41')
        self.assertEqual((self.flow.failure['phase'], self.flow.failure['offset'], self.flow.failure['confirmed']), ('WRITE', 0, 0))
        self.assertIn('分块写入失败', self.messages[-1][1])
        self.assertIn('已确认0/512字节', self.messages[-1][1])

    def test_next_block_failure_keeps_only_acked_bytes(self):
        self.start(); self.reply(); self.reply()
        self.assertEqual((self.s.stage['offset'], self.s.stage['confirmed']), (384, 192))
        self.reply(b'\x06\x41')
        self.assertEqual((self.flow.failure['offset'], self.flow.failure['confirmed']), (192, 192))
        self.assertIn('offset=192', self.messages[-1][1])
        self.assertIn('已确认192/512字节', self.messages[-1][1])

    def test_last_partial_block_does_not_count_as_confirmed_before_ack(self):
        self.start(); self.reply(); self.reply(); self.reply()
        self.assertEqual((self.s.stage['offset'], self.s.stage['confirmed']), (512, 384))
        self.reply(b'\x06\x41')
        self.assertEqual((self.flow.failure['offset'], self.flow.failure['confirmed']), (384, 384))

    def test_verify_failure_preserves_full_acknowledged_size(self):
        self.start()
        while self.sent[-1][1] != b'\x42': self.reply()
        self.reply(b'\x06\x42')
        self.assertEqual((self.flow.failure['phase'], self.flow.failure['command'], self.flow.failure['confirmed']), ('VERIFY', 0x42, 512))
        self.assertIn('完整镜像CRC校验失败', self.messages[-1][1])
        self.assertFalse(any(p[0] == 0x43 for _, p in self.sent))

    def test_success_keeps_full_confirmed_count_and_does_not_query_diagnostics(self):
        self.start()
        while self.s.stage is not None: self.reply()
        self.assertEqual(self.flow.phase, 'ready')
        self.assertEqual(self.s.verified_image['confirmed'], 512)
        self.assertIsNone(self.s.stage_failure); self.assertIsNone(self.flow.failure)
        self.assertFalse(any(p[0] in (0x43, 0x46) for _,p in self.sent))

    def test_hello_diagnostic_adds_details_but_never_retries_or_activates(self):
        self.fail_begin(); base = self.messages[-1][1]; count = len(self.sent)
        self.reply(diagnostic())
        self.assertTrue(self.messages[-1][1].startswith(base))
        for text in ('Bootloader握手', '等待Bootloader回复超时', '123字节', '6000ms', '0xAABBCCDD', 'HAL=0x00000008'):
            self.assertIn(text, self.messages[-1][1])
        self.assertEqual(len(self.sent), count); self.assertEqual(self.flow.phase, 'error')
        self.assertIn('diagnostic', self.flow.failure)

    def test_begin_accepts_internal_hello_command_diagnostic(self):
        self.fail_begin(); self.reply(diagnostic(stage=3, command=1))
        self.assertIn('Bootloader握手', self.messages[-1][1])
        self.assertIn('命令=0x01', self.messages[-1][1])
        self.assertIn('diagnostic', self.flow.failure)

    def test_begin_accepts_candidate_erase_diagnostic(self):
        self.fail_begin(); self.reply(diagnostic(stage=4, command=0x40, error=6))
        self.assertIn('准备/擦除候选区', self.messages[-1][1])
        self.assertIn('Bootloader返回错误', self.messages[-1][1])

    def test_remote_begin_has_bounded_deadline_with_scheduler_margin(self):
        self.start()
        job=self.s.jobs[len(self.sent)-1]
        self.assertEqual(job[1]-job[3],60)
        self.assertGreaterEqual(job[1]-job[3],8)

    def test_write_diagnostic_names_write_not_reset(self):
        self.start(); self.reply(); self.reply(b'\x06\x41')
        self.reply(diagnostic(stage=5, error=6, command=0x41))
        self.assertIn('写入固件分块', self.messages[-1][1])
        self.assertIn('Bootloader返回错误', self.messages[-1][1])
        self.assertNotIn('检查 F407', self.messages[-1][1])

    def test_unsupported_old_firmware_keeps_original_failure(self):
        self.fail_begin(); base = self.messages[-1]; count = len(self.sent)
        self.reply(b'\x05\x46')
        self.assertEqual(self.messages[-1], base)
        self.assertEqual(self.flow.failure['diagnostic_error'], '返回 UNSUPPORTED')
        self.assertEqual(len(self.sent), count); self.assertEqual(self.flow.phase, 'error')

    def test_remote_write_and_verify_keep_transport_margin(self):
        self.start(); self.reply()
        while self.s.stage is not None and self.s.stage['command'] == 0x41:
            job = self.s.jobs[len(self.sent)-1]
            self.assertEqual(job[1]-job[3], 10)
            self.reply()
        self.assertEqual(self.sent[-1][1], b'\x42')
        job = self.s.jobs[len(self.sent)-1]
        self.assertEqual(job[1]-job[3], 15)

    def test_remote_activation_budget_exceeds_metadata_commit(self):
        self.start()
        while self.s.stage is not None: self.reply()
        self.s.status.update(fatal=0, lease=0)
        self.s.activate()
        p = bytearray(30); p[1:6] = bytes((0x30, 1, 0, 1, 2))
        struct.pack_into('<I', p, 26, len(self.package['image']))
        self.reply(p)
        self.assertEqual(self.sent[-1][1], b'\x43')
        job = self.s.jobs[len(self.sent)-1]
        self.assertEqual(job[1]-job[3], 15)

    def test_diagnostic_timeout_does_not_overwrite_failure_or_resend(self):
        self.fail_begin(); base = self.messages[-1]; count = len(self.sent)
        self.clock.t += 2.1; self.s.tick()
        self.assertEqual(self.messages[-1], base); self.assertEqual(len(self.sent), count)
        self.assertIn('diagnostic_error', self.flow.failure)
        self.assertEqual(self.flow.phase, 'error')

    def test_malformed_diagnostic_is_not_used(self):
        self.fail_begin(); base = self.messages[-1]
        bad = bytearray(diagnostic()); bad[2] = 2
        seq=len(self.sent)-1; callback=self.s.jobs[seq][2]
        self.assertFalse(self.s.receive(0xC0,seq,bad))  # 生产协议先拒绝schema错误。
        self.assertIn(seq,self.s.jobs)
        callback(bad,None)  # flow自己的解码边界同样不允许错误快照覆盖原失败。
        self.assertEqual(self.messages[-1], base)
        self.assertIn('diagnostic_error', self.flow.failure)

    def test_foreign_node_command_or_missing_failure_flag_not_used(self):
        for node, command, flags in ((2, 0x40, 9), (1, 0x41, 9), (1, 0x40, 8)):
            with self.subTest(node=node,command=command,flags=flags):
                self.setUp(); self.fail_begin(); base = self.messages[-1]
                self.reply(diagnostic(node=node, command=command, flags=flags))
                self.assertEqual(self.messages[-1], base)
                self.assertNotIn('diagnostic', self.flow.failure)

    def test_same_command_but_wrong_stage_is_not_used(self):
        self.fail_begin(); base=self.messages[-1]
        self.reply(diagnostic(stage=8))
        self.assertEqual(self.messages[-1],base)
        self.assertNotIn('diagnostic',self.flow.failure)

    def test_late_diagnostic_cannot_cross_flow_generation(self):
        self.fail_begin(); callback = self.s.jobs[len(self.sent)-1][2]
        self.flow.generation += 1
        self.flow.show('prepare', '新的升级准备')
        callback(diagnostic(), None)
        self.assertEqual(self.messages[-1], ('prepare', '新的升级准备'))

    def test_late_diagnostic_cannot_cross_connection_generation(self):
        self.fail_begin(); callback = self.s.jobs[len(self.sent)-1][2]
        old = self.s.connection_generation
        self.s.disconnect()
        self.assertEqual(self.s.connection_generation, old+1)
        base = list(self.messages); callback(diagnostic(), None)
        self.assertEqual(self.messages, base)

    def test_late_diagnostic_cannot_replace_new_failure_in_same_flow(self):
        self.fail_begin(); callback = self.s.jobs[len(self.sent)-1][2]
        self.flow.fail('另一个准备错误')
        base = list(self.messages); callback(diagnostic(), None)
        self.assertEqual(self.messages, base)
        self.assertNotIn('diagnostic', self.flow.failure)

    def test_cancel_invalidates_diagnostic_without_upgrading_again(self):
        self.fail_begin(); callback = self.s.jobs[len(self.sent)-1][2]
        self.flow.cancel(release=False); count = len(self.sent); base = list(self.messages)
        callback(diagnostic(), None)
        self.assertEqual(self.messages, base); self.assertEqual(len(self.sent), count)
        self.assertEqual(self.flow.phase, 'idle')

    def test_new_begin_clears_old_failure_context(self):
        self.fail_begin()
        self.flow.begin(self.package)
        self.assertIsNone(self.flow.failure)
        self.flow.fail('准备时设备返回 IO_ERROR')
        self.assertIsNone(self.flow.failure['command'])
        self.assertEqual(self.sent[-1][1], b'\x01')
        self.assertNotIn('检查 F407', self.messages[-1][1])

    def test_queue_rejection_keeps_command_offset_and_confirmed(self):
        self.start()
        original = self.s.send
        def rejected(cmd, payload, context):
            if payload[:1] == b'\x41': raise RuntimeError('命令未进入发送队列')
            return original(cmd,payload,context)
        self.s.send = rejected; self.reply()
        self.assertEqual((self.flow.failure['phase'], self.flow.failure['command'], self.flow.failure['confirmed']), ('WRITE', 0x41, 0))
        self.assertIn('命令未进入发送队列', self.messages[-1][1])
        self.assertFalse(any(p[0] in (0x41,0x43,0x46) for _,p in self.sent))

    def test_failed_begin_queue_is_retained_for_caller(self):
        self.flow.package=self.package; self.flow.stage_generation=1
        self.s.send=lambda *args: (_ for _ in ()).throw(RuntimeError('命令未进入发送队列'))
        with self.assertRaisesRegex(RuntimeError, '发送队列'):
            self.s.begin_stage(self.package['image'], 1, 7)
        self.assertEqual(self.s.stage_failure['phase'], 'BEGIN')
        self.assertIsNone(self.s.stage)

    def test_daily_one_click_failure_uses_same_read_only_diagnostic(self):
        self.flow = OneClickUpgrade(self.s, lambda *v:self.messages.append(v))
        # 已确认后的准备流程最终进入父类start_stage；本例只测失败末段，不提交激活。
        self.flow.package=self.package; self.flow.install_authorization=(0,1,7,self.package['image'])
        UpgradeFlow.start_stage(self.flow,self.package)
        self.reply(b'\x06\x40')
        self.assertIsNone(self.flow.install_authorization)
        self.assertEqual(self.sent[-1][1], b'\x46')
        self.assertFalse(self.flow.busy)


if __name__ == '__main__':
    unittest.main()
