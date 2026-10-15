"""离线界面回归；禁止打开真实 COM，不把布局检查当实机验收。"""
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from simple_ui import overview
from pc_vqf_module import App
from motor_official_ui import MotorOfficialUI


class OverviewTests(unittest.TestCase):
    def app(self):
        status = dict(mode=0, fatal=0, motion_flags=0)
        return SimpleNamespace(serial_opening=False, ser=SimpleNamespace(is_open=True),
                               vehicle=SimpleNamespace(session=SimpleNamespace(
                                   status=status, status_at=100, lease_until=0)),
                               f407_pc_sync_valid=True, f407_pc_sync_last_good_at=100)

    def test_unplugged_never_shows_old_online(self):
        app = self.app(); app.ser = None
        self.assertEqual(overview(app, 100)[0:3], ('未连接', '未确认', '未同步'))

    def test_opening_is_not_handshake(self):
        app = self.app(); app.serial_opening = True
        self.assertEqual(overview(app, 100)[0], '正在连接')

    def test_handshake_is_not_device_alive(self):
        app = self.app(); app.vehicle.session.status = None
        self.assertIn('未确认', overview(app, 100)[1])

    def test_stale_and_future_status(self):
        for now in (99.9, 101.501):
            self.assertIn('过期', overview(self.app(), now)[1])

    def test_sync_does_not_claim_full_chain(self):
        text = overview(self.app(), 100)[2]
        self.assertIn('PC ↔ F407 已同步', text)
        self.assertIn('全链路状态见姿态页', text)

    def test_sync_expiry_future_and_invalid(self):
        for last, valid in ((97, True), (101, True), (0, True), (100, False)):
            app = self.app(); app.f407_pc_sync_last_good_at = last; app.f407_pc_sync_valid = valid
            self.assertIn('未同步', overview(app, 100)[2])

    def test_fault_and_running(self):
        app = self.app(); app.vehicle.session.status['fatal'] = 1
        self.assertIn('故障', overview(app, 100)[3])
        app.vehicle.session.status['fatal'] = 0; app.vehicle.session.lease_until = 101
        self.assertIn('正在运行', overview(app, 100)[3])


class SimpleGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial = patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('real serial forbidden'))
        cls.ports = patch('pc_vqf_module.list_ports.comports', return_value=[])
        cls.serial.start(); cls.ports.start()
        cls.app = App()
        cls.callback_errors = []
        cls.app.report_callback_exception = lambda *args: cls.callback_errors.append(str(args))
        cls.app.withdraw(); cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy(); cls.ports.stop(); cls.serial.stop()

    def tearDown(self):
        self.assertEqual(self.callback_errors, [])
        self.app.ser = None
        self.app.advanced_ui.set(False); self.app.set_advanced_ui()
        self.app.show_logs.set(False); self.app.set_log_visible()
        self.app.vehicle.unlocked.set(False); self.app.motor_armed.set(False)

    def test_default_has_three_tabs_and_no_io(self):
        app = self.app
        visible = [t for t in app.main_tabs.tabs() if app.main_tabs.tab(t, 'state') != 'hidden']
        self.assertEqual(len(visible), 3)
        self.assertEqual(app.main_tabs.select(), str(app.t_home))
        self.assertFalse(app.vehicle.session.jobs)
        self.assertFalse(app.vehicle.session.lease_until)
        self.assertEqual(app.communication_log.winfo_manager(), '')
        self.assertEqual(app.motor_ui.raw_panel.winfo_manager(), '')

    def test_advanced_round_trip_no_commands_or_state_loss(self):
        app = self.app; before = dict(app.vehicle.session.jobs)
        app.motor_ui.values['move_rpm'].set('123')
        for _ in range(3):
            app.advanced_ui.set(True); app.set_advanced_ui()
            self.assertEqual(app.main_tabs.tab(app.vehicle.frame, 'state'), 'normal')
            app.main_tabs.select(app.vehicle.frame)
            app.motor_ui.tabs.select(app.motor_ui.advanced_tabs[0])
            app.advanced_ui.set(False); app.set_advanced_ui()
            self.assertEqual(app.main_tabs.select(), str(app.t_home))
            self.assertEqual(app.motor_ui.tabs.select(), str(app.motor_ui.basic_tab))
        self.assertEqual(app.motor_ui.values['move_rpm'].get(), '123')
        self.assertEqual(app.vehicle.session.jobs, before)

    def test_log_toggle(self):
        app = self.app; app.show_logs.set(True); app.set_log_visible()
        self.assertEqual(app.communication_log.winfo_manager(), 'pack')

    def test_toolbar_stop_offline_not_claiming_hardware(self):
        app = self.app; app.motor_running = True
        app.vehicle.unlocked.set(True); app.motor_armed.set(True)
        app.stop_from_toolbar()
        self.assertFalse(app.motor_running)
        self.assertFalse(app.vehicle.unlocked.get()); self.assertFalse(app.motor_armed.get())
        self.assertIn('硬件停止未确认', app.stop_notice.get())

    def test_toolbar_connected_uses_existing_stop(self):
        app = self.app; app.ser = SimpleNamespace(is_open=True)
        with patch.object(app.vehicle.session, 'stop') as stop:
            app.stop_from_toolbar(); stop.assert_called_once_with()
        self.assertIn('请以设备反馈确认', app.stop_notice.get())

    def test_toolbar_queue_failure_is_not_success(self):
        app = self.app; app.ser = SimpleNamespace(is_open=True)
        with patch.object(app.vehicle.session, 'stop', side_effect=RuntimeError('queue full')):
            app.stop_from_toolbar()
        self.assertIn('发送失败', app.stop_notice.get())

    def test_pose_navigation_only_reads(self):
        app = self.app
        with patch.object(app, 'f407_toggle') as read:
            app.home.show_pose(); read.assert_called_once_with()
        self.assertEqual(app.main_tabs.select(), str(app.t_f407))
        self.assertFalse(app.vehicle.session.lease_until)

    def test_simple_speed_keeps_protocol_and_lock(self):
        ui = self.app.motor_ui
        ui.values['move_rpm'].set('100'); ui.values['accel'].set('100'); ui.values['direction'].set('0:正转')
        with patch.object(ui, 'send') as send:
            ui.basic_speed()
        send.assert_called_once_with(0xF1, bytes([0, 100])+struct.pack('>f', 100), motion=True, repeat=True)
        ui.armed_var.set(False)
        with self.assertRaisesRegex(ValueError, '解锁'):
            ui.basic_speed()

    def test_minimum_window_stop_and_basic_navigation_visible(self):
        app = self.app
        try:
            app.deiconify()
            app.stop_notice.set('停止发送失败；硬件停止未确认。'*12)
            for size in ('1050x760', '1180x860'):
                app.geometry(size)
                for expanded in (False, True):
                    app.advanced_ui.set(expanded); app.set_advanced_ui()
                    for page in (app.t_home, app.t_motor, app.t_f407):
                        app.main_tabs.select(page); app.update(); app.update_idletasks()
                        stop = app.stop_button
                        self.assertTrue(stop.winfo_ismapped())
                        self.assertGreaterEqual(stop.winfo_rootx(), app.winfo_rootx())
                        self.assertLessEqual(stop.winfo_rootx()+stop.winfo_width(), app.winfo_rootx()+app.winfo_width())
                        self.assertLessEqual(stop.winfo_rooty()+stop.winfo_height(), app.winfo_rooty()+app.winfo_height())
            app.main_tabs.select(app.t_home)
        finally:
            app.withdraw()
            app.stop_notice.set('软件请求不等于已确认停机')

    def test_selected_motor_only(self):
        ui = self.app.motor_ui; ui.slot_var.set('电机1')
        ui.outputs['rpm'].set('old')
        ui._slot_changed(); self.assertEqual(ui.outputs['rpm'].get(), '--')
        # 使用合法速度回包；其他地址仍记日志，但不能覆盖当前电机的显示。
        with patch.object(ui, '_decode') as decode:
            ui.on_protocol_frame(bytes.fromhex('C5 02 29 01 00 64 55 5C'), 1)
            decode.assert_not_called()
            ui.on_protocol_frame(bytes.fromhex('C5 01 29 01 00 64 54 5C'), 1)
            decode.assert_called_once_with(0x29, bytes.fromhex('01 00 64'))


if __name__ == '__main__':
    unittest.main()
