"""旧通用页面精简回归；不连接串口，不发送电机或升级命令。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pc_vqf_module as pc
from motor_official_ui import MotorOfficialUI
from vehicle_ui import VehicleUI


class UnusedCleanupTests(unittest.TestCase):
    def test_retired_app_entrypoints_removed(self):
        names = ('_echo_ui', '_i2c_ui', '_can_ui', 'send_echo', 'send_i2c',
                 'send_can', 'motor_direction', 'motor_control',
                 'motor_send_raw_from_ui', 'motor_send_simple',
                 'motor_start_single_speed', 'motor_send_relative',
                 'motor_start_chassis', 'motor_selected_address')
        self.assertEqual([n for n in names if n in pc.App.__dict__], [])

    def test_retired_duplicate_helpers_removed(self):
        self.assertNotIn('response_total_length', MotorOfficialUI.__dict__)
        self.assertNotIn('pick_image', VehicleUI.__dict__)
        self.assertNotIn('activate_image', VehicleUI.__dict__)

    def test_active_control_and_handshake_entrypoints_preserved(self):
        for name in ('motor_send_raw', 'motor_build_command', 'motor_tick',
                     'stop_from_toolbar', 'handle_motor_response',
                     'handle_f407_system_response'):
            self.assertTrue(callable(getattr(pc.App, name)))
        self.assertEqual(pc.CMD_ECHO, 1)

    def check_legacy_reply(self, cmd, payload):
        app = SimpleNamespace(pending={}, log=Mock())
        pc.App.handle(app, cmd, 23, payload, 123456)
        app.log.assert_called_once_with(
            f'RX CMD=0x{cmd:02X} SEQ=23 LEN={len(payload)}\n   {pc.hx(payload)}')
        self.assertEqual(app.pending, {})

    def test_echo_reply_logs_without_missing_widget(self):
        for payload in (b'hello', b'\xff\x00', b''):
            with self.subTest(payload=payload):
                self.check_legacy_reply(pc.RSP_ECHO, payload)

    def test_i2c_reply_logs_without_missing_widget(self):
        for payload in (b'\x00\x01\x02\x03', b''):
            with self.subTest(payload=payload):
                self.check_legacy_reply(pc.RSP_I2C, payload)

    def test_can_reply_logs_without_missing_widget(self):
        for payload in (b'\0' * 8, b''):
            with self.subTest(payload=payload):
                self.check_legacy_reply(pc.RSP_CAN, payload)

    def test_live_responses_still_dispatch(self):
        for cmd, handler in ((pc.RSP_JY901B, 'handle_jy_response'),
                             (pc.RSP_MOTOR, 'handle_motor_response'),
                             (pc.RSP_F407_DEBUG, 'handle_f407_response'),
                             (pc.RSP_SYSTEM_INFO, 'handle_f407_system_response')):
            with self.subTest(cmd=cmd):
                app = SimpleNamespace(pending={}, log=Mock())
                mock = Mock(); setattr(app, handler, mock)
                pc.App.handle(app, cmd, 23, b'\0', 123456)
                args = (23, b'\0', None)
                if cmd in (pc.RSP_F407_DEBUG, pc.RSP_SYSTEM_INFO):
                    args += (123456,)
                mock.assert_called_once_with(*args)

    def test_actual_gui_has_no_unused_frames(self):
        with patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('physical IO forbidden')), \
             patch('pc_vqf_module.list_ports.comports', return_value=[]), \
             patch('drive_ui.load_directions', return_value=None):
            app = pc.App(); app.withdraw()
            try:
                for name in ('t_echo', 't_i2c', 't_can'):
                    self.assertNotIn(name, app.__dict__)
                self.assertIn('firmware_panel', app.__dict__)
                self.assertIn('vehicle', app.__dict__)
            finally:
                for ident in app.tk.call('after', 'info'):
                    app.after_cancel(ident)
                app.destroy()


if __name__ == '__main__':
    unittest.main()
