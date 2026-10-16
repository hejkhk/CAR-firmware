"""版本盘点回归；所有离线测试均禁止打开物理串口。"""
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from device_versions import DeviceVersions
from pc_vqf_module import App


def protocol(boot=12, imu_boot=13, valid=1):
    p = bytearray(64); p[:8] = bytes([0, 1, 1, 4, 0, 10, 5, 2])
    struct.pack_into('<IQQ', p, 12, 20261009, boot, imu_boot)
    p[34:37] = bytes([1, 1, 8]); p[38] = valid
    struct.pack_into('<I', p, 52, 20261009)
    return bytes(p)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        self.sent, self.forgot = [], []
        def send(*args): self.sent.append(args); return len(self.sent)
        self.v = DeviceVersions(send, self.forgot.append, lambda: self.now)

    def query(self):
        self.v.reset(True); self.v.tick(True)
        return self.v.pending[0], self.sent[-1][2]

    def info(self, **kw):
        seq, ctx = self.query()
        return self.v.receive(0xA1, seq, protocol(**kw), ctx, self.now)

    def test_offline_no_query_no_guessed_versions(self):
        self.v.tick(True)
        self.assertEqual(self.sent, [])
        self.assertNotIn('1.1.8', self.v.text())
        self.assertEqual(self.v.text().count('未连接'), 3)

    def test_requires_fresh_gateway_status(self):
        self.v.reset(True); self.v.tick(False)
        self.assertFalse(self.sent)

    def test_queries_only_readonly_protocol_info(self):
        self.query()
        self.assertEqual(self.sent, [(0x21, b'\1', ('device_versions', self.v.generation))])

    def test_dedup_and_bounded_refresh(self):
        seq, ctx = self.query()
        for _ in range(10): self.v.tick(True)
        self.assertEqual(len(self.sent), 1)
        self.v.receive(0xA1, seq, protocol(), ctx, self.now)
        self.now += 1.9; self.v.tick(True); self.assertEqual(len(self.sent), 1)
        self.now += .11; self.v.tick(True); self.assertEqual(len(self.sent), 2)

    def test_timeout_forgets_and_retries_only_read(self):
        seq, _ = self.query(); self.now += 1.1; self.v.tick(True)
        self.assertEqual(self.forgot, [seq]); self.assertIsNone(self.v.pending)
        self.now += 1; self.v.tick(True); self.assertEqual(len(self.sent), 2)

    def test_queue_full_no_pending_or_tight_retry(self):
        self.v.send = Mock(return_value=None)
        self.v.reset(True); self.v.tick(True); self.v.tick(True)
        self.v.send.assert_called_once(); self.assertIsNone(self.v.pending)

    def test_paused_during_upgrade_or_transition(self):
        self.v.reset(True); self.v.tick(True, paused=True)
        self.assertFalse(self.sent)

    def test_valid_runtime_and_build_separate(self):
        self.assertTrue(self.info())
        text = self.v.text(True)
        self.assertIn('F407：0.10.5 · 构建 20261009', text)
        self.assertIn('103-1：1.1.8 · 构建 20261009', text)
        self.assertNotIn('103-2：1.0.2', text)

    def test_bad_cmd_sub_length_status_keeps_transaction(self):
        seq, ctx = self.query()
        for cmd, p in ((0xA0, protocol()), (0xA1, b'\0\1'),
                       (0xA1, b'\1'+protocol()[1:]), (0xA1, b'\0\2'+protocol()[2:])):
            self.assertFalse(self.v.receive(cmd, seq, p, ctx, self.now))
            self.assertIsNotNone(self.v.pending)
        self.assertTrue(self.v.receive(0xA1, seq, protocol(), ctx, self.now))

    def test_wrong_sequence_and_generation_cannot_complete(self):
        seq, ctx = self.query()
        self.assertFalse(self.v.receive(0xA1, seq+1, protocol(), ctx, self.now))
        self.assertFalse(self.v.receive(0xA1, seq, protocol(), (ctx[0], ctx[1]-1), self.now))
        self.assertIsNotNone(self.v.pending)

    def test_received_before_deadline_dispatched_after_is_accepted(self):
        seq, ctx = self.query(); self.now += 1.01
        self.assertTrue(self.v.receive(0xA1, seq, protocol(), ctx, 100.99))

    def test_late_future_stale_nan_or_before_send_rejected(self):
        for now, rx in ((101.1, 101.01), (100, 100.01), (100.3, 100),
                        (100, float('nan')), (100, 99.99)):
            with self.subTest(now=now, rx=rx):
                self.now = 100; seq, ctx = self.query(); self.now = now
                self.assertFalse(self.v.receive(0xA1, seq, protocol(), ctx, rx))
                self.assertIsNone(self.v.info)

    def test_zero_gateway_boot_rejected(self):
        self.assertFalse(self.info(boot=0))

    def test_invalid_imu_never_reports_version(self):
        for kwargs in (dict(valid=0), dict(imu_boot=0), dict(valid=2)):
            self.info(**kwargs); self.assertNotIn('1.1.8', self.v.text(True))

    def test_stale_or_future_or_gateway_status_lost_hides_old_version(self):
        self.info(); self.assertNotIn('1.1.8', self.v.text(False))
        for now in (99, 106.01):
            self.now = now; self.assertNotIn('1.1.8', self.v.text(True))

    def test_disconnect_reconnect_clears_previous_versions_and_jobs(self):
        seq, ctx = self.query(); self.v.reset(False)
        self.assertIn(seq, self.forgot)
        self.v.reset(True); self.v.tick(True)
        self.assertFalse(self.v.receive(0xA1, seq, protocol(), ctx, self.now))
        self.assertNotIn('1.1.8', self.v.text(True))

    def test_unsupported_peer_does_not_fill_source_or_package_version(self):
        seq, ctx = self.query()
        self.assertFalse(self.v.receive(0xFF, seq, b'\x21\1', ctx, self.now))
        self.assertNotIn('20261009', self.v.text(True))

    def arm(self, online=1, boot=99, at=None):
        self.v.arm_status(dict(online=online, boot_id=boot), self.now if at is None else at)

    def test_arm_diagnostic_without_live_status_is_not_current_version(self):
        self.v.reset(True); self.v.arm_diagnostic(dict(version=0x010002), self.now)
        self.assertNotIn('1.0.2', self.v.text(True))

    def test_arm_offline_hides_old_nonzero_gateway_cache(self):
        self.v.reset(True); self.arm(online=0)
        self.v.arm_diagnostic(dict(version=0x010002), self.now)
        self.assertIn('离线，版本未读取', self.v.text(True))

    def test_arm_online_cache_is_explicit_not_boot_verified(self):
        self.v.reset(True); self.arm(); self.v.arm_diagnostic(dict(version=0x010002), self.now)
        self.assertIn('1.0.2（网关版本缓存，待核验）', self.v.text(True))

    def test_arm_zero_or_oversized_version_not_displayed(self):
        self.v.reset(True); self.arm()
        for value in (0, 0x1000000):
            self.v.arm_diagnostic(dict(version=value), self.now)
            self.assertIn('等待版本报告', self.v.text(True))

    def test_arm_reboot_and_offline_clear_diag(self):
        self.v.reset(True); self.arm(); self.v.arm_diagnostic(dict(version=0x010002), self.now)
        self.arm(boot=100); self.assertIsNone(self.v.diag)
        self.v.arm_diagnostic(dict(version=0x010002), self.now)
        self.arm(online=0); self.assertIsNone(self.v.diag)

    def test_arm_diag_or_status_stale_future_hidden(self):
        for status_at, diag_at in ((98, 100), (101, 100), (100, 98), (100, 101)):
            self.v.reset(True); self.arm(at=status_at)
            self.v.arm_diagnostic(dict(version=0x010002), diag_at)
            self.assertNotIn('1.0.2', self.v.text(True))

    def test_gateway_reboot_invalidates_arm_cache(self):
        self.info(); self.arm(); self.v.arm_diagnostic(dict(version=0x010002), self.now)
        self.now += 2; self.v.tick(True); seq = self.v.pending[0]
        self.v.receive(0xA1, seq, protocol(boot=14), self.sent[-1][2], self.now)
        self.assertIsNone(self.v.arm); self.assertIsNone(self.v.diag)


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial = patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('no physical COM'))
        cls.ports = patch('pc_vqf_module.list_ports.comports', return_value=[])
        cls.serial.start(); cls.ports.start(); cls.a = App(); cls.a.withdraw(); cls.a.update()

    @classmethod
    def tearDownClass(cls):
        for timer in cls.a.tk.call('after', 'info'): cls.a.after_cancel(timer)
        cls.a.destroy(); cls.serial.stop(); cls.ports.stop()

    def test_home_and_upgrade_share_actual_version_not_package(self):
        from firmware_update import FirmwareUpdateDialog
        a = self.a; a.vehicle.version_text.set('F407：0.10.5\n103-1：1.1.8\n103-2：离线')
        d = FirmwareUpdateDialog(a.vehicle)
        try:
            self.assertIn('待安装包版本：20261009', d.info.get())
            self.assertIn('1.1.8', a.vehicle.version_text.get())
            self.assertFalse(a.vehicle.session.jobs)
        finally: d.destroy()

    def test_app_context_matcher_exact_and_error(self):
        self.assertTrue(App._response_matches_context(0xA1, protocol(), ('device_versions', 3)))
        self.assertFalse(App._response_matches_context(0xA1, protocol()[:-1], ('device_versions', 3)))
        self.assertFalse(App._response_matches_context(0xC0, protocol(), ('device_versions', 3)))
        self.assertTrue(App._response_matches_context(0xFF, b'\x21\1', ('device_versions', 3)))

    def test_dispatch_does_not_touch_pose_protocol_gate(self):
        a = self.a; v = a.vehicle.versions
        with patch.object(v, 'send', return_value=199):
            v.reset(True); v.tick(True)
        a.pending[199] = ('device_versions', v.generation)
        before = a.f407_running, a.f407_protocol_received, a.f407_boot_id
        a.handle(0xA1, 199, protocol(), __import__('time').perf_counter_ns()//1000)
        self.assertIn('0.10.5', v.text(True))
        self.assertEqual((a.f407_running, a.f407_protocol_received, a.f407_boot_id), before)
        self.assertNotIn(199, a.pending)
        v.reset()

    def test_connect_disconnect_owns_inventory_generation(self):
        a = self.a
        with patch.object(a.vehicle.session, 'request') as request:
            a.vehicle.connected()
        request.assert_called_once_with(b'\1')
        self.assertTrue(a.vehicle.versions.connected)
        self.assertIn('待读取', a.vehicle.version_text.get())
        a.vehicle.disconnected()
        self.assertFalse(a.vehicle.versions.connected)
        self.assertEqual(a.vehicle.version_text.get().count('未连接'), 3)

    def test_home_actions_visible_at_minimum_size(self):
        a = self.a
        try:
            a.deiconify(); a.geometry('1050x760'); a.main_tabs.select(a.t_home)
            a.update(); a.update_idletasks()
            def walk(w):
                for child in w.winfo_children():
                    yield child
                    yield from walk(child)
            buttons = [w for w in walk(a.t_home) if w.winfo_class() == 'TButton']
            self.assertEqual(len(buttons), 4)
            for button in buttons:
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(), a.winfo_rooty()+a.winfo_height())
        finally: a.withdraw()

    def test_upgrade_current_and_package_labels_fit(self):
        from firmware_update import FirmwareUpdateDialog
        d = FirmwareUpdateDialog(self.a.vehicle)
        try:
            d.geometry('620x520'); d.update(); d.update_idletasks()
            for button in (d.upload_button, d.install_button, d.browse_button):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(), d.winfo_rooty()+d.winfo_height())
            self.assertEqual(str(d.install_button['state']), 'disabled')
        finally: d.destroy()


if __name__ == '__main__': unittest.main()
