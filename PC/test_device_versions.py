"""版本盘点回归；所有离线测试均禁止打开物理串口。"""
import struct
import binascii
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from device_versions import DeviceVersions
from pc_vqf_module import App


def protocol(boot=12, imu_boot=13, valid=1, compatible=1):
    p = bytearray(64); p[:8] = bytes([0, 1, 1, 4, 0, 10, 5, 2])
    struct.pack_into('<IQQ', p, 12, 20261009, boot, imu_boot)
    struct.pack_into('<I', p, 8, 0x3ff)
    struct.pack_into('<H', p, 46, 256); p[60] = 2
    p[34:37] = bytes([1, 1, 8]); p[38] = valid; p[61] = compatible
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

    def test_incompatible_imu_report_is_not_displayed_as_valid_version(self):
        for compatible in (0, 2, 255):
            with self.subTest(compatible=compatible):
                self.assertTrue(self.info(compatible=compatible))
                self.assertFalse(self.v.info['imu_valid'])
                self.assertNotIn('103-1：1.1.8', self.v.text(True))
                self.assertIn('F407：0.10.5', self.v.text(True))

    def test_compatibility_alone_cannot_replace_report_validity_or_boot(self):
        for kwargs in (dict(valid=0), dict(valid=2), dict(imu_boot=0)):
            self.assertTrue(self.info(compatible=1, **kwargs))
            self.assertFalse(self.v.info['imu_valid'])
            self.assertNotIn('103-1：1.1.8', self.v.text(True))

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

    def test_home_and_firmware_share_actual_version_not_package(self):
        a = self.a; a.vehicle.version_text.set('F407：0.10.5\n103-1：1.1.8\n103-2：离线')
        self.assertIn('1.1.8', a.vehicle.version_text.get())
        self.assertIs(a.firmware_panel.controller, a.vehicle.firmware)
        self.assertFalse(a.vehicle.session.jobs)

    def test_app_context_matcher_exact_and_error(self):
        self.assertTrue(App._response_matches_context(0xA1, protocol(), ('device_versions', 3)))
        self.assertFalse(App._response_matches_context(0xA1, protocol()[:-1], ('device_versions', 3)))
        self.assertFalse(App._response_matches_context(0xC0, protocol(), ('device_versions', 3)))
        self.assertTrue(App._response_matches_context(0xFF, b'\x21\1', ('device_versions', 3)))

    def test_dispatch_updates_protocol_without_starting_pose_or_new_io(self):
        a = self.a; v = a.vehicle.versions
        with patch.object(v, 'send', return_value=199):
            v.reset(True); v.tick(True)
        a.pending[199] = ('device_versions', v.generation)
        before = a.f407_running
        a.f407_protocol_received=False; a.f407_boot_id=None
        a.handle(0xA1, 199, protocol(), __import__('time').perf_counter_ns()//1000)
        self.assertIn('0.10.5', v.text(True))
        self.assertEqual(a.f407_running,before)
        self.assertTrue(a.f407_protocol_received); self.assertEqual(a.f407_boot_id,12)
        self.assertEqual(a.f407_capabilities,0x3ff); self.assertFalse(a.vehicle.session.jobs)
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

    def test_firmware_two_buttons_fit_minimum_window(self):
        a = self.a
        try:
            a.deiconify(); a.geometry('1050x760'); a.vehicle.open_upgrade(); a.update()
            for button in (a.firmware_panel.read_button, a.firmware_panel.burn_button):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty()+button.winfo_height(), a.winfo_rooty()+a.winfo_height())
            self.assertFalse(a.vehicle.firmware.flow.busy)
        finally: a.withdraw()


class InstallCompatibilityTests(unittest.TestCase):
    setUpClass = classmethod(IntegrationTests.setUpClass.__func__)
    tearDownClass = classmethod(IntegrationTests.tearDownClass.__func__)

    def test_real_report_parser_keeps_burn_lock_until_compatible_report(self):
        # 不手填imu_valid：通过生产64字节解析器，再进入真实安装核验入口。
        from firmware_update import OneClickUpgrade
        a = self.a; c = a.vehicle.firmware; v = a.vehicle.versions
        a.ser = SimpleNamespace(is_open=True)
        old_clock = v.clock
        try:
            v.clock = lambda: 101.
            for compatible in (0, 2, 255, 1):
                c.flow = OneClickUpgrade(a.vehicle.session, c.render, c.clear_motion)
                c.flow.phase = 'submitted'; c.flow.package = dict(target=1, version=20261009)
                c.flow.install_baseline = dict(imu_boot=13,imu_build=20261008); c.flow.wait_started = 100.
                with patch.object(v, 'send', return_value=199):
                    v.reset(True); v.tick(True)
                self.assertTrue(v.receive(0xA1, 199, protocol(imu_boot=14, compatible=compatible),
                                         ('device_versions', v.generation), 101.))
                with patch('firmware_update.time.perf_counter', return_value=101.):
                    c.verify_install()
                c.render(c.flow.phase, 'test')
                expected = compatible == 1
                self.assertEqual(c.flow.phase == 'complete', expected)
                self.assertEqual(c.flow.busy, not expected)
                for panel in (a.firmware_panel, a.vehicle.flash_panel):
                    self.assertEqual(str(panel.burn_button['state']), 'normal' if expected else 'disabled')
                    self.assertEqual(str(panel.read_button['state']), 'normal')
                self.assertEqual('103-1：1.1.8' in v.text(True), expected)
                self.assertFalse(a.vehicle.unlocked.get()); self.assertFalse(a.motor_armed.get())
        finally:
            a.ser = None; v.clock = old_clock; v.reset(False)
            c.flow = OneClickUpgrade(a.vehicle.session, c.render, c.clear_motion)


class GatewayInstallCompatibilityTests(unittest.TestCase):
    setUpClass = classmethod(IntegrationTests.setUpClass.__func__)
    tearDownClass = classmethod(IntegrationTests.tearDownClass.__func__)

    def setUp(self):
        from firmware_update import OneClickUpgrade
        self.a=self.__class__.a;self.c=self.a.vehicle.firmware;self.v=self.a.vehicle.versions
        self.old_clock=self.v.clock;self.v.clock=lambda:101.
        self.a.ser=SimpleNamespace(is_open=True)
        self.c.flow=OneClickUpgrade(self.a.vehicle.session,self.c.render,self.c.clear_motion)
        from test_vehicle import ota_image
        self.c.flow.phase='submitted';self.c.flow.package=dict(target=0,version=20261009,image=ota_image(0,20261009))
        self.c.flow.install_baseline=dict(boot=12,imu_boot=13,imu_build=20261008);self.c.flow.wait_started=100.
        self.a.vehicle.session.status=dict(build=20261009,fatal=0,lease=0)
        self.a.vehicle.session.status_at=self.a.vehicle.session.clock()
        self.c.boot_status=dict(at=101.,queried_at=100.5,connection=self.a.vehicle.session.connection_generation,flow_generation=self.c.flow.generation,identity_boot=14,state=0,current=20261009,pending=0,size=len(self.c.flow.package['image']),crc=binascii.crc32(self.c.flow.package['image']))

    def tearDown(self):
        self.a.ser=None;self.v.clock=self.old_clock;self.v.reset(False)
        self.c.flow.phase='idle';self.c.render('idle','test finished')

    def report(self, p=None):
        with patch.object(self.v,'send',return_value=199):self.v.reset(True);self.v.tick(True)
        self.assertTrue(self.v.receive(0xA1,199,protocol(boot=14,imu_boot=15) if p is None else p,
                                     ('device_versions',self.v.generation),101.))

    def verify(self):
        with patch('firmware_update.time.perf_counter',return_value=101.):self.c.verify_install()

    def bad_reports(self):
        for offset,value in ((2,2),(3,1),(7,3),(60,3)):
            p=bytearray(protocol(boot=14,imu_boot=15));p[offset]=value
            yield bytes(p)
        p=bytearray(protocol(boot=14,imu_boot=15));struct.pack_into('<H',p,46,255);yield bytes(p)
        for bit in range(7):
            p=bytearray(protocol(boot=14,imu_boot=15));struct.pack_into('<I',p,8,0x3ff & ~(1<<bit));yield bytes(p)

    def test_report_parser_checks_all_gateway_requirements(self):
        for p in self.bad_reports():
            self.report(p);self.assertIs(self.v.info['f407_compatible'],False)
            self.assertFalse(self.v.info['imu_valid'])
        self.report();self.assertIs(self.v.info['f407_compatible'],True)

    def test_pose_page_and_inventory_share_production_predicate(self):
        for p in [*self.bad_reports(),protocol(boot=14)]:
            self.report(p)
            self.a.handle_f407_system_response(None,p,('f407_system',1))
            self.assertEqual(self.a.f407_protocol_compatible,self.v.info['f407_compatible'])

    def test_incompatible_new_boot_keeps_both_burn_buttons_locked(self):
        for p in self.bad_reports():
            self.c.flow.phase='submitted';self.report(p);self.verify()
            self.assertEqual(self.c.flow.phase,'submitted');self.assertTrue(self.c.flow.busy)
            self.c.render('submitted','test')
            for panel in (self.a.firmware_panel,self.a.vehicle.flash_panel):
                self.assertEqual(str(panel.burn_button['state']),'disabled')
                self.assertEqual(str(panel.read_button['state']),'normal')
            self.assertFalse(self.a.vehicle.unlocked.get());self.assertFalse(self.a.motor_armed.get())
        self.report();self.verify();self.assertEqual(self.c.flow.phase,'complete')

    def test_missing_or_non_boolean_compatibility_cannot_unlock(self):
        for value in (None,False,1,'true'):
            self.report();self.v.info['f407_compatible']=value
            self.c.flow.phase='unknown';self.verify();self.assertTrue(self.c.flow.busy)
        self.report();self.v.info.pop('f407_compatible');self.verify();self.assertTrue(self.c.flow.busy)

    def test_gateway_install_does_not_require_online_imu(self):
        self.report(protocol(boot=14,imu_boot=0,valid=0,compatible=0))
        self.assertFalse(self.v.info['imu_valid']);self.verify()
        self.assertEqual(self.c.flow.phase,'complete')

    def test_compatibility_does_not_replace_boot_build_or_metadata(self):
        for change in ({'boot':12},{'build':7},{'at':99.}):
            self.c.flow.phase='submitted';self.report();self.v.info.update(change);self.verify()
            self.assertTrue(self.c.flow.busy)
        for change in ({'state':5},{'current':7},{'pending':7},{'at':99.}):
            self.report();old=self.c.boot_status.copy();self.c.boot_status.update(change)
            self.verify();self.assertTrue(self.c.flow.busy);self.c.boot_status=old

    def test_incompatible_gateway_cannot_confirm_imu_install(self):
        self.c.flow.package['target']=1
        p=next(self.bad_reports());self.report(p);self.verify()
        self.assertTrue(self.c.flow.busy)
        self.report();self.verify();self.assertEqual(self.c.flow.phase,'complete')

    def test_untrusted_gateway_version_is_explicit_and_imu_hidden(self):
        self.report(next(self.bad_reports()));text=self.v.text(True)
        self.assertIn('协议不兼容，仅版本回报',text);self.assertNotIn('103-1：1.1.8',text)
        self.report();self.assertIn('（设备回报）',self.v.text(True))


if __name__ == '__main__': unittest.main()
