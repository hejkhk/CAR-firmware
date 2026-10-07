import struct
import time
import unittest

import pc_vqf_module as protocol


class _Sink:
    def __init__(self, value=""):
        self.value = value

    def set(self, value):
        self.value = value


class _OpenSerial:
    is_open = True


class _Button:
    def config(self, **_kwargs):
        pass


class ProtocolTests(unittest.TestCase):
    @staticmethod
    def _system_app():
        app = protocol.App.__new__(protocol.App)
        app.f407_system_seq = 9
        app.f407_system_pending = True
        app.f407_status = _Sink()
        app.f407_boot_id = None
        app.f103_boot_id = None
        app.f407_pc_sync_samples = []
        app.f407_pc_sync_rebase_samples = []
        app.f407_pc_sync_last_good_at = time.monotonic()
        app.f407_pc_sync_samples = []
        app.f407_pc_sync_rebase_samples = []
        app.f407_pc_sync_valid = False
        app.f407_last_sync_clock_us = None
        app.f407_sample_pc_us = None
        app.f407_protocol_summary = ""
        app.f407_diag_summary = ""
        app.f407_recovery_diag_summary = ""
        app.f407_system_text = _Sink()
        return app

    def test_frame_round_trip_all_contract_lengths(self):
        parser = protocol.FrameParser()
        lengths = (0, 1, 2, 18, 26, 32, 48, 64, 96, 124, 128, 232, 248, 256)
        for length in lengths:
            payload = bytes((i * 17 + length) & 0xFF for i in range(length))
            frame = protocol.build_frame(protocol.CMD_SYSTEM_INFO, 37, payload)
            decoded = []
            for byte in frame:
                decoded.extend(parser.feed(bytes((byte,))))
            self.assertEqual(decoded, [(protocol.CMD_SYSTEM_INFO, 37, payload)])

    def test_crc_corruption_is_rejected_and_parser_recovers(self):
        parser = protocol.FrameParser()
        bad = bytearray(protocol.build_frame(protocol.CMD_ECHO, 1, b"bad"))
        bad[-1] ^= 0x80
        good = protocol.build_frame(protocol.CMD_ECHO, 2, b"good")
        self.assertEqual(parser.feed(b"noise" + bad + good), [
            (protocol.CMD_ECHO, 2, b"good")
        ])

    def test_system_subcommands_have_exact_semantic_lengths(self):
        matcher = protocol.App._response_matches_context
        cases = (
            (protocol.SYSTEM_SUB_PROTOCOL_INFO, protocol.F407_PROTOCOL_INFO_LENGTH),
            (protocol.SYSTEM_SUB_DIAGNOSTICS, protocol.F407_DIAGNOSTICS_LENGTH),
            (protocol.SYSTEM_SUB_UART_RECOVERY, protocol.F407_UART_RECOVERY_LENGTH),
        )
        for sub, length in cases:
            payload = bytearray(length)
            payload[0] = 0
            payload[1] = sub
            self.assertTrue(matcher(protocol.RSP_SYSTEM_INFO, payload,
                                    ("f407_system", sub)))
            self.assertFalse(matcher(protocol.RSP_SYSTEM_INFO, payload[:-1],
                                     ("f407_system", sub)))
            payload[1] ^= 0x40
            self.assertFalse(matcher(protocol.RSP_SYSTEM_INFO, payload,
                                     ("f407_system", sub)))

    def test_uart_recovery_payload_is_parsed_without_tk(self):
        app = protocol.App.__new__(protocol.App)
        app.f407_system_seq = 9
        app.f407_system_pending = True
        app.f407_status = _Sink()
        app.f407_protocol_summary = "protocol"
        app.f407_diag_summary = "diagnostics"
        app.f407_recovery_diag_summary = ""
        app.f407_system_text = _Sink()

        payload = bytearray(protocol.F407_UART_RECOVERY_LENGTH)
        payload[0:4] = bytes((0, protocol.SYSTEM_SUB_UART_RECOVERY, 1, 0x2D))
        struct.pack_into("<23I", payload, 4, *range(1, 24))
        app.handle_f407_system_response(
            9, payload, ("f407_system", protocol.SYSTEM_SUB_UART_RECOVERY)
        )

        self.assertFalse(app.f407_system_pending)
        self.assertIn("F407", app.f407_recovery_diag_summary)
        self.assertIn("F103", app.f407_recovery_diag_summary)
        self.assertIn("protocol", app.f407_system_text.value)
        self.assertIn("UART恢复", app.f407_system_text.value)

    def test_semantic_mismatch_keeps_pending_sequence(self):
        app = protocol.App.__new__(protocol.App)
        app.pending = {23: ("f407_system", protocol.SYSTEM_SUB_DIAGNOSTICS)}
        messages = []
        app.log = messages.append

        wrong = bytearray(protocol.F407_DIAGNOSTICS_LENGTH)
        wrong[0] = 0
        wrong[1] = protocol.SYSTEM_SUB_PROTOCOL_INFO
        app.handle(protocol.RSP_SYSTEM_INFO, 23, wrong)

        self.assertIn(23, app.pending)
        self.assertTrue(any("保留事务" in message for message in messages))

        sync_payload = bytearray(26)
        sync_payload[0:2] = bytes((0, protocol.F407_SUB_TIME_SYNC))
        struct.pack_into("<QQQ", sync_payload, 2, 1001, 2000, 2001)
        app.pending = {24: ("f407_time_sync", 1000)}
        app.handle(protocol.RSP_F407_DEBUG, 24, sync_payload, 3000)
        self.assertIn(24, app.pending)

        struct.pack_into("<Q", sync_payload, 2, 1000)
        self.assertTrue(protocol.App._response_matches_context(
            protocol.RSP_F407_DEBUG, sync_payload,
            ("f407_time_sync", 1000)
        ))

    def test_protocol_gate_checks_both_boot_ids_caps_and_actual_length(self):
        payload = bytearray(protocol.F407_PROTOCOL_INFO_LENGTH)
        payload[0:8] = bytes((0, protocol.SYSTEM_SUB_PROTOCOL_INFO,
                              1, 3, 0, 6, 4, 2))
        struct.pack_into("<IIQQ", payload, 8, 0xFF, 20260908, 1, 2)
        payload[32:40] = bytes((1, 3, 1, 1, 3, 2, 1, 1))
        struct.pack_into("<IHHIII", payload, 40, 0xFF, 232, 256,
                         0, 20260908, 0)
        payload[60:64] = bytes((2, 1, 232, 0))

        app = self._system_app()
        app.handle_f407_system_response(
            9, payload, ("f407_system", protocol.SYSTEM_SUB_PROTOCOL_INFO)
        )
        self.assertTrue(app.f407_protocol_compatible)
        self.assertTrue(app.f103_protocol_compatible)
        self.assertTrue(app.f407_recovery_diag_supported)

        payload[62:64] = struct.pack("<H", 231)
        app = self._system_app()
        app.handle_f407_system_response(
            9, payload, ("f407_system", protocol.SYSTEM_SUB_PROTOCOL_INFO)
        )
        self.assertFalse(app.f103_protocol_compatible)

    def test_p3_startup_orders_protocol_then_sync_then_get(self):
        app = protocol.App.__new__(protocol.App)
        app.f407_running = True
        app.f407_tick_generation = 7
        app.ser = _OpenSerial()
        app.f407_btn = _Button()
        app.pending = {}
        app.f407_pc_sync_pending = False
        app.f407_request_pending = False
        app.f407_system_pending = False
        app.f407_info_next = 0.0
        app.f407_pc_sync_next = 0.0
        app.f407_pc_sync_warmup = 8
        app.f407_diag_next = float("inf")
        app.f407_recovery_diag_next = float("inf")
        app.f407_recovery_diag_supported = False
        app.f407_pc_sync_last_good_at = time.monotonic()
        app.f407_pc_sync_samples = []
        app.f407_pc_sync_rebase_samples = []
        app.f407_pc_sync_valid = False
        app.f407_protocol_received = False
        app.f407_protocol_compatible = False
        app.f103_protocol_compatible = False
        app.f407_status = _Sink()
        app.after = lambda *_args: None
        calls = []
        app.f407_request_system = lambda sub: calls.append(("system", sub)) or 1
        app.f407_request_time_sync = lambda: calls.append(("sync",)) or 2
        app.send_frame = lambda *args, **kwargs: calls.append(("get", args, kwargs)) or 3

        app.f407_tick(7)
        self.assertEqual(calls, [("system", protocol.SYSTEM_SUB_PROTOCOL_INFO)])

        calls.clear()
        app.f407_protocol_received = True
        app.f407_protocol_compatible = True
        app.f103_protocol_compatible = True
        app.f407_info_next = float("inf")
        app.f407_tick(7)
        self.assertEqual(calls, [("sync",)])

        calls.clear()
        app.f407_pc_sync_next = float("inf")
        app.f407_tick(7)
        self.assertEqual(calls, [])

        app.f407_pc_sync_last_good_at = time.monotonic()
        app.f407_pc_sync_valid = True
        app.f407_tick(7)
        self.assertEqual(calls[0][0], "get")


if __name__ == "__main__":
    unittest.main()
