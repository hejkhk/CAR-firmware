"""简洁升级流程离线回归；不打开COM、不擦写实物。"""
import hashlib
import binascii
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from firmware_update import read_image, UpgradeFlow, OneClickUpgrade, RELEASE, PACKAGES
from vehicle_session import VehicleSession
from test_vehicle import status, ota_image, Clock


class FileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.path = self.root / 'app.bin'; self.path.write_bytes(ota_image(1, 7))
    def tearDown(self): self.temp.cleanup()
    def test_empty_path(self):
        with self.assertRaisesRegex(ValueError, '先选择'): read_image('')
    def test_directory_and_missing_file(self):
        for p in (self.root, self.root/'missing.bin'):
            with self.assertRaisesRegex(ValueError, '文件夹'): read_image(p)
    def test_wrong_extension_or_size(self):
        p = self.root/'boot.hex'; p.write_bytes(ota_image(1, 7))
        with self.assertRaises(ValueError): read_image(p)
        self.path.write_bytes(b'bad')
        with self.assertRaises(ValueError): read_image(self.path)
    def test_target_and_version_come_from_verified_tail(self):
        package = read_image(self.path, 1)
        self.assertEqual((package['target'], package['version']), (1, 7))
        with self.assertRaisesRegex(ValueError, '目标'): read_image(self.path, 0)
    def test_bad_vector_and_tag(self):
        data = bytearray(ota_image(1, 7)); data[-16] ^= 1; self.path.write_bytes(data)
        with self.assertRaises(ValueError): read_image(self.path)
    def test_bundle_hash_mismatch(self):
        m = {self.path.name: dict(size=self.path.stat().st_size, sha256='0'*64)}
        (self.root/'SHA256.json').write_text(json.dumps(m), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '发布清单'): read_image(self.path, 1, True)
        m[self.path.name]['sha256'] = hashlib.sha256(self.path.read_bytes()).hexdigest()
        (self.root/'SHA256.json').write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(read_image(self.path, 1, True)['version'], 7)
    def test_real_bundled_files_are_valid_not_just_named_bin(self):
        for node, name in enumerate(PACKAGES):
            self.assertEqual(read_image(RELEASE/name, node, True)['target'], node)


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.sent = []; self.messages = []; self.clock = Clock(); self.clear = Mock()
        self.s = VehicleSession(self.send, lambda _: None, self.event, self.clock)
        self.flow = UpgradeFlow(self.s, lambda *v: self.messages.append(v), self.clear)
        self.package = dict(image=ota_image(1, 7), target=1, version=7, path='app.bin')
    def send(self, cmd, payload, context):
        self.sent.append((cmd, payload, context)); return len(self.sent)-1
    def event(self, kind, value):
        if hasattr(self, 'flow'): self.flow.event(kind, value)
    def reply(self, payload=None):
        seq = len(self.sent)-1; req = self.sent[-1][1]
        if payload is None: payload = bytes([0, req[0]])
        self.assertTrue(self.s.receive(0xC0, seq, payload))
    def prepared(self):
        self.flow.begin(self.package)
        self.assertEqual(self.sent[-1][1], b'\x01'); self.reply(status(mode=0))
        self.assertEqual(self.sent[-1][1], b'\x03'); self.reply()
        self.assertEqual(self.sent[-1][1], b'\x02\x02'); self.reply()
        self.assertEqual(self.sent[-1][1], b'\x01'); self.reply(status(mode=2, epoch=2))
        self.assertEqual(self.sent[-1][1][0], 0x40)
    def verified(self):
        self.prepared()
        while self.s.stage is not None: self.reply()
    def test_ack_sequence_not_just_setting_mode_variable(self):
        self.prepared(); self.assertEqual(self.flow.phase, 'upload')
        self.clear.assert_called_once(); self.assertFalse(self.s.transition)
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))
    def test_success_stops_at_verified_never_auto_activates(self):
        self.verified(); self.assertEqual(self.flow.phase, 'ready')
        self.assertIsNotNone(self.s.verified_image)
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))
    def test_bad_maintenance_status_never_stages(self):
        self.flow.begin(self.package); self.reply(status()); self.reply(); self.reply(); self.reply(status(mode=0))
        self.assertEqual(self.flow.phase, 'error')
        self.assertFalse(any(p[1][0] == 0x40 for p in self.sent)); self.assertFalse(self.s.transition)
    def test_io_error_is_actionable_and_no_automatic_retry(self):
        self.prepared(); count = len(self.sent); self.reply(b'\x06\x40')
        self.assertEqual(self.flow.phase, 'error'); self.assertIn('0x40', self.messages[-1][1]); self.assertNotIn('检查 F407 PC0', self.messages[-1][1])
        self.assertIsNone(self.s.verified_image); self.assertEqual(len(self.sent), count+1)
        self.assertEqual(self.sent[-1][1], b'\x46')
        self.assertEqual(sum(p[1][0] == 0x40 for p in self.sent), 1)
    def test_arm_error_preserves_phase_without_guessing_wiring(self):
        self.package.update(image=ota_image(2, 7), target=2); self.prepared(); self.reply(b'\x06\x40')
        self.assertIn('0x40', self.messages[-1][1]); self.assertEqual(self.sent[-1][1], b'\x46')
        self.assertNotIn('检查 F407 PC1', self.messages[-1][1])
    def test_stop_error_never_changes_mode_or_stages(self):
        self.flow.begin(self.package); self.reply(status()); self.reply(b'\x06\x03')
        self.assertEqual(self.flow.phase, 'error'); self.assertEqual(self.sent[-1][1], b'\x03')
    def test_existing_transition_cannot_be_overridden(self):
        self.s.transition = True
        with self.assertRaises(ValueError): self.flow.begin(self.package)
        self.assertFalse(self.sent)
    def test_idle_cancel_cannot_unlock_another_mode_transition(self):
        self.s.transition = True; self.flow.cancel(release=False)
        self.assertTrue(self.s.transition)
    def test_prepare_locks_other_movement_before_first_reply(self):
        self.flow.begin(self.package)
        self.assertTrue(self.s.transition)
        with self.assertRaises(ValueError): self.s.ready()
    def test_cancel_prepare_ignores_late_status(self):
        self.flow.begin(self.package); self.flow.cancel(release=False); self.reply(status())
        self.assertEqual(len(self.sent), 1); self.assertEqual(self.flow.phase, 'idle')
    def test_cancel_upload_does_not_send_next_chunk(self):
        self.prepared(); seq = len(self.sent)-1; self.flow.cancel(release=False)
        count = len(self.sent); self.assertTrue(self.s.receive(0xC0, seq, b'\0\x40'))
        self.assertEqual(len(self.sent), count); self.assertIsNone(self.s.verified_image)
    def test_cancel_verified_loses_install_authority(self):
        self.verified(); self.flow.cancel(release=False)
        self.assertIsNone(self.s.verified_image)
        with self.assertRaises(ValueError): self.s.activate()
    def test_fatal_status_is_not_ignored(self):
        self.flow.begin(self.package); b = bytearray(status()); b[20] = 1; self.reply(b)
        self.assertEqual(self.flow.phase, 'error'); self.assertEqual(len(self.sent), 1)
    def test_prepare_timeout_clears_transition(self):
        self.flow.begin(self.package); self.reply(status()); self.reply()
        self.assertTrue(self.s.transition); self.clock.t += 2.01; self.s.tick()
        self.assertEqual(self.flow.phase, 'error'); self.assertFalse(self.s.transition)
    def test_cancel_failed_upload_releases_session_without_retrying_begin(self):
        self.prepared(); self.reply(b'\x06\x40'); self.flow.cancel()
        self.assertEqual(self.sent[-1][1], b'\x44')
        self.assertEqual(sum(p[1][0] == 0x40 for p in self.sent), 1)


class OneClickTests(unittest.TestCase):
    send = FlowTests.send
    event = FlowTests.event
    reply = FlowTests.reply

    def setUp(self):
        FlowTests.setUp(self)
        self.flow = OneClickUpgrade(self.s, lambda *v: self.messages.append(v), self.clear,
                                    baseline_refresher=lambda done: done(dict(boot=11, imu_boot=21, imu_valid=True), None))

    def prepared(self, confirmed=True):
        if confirmed: self.flow.begin_confirmed(self.package)
        else: self.flow.begin(self.package)
        self.reply(status()); self.reply(); self.reply(); self.reply(status(mode=2, epoch=2))
        self.assertEqual(self.sent[-1][1], b'\x44')
        self.reply();self.assertEqual(self.sent[-1][1], b'\1')
        self.reply(status(mode=2, epoch=2))

    def verified(self):
        self.prepared()
        while self.s.stage is not None: self.reply()
        self.assertEqual(self.flow.phase, 'activate')
        self.assertEqual(self.sent[-1][1], b'\1')

    def flash(self, backend=2, verified=1, size=512):
        p = bytearray(30); p[1:6] = bytes([0x30, 1, 0, verified, backend])
        struct.pack_into('<I', p, 26, size)
        return p

    def test_single_confirmation_runs_full_ack_crc_backend_activate_sequence(self):
        self.verified()
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))
        self.reply(status(mode=2, epoch=2)); self.assertEqual(self.sent[-1][1], b'\x30')
        self.reply(self.flash()); self.assertEqual(self.sent[-1][1], b'\x43')
        self.reply(); self.assertEqual(self.flow.phase, 'submitted')
        self.assertIsNone(self.flow.install_authorization)
        self.assertIn('不是烧录验收', self.messages[-1][1])

    def test_missing_install_authorization_does_not_install(self):
        self.prepared()
        self.flow.install_authorization=None
        while self.s.stage is not None: self.reply()
        self.assertEqual(self.flow.phase, 'error')
        self.assertFalse(any(p[1][0] in (0x30, 0x43) for p in self.sent))

    def test_unconfirmed_public_begin_rejected_without_commands(self):
        with self.assertRaises(ValueError):self.flow.begin(self.package)
        self.assertFalse(self.sent)

    def test_corrupted_crc_never_activates(self):
        self.prepared()
        while self.sent[-1][1] != b'\x42': self.reply()
        self.reply(b'\x06\x42')
        self.assertEqual(self.flow.phase, 'error')
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_wrong_backend_does_not_activate(self):
        self.verified(); self.reply(status(mode=2, epoch=2)); self.reply(self.flash(backend=1))
        self.assertEqual(self.flow.phase, 'unknown')
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_fresh_status_required_before_automatic_install(self):
        self.verified(); self.reply(status(mode=0, epoch=2))
        self.assertEqual(self.flow.phase, 'error')
        self.assertFalse(any(p[1][0] in (0x30, 0x43) for p in self.sent))

    def test_fault_before_install_is_not_ignored(self):
        self.verified(); p=bytearray(status(mode=2, epoch=2));p[20]=1;self.reply(p)
        self.assertEqual(self.flow.phase, 'error')
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_cancel_upload_drops_authorization_and_late_response_cannot_install(self):
        self.prepared(); q=len(self.sent)-1;self.flow.cancel(release=False);count=len(self.sent)
        self.assertTrue(self.s.receive(0xC0,q,b'\0\x40'))
        self.assertEqual(len(self.sent),count);self.assertIsNone(self.flow.install_authorization)

    def test_disconnect_during_install_reports_unknown(self):
        self.verified(); self.flow.event('halt','连接已断开')
        self.assertEqual(self.flow.phase,'unknown');self.assertIsNone(self.flow.install_authorization)
        self.reply(status(mode=2,epoch=2))
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_invalid_shape_does_not_consume_flash_check(self):
        self.verified();self.reply(status(mode=2,epoch=2));q=len(self.sent)-1
        self.assertFalse(self.s.receive(0xC0,q,b'\0\x30'))
        self.assertIn(q,self.s.jobs)
        self.reply(self.flash());self.assertEqual(self.sent[-1][1],b'\x43')

    def test_cancel_after_flash_query_prevents_late_activation(self):
        self.verified();self.reply(status(mode=2,epoch=2));q=len(self.sent)-1
        self.s.cancel_stage();count=len(self.sent)
        self.assertTrue(self.s.receive(0xC0,q,self.flash()))
        self.assertEqual(len(self.sent),count)
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_replaced_candidate_does_not_use_old_activation_callback(self):
        self.verified();self.reply(status(mode=2,epoch=2));q=len(self.sent)-1
        self.s.verified_image=dict(self.s.verified_image)
        self.assertTrue(self.s.receive(0xC0,q,self.flash()))
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_status_expires_while_flash_check_queued(self):
        self.verified();self.reply(status(mode=2,epoch=2));self.clock.t+=.5;self.s.status_at-=2
        self.reply(self.flash())
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_target_capability_loss_while_flash_check_pending(self):
        self.verified();self.reply(status(mode=2,epoch=2));self.s.status['caps'] &= ~0x80
        self.reply(self.flash())
        self.assertFalse(any(p[1][0] == 0x43 for p in self.sent))

    def test_confirmed_package_is_immutable_for_authorization(self):
        self.flow.begin_confirmed(self.package)
        self.package['version']=8;self.package['target']=2
        self.assertEqual(self.flow.install_authorization[1:3],(1,7))
        self.assertEqual(self.flow.package['target'],1)

    def test_release_old_session_error_never_starts_new_upload(self):
        self.flow.begin_confirmed(self.package)
        self.reply(status());self.reply();self.reply();self.reply(status(mode=2,epoch=2))
        self.assertEqual(self.sent[-1][1],b'\x44');self.reply(b'\x06\x44')
        self.assertEqual(self.flow.phase,'error')
        self.assertFalse(self.s.transition)
        self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))

    def test_cancel_while_releasing_old_session_does_not_resume(self):
        self.flow.begin_confirmed(self.package)
        self.reply(status());self.reply();self.reply();self.reply(status(mode=2,epoch=2))
        q=len(self.sent)-1;self.flow.cancel(release=False);count=len(self.sent)
        self.assertTrue(self.s.receive(0xC0,q,b'\0\x44'))
        self.assertEqual(len(self.sent),count)

    def test_old_session_release_timeout_releases_prepare_lock(self):
        self.flow.begin_confirmed(self.package)
        self.reply(status());self.reply();self.reply();self.reply(status(mode=2,epoch=2))
        self.clock.t+=8.01;self.s.tick()
        self.assertEqual(self.flow.phase,'error')
        self.assertFalse(self.s.transition)
        self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pc_vqf_module import App
        cls.ports=patch('pc_vqf_module.list_ports.comports',return_value=[])
        cls.serial=patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('no COM'))
        cls.ports.start();cls.serial.start();cls.a=App();cls.a.withdraw();cls.a.update()

    @classmethod
    def tearDownClass(cls):
        for timer in cls.a.tk.call('after','info'):cls.a.after_cancel(timer)
        cls.a.destroy();cls.ports.stop();cls.serial.stop()

    def setUp(self):
        self.a.ser=None
        self.c=self.a.vehicle.firmware
        self.c.flow=OneClickUpgrade(self.a.vehicle.session,self.c.render,self.c.clear_motion)
        self.c.info.set('');self.c.read_generation=None
        self.c.boot_status=None;self.c.next_boot_query=0
        self.c.render('idle','')

    def tearDown(self):
        self.a.ser=None;self.a.vehicle.session.disconnect()

    def walk(self,w):
        for c in w.winfo_children():
            yield c
            yield from self.walk(c)

    def test_normal_page_has_exact_two_buttons_and_no_edit_fields(self):
        p=self.a.firmware_panel
        buttons=[w['text'] for w in self.walk(p) if w.winfo_class()=='TButton']
        self.assertEqual(buttons,['读取已烧录固件','烧录固件'])
        self.assertFalse(any(w.winfo_class() in ('TEntry','TCombobox') for w in self.walk(p)))
        self.assertFalse(self.a.vehicle.session.jobs)

    def test_original_flash_page_also_uses_two_buttons_and_hides_maintenance(self):
        v=self.a.vehicle
        self.assertIs(v.flash_panel.controller,self.c)
        self.assertEqual(v.maintenance_details.winfo_manager(),'')
        all_buttons=[w['text'] for w in self.walk(v.flash_page) if w.winfo_class()=='TButton']
        for old in ('选择','MAINT 暂存并校验','显式激活已校验镜像','取消并释放升级会话'):
            self.assertNotIn(old,all_buttons)

    def test_home_entry_navigates_to_same_normal_firmware_tab(self):
        self.a.advanced_ui.set(False);self.a.set_advanced_ui();self.a.vehicle.open_upgrade()
        self.assertEqual(self.a.main_tabs.select(),str(self.a.t_firmware))
        self.assertEqual(self.a.main_tabs.tab(self.a.t_firmware,'state'),'normal')

    def test_read_disconnected_never_opens_com_or_submits_commands(self):
        self.c.read();self.assertIn('先选择串口',self.c.progress.get())
        self.assertFalse(self.a.vehicle.session.jobs)

    def test_read_only_queries_status_arm_and_refreshes_version_generation(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        gen=self.a.vehicle.versions.generation
        with patch.object(self.a.vehicle.session,'request') as request:
            self.c.read()
        self.assertEqual([x.args[0] for x in request.call_args_list],[b'\1',b'\x24',b'\x27'])
        self.assertGreater(self.a.vehicle.versions.generation,gen)

    def test_manual_read_has_bounded_wait_not_permanent_spinner(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        with patch.object(self.a.vehicle.session,'request'),patch('firmware_update.time.perf_counter',return_value=100):
            self.c.read()
        with patch('firmware_update.time.perf_counter',return_value=103.01):self.c.tick()
        self.assertIsNone(self.c.read_generation)
        self.assertIn('尚未读到有效版本',self.c.progress.get())

    def test_burn_disconnected_does_not_open_file_picker(self):
        with patch('firmware_update.filedialog.askopenfilename') as picker:self.c.burn()
        picker.assert_not_called();self.assertFalse(self.a.vehicle.session.jobs)

    def test_cancel_file_selection_does_not_confirm_or_write(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        with patch('firmware_update.filedialog.askopenfilename',return_value=''),patch('firmware_update.messagebox.askyesno') as ask:
            self.c.burn()
        ask.assert_not_called();self.assertFalse(self.a.vehicle.session.jobs)

    def test_default_directory_is_separate_user_ota_folder(self):
        self.assertEqual(RELEASE, Path(__file__).resolve().parents[1] / '固件' / 'OTA')

    def test_bundled_manifest_contains_only_three_ota_files(self):
        manifest=json.loads((RELEASE/'SHA256.json').read_text('utf8'))
        self.assertEqual(set(manifest),set(PACKAGES))
        self.assertTrue(all(name.endswith('_OTA.bin') for name in manifest))

    def test_confirm_once_auto_detects_target_and_version(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        with patch('firmware_update.filedialog.askopenfilename',return_value=str(RELEASE/PACKAGES[1])), \
             patch('firmware_update.messagebox.askyesno',return_value=True) as ask, \
             patch.object(self.c.flow,'begin_confirmed') as begin:
            self.c.burn()
        ask.assert_called_once();begin.assert_called_once()
        expected_version=struct.unpack('<I',(RELEASE/PACKAGES[1]).read_bytes()[-4:])[0]
        p=begin.call_args.args[0];self.assertEqual((p['target'],p['version']),(1,expected_version))
        self.assertIn('安装并重启',ask.call_args.args[1])
        self.assertIn(f'待安装包版本：{expected_version}',self.c.info.get())

    def test_cancel_confirmation_never_prepares_or_stages(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        with patch('firmware_update.filedialog.askopenfilename',return_value=str(RELEASE/PACKAGES[1])), \
             patch('firmware_update.messagebox.askyesno',return_value=False),patch.object(self.c.flow,'begin_confirmed') as begin:
            self.c.burn()
        begin.assert_not_called();self.assertFalse(self.a.vehicle.session.jobs)

    def test_invalid_file_never_confirms(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        with patch('firmware_update.filedialog.askopenfilename',return_value=str(RELEASE/'F407_BOOT.hex')), \
             patch('firmware_update.messagebox.askyesno') as ask:self.c.burn()
        ask.assert_not_called();self.assertFalse(self.a.vehicle.session.jobs)

    def test_busy_disables_both_views_and_blocks_duplicate_reads_and_burns(self):
        self.c.flow.phase='prepare';self.c.render('prepare','busy')
        for p in (self.a.firmware_panel,self.a.vehicle.flash_panel):
            self.assertEqual(str(p.read_button['state']),'disabled')
            self.assertEqual(str(p.burn_button['state']),'disabled')
        with patch('firmware_update.filedialog.askopenfilename') as picker:
            self.c.read();self.c.burn()
        picker.assert_not_called();self.assertFalse(self.a.vehicle.session.jobs)

    def test_stop_revokes_activation_and_marks_result_unknown(self):
        self.c.flow.phase='activate';self.c.flow.install_authorization=('confirmed',)
        self.c.interrupt()
        self.assertIsNone(self.c.flow.install_authorization)
        self.assertEqual(self.c.flow.phase,'unknown')
        self.assertIsNone(self.a.vehicle.session.verified_image)

    def test_maintenance_expand_never_submits_commands(self):
        v=self.a.vehicle
        for flag in (True,False):
            v.maintenance_expanded.set(flag);v.toggle_maintenance()
        self.assertEqual(v.maintenance_details.winfo_manager(),'')
        self.assertFalse(v.session.jobs)

    def test_manual_mode_change_blocked_during_burn_but_stop_remains_available(self):
        self.c.flow.phase='upload'
        fn=Mock()
        with patch('vehicle_ui.messagebox.showwarning'):self.a.vehicle.action(fn)
        fn.assert_not_called()
        with patch.object(self.a.vehicle.session,'stop') as stop:self.a.vehicle.action(self.a.vehicle.stop)
        stop.assert_called_once()


class ConsolidatedFlowTests(unittest.TestCase):
    setUp = OneClickTests.setUp
    send = FlowTests.send
    event = FlowTests.event
    reply = FlowTests.reply
    prepared = OneClickTests.prepared
    verified = OneClickTests.verified
    flash = OneClickTests.flash

    def test_candidate_replaced_before_status_cannot_inherit_authorization(self):
        self.verified()
        self.s.verified_image = dict(self.s.verified_image, version=8, image=ota_image(1,8))
        self.reply(status(mode=2, epoch=2))
        self.assertEqual(self.flow.phase, 'error')
        self.assertFalse(any(p[1][0] in (0x30,0x43) for p in self.sent))

    def test_submitted_blocks_next_burn_and_survives_disconnect_and_stop(self):
        self.verified();self.reply(status(mode=2,epoch=2));self.reply(self.flash());self.reply()
        self.assertTrue(self.flow.busy);self.assertFalse(self.flow.transferring)
        with self.assertRaises(ValueError):self.flow.begin_confirmed(self.package)
        self.flow.cancel(release=False);self.assertTrue(self.flow.awaiting_install)
        self.flow.event('halt','连接已断开');self.assertEqual(self.flow.phase,'unknown')
        with self.assertRaises(ValueError):self.flow.begin_confirmed(self.package)


class ConsolidatedPanelTests(unittest.TestCase):
    setUpClass = classmethod(PanelTests.setUpClass.__func__)
    tearDownClass = classmethod(PanelTests.tearDownClass.__func__)
    setUp = PanelTests.setUp
    tearDown = PanelTests.tearDown
    walk = PanelTests.walk

    def wait_fixture(self, target=1):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True)
        self.c.flow.package=dict(target=target,version=7,image=ota_image(target,7))
        self.c.flow.install_baseline=dict(boot=11,imu_boot=21,imu_build=6)
        self.c.flow.wait_started=100
        self.c.flow.phase='submitted'
        self.a.vehicle.versions.info=dict(at=101,boot=12,build=7,imu_boot=22,imu_valid=True,imu_build=7,f407_compatible=True)
        self.a.vehicle.session.status=dict(build=7,fatal=0,lease=0)
        self.a.vehicle.session.status_at=self.a.vehicle.session.clock()

    def test_wait_keeps_read_available_but_burn_and_mode_disabled(self):
        self.wait_fixture();self.c.render('submitted','wait')
        for p in (self.a.firmware_panel,self.a.vehicle.flash_panel):
            self.assertEqual(str(p.read_button['state']),'normal')
            self.assertEqual(str(p.burn_button['state']),'disabled')
        with patch.object(self.a.vehicle.session,'request') as request:self.c.read()
        self.assertEqual(request.call_count,3)
        with patch('firmware_update.filedialog.askopenfilename') as picker:self.c.burn()
        picker.assert_not_called()

    def test_new_imu_boot_and_build_complete_without_restoring_motion(self):
        self.wait_fixture()
        with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
        self.assertEqual(self.c.flow.phase,'complete')
        self.assertFalse(self.a.vehicle.unlocked.get());self.assertFalse(self.a.motor_armed.get())
        self.assertFalse(self.a.vehicle.session.jobs)

    def test_old_or_wrong_or_stale_or_missing_baseline_cannot_unlock(self):
        for change in ({'imu_boot':21},{'imu_build':8},{'imu_valid':False},{'at':99},{'at':0}):
            self.wait_fixture();self.a.vehicle.versions.info.update(change)
            with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
            self.assertTrue(self.c.flow.awaiting_install,change)
        self.wait_fixture();self.c.flow.install_baseline={}
        with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
        self.assertTrue(self.c.flow.awaiting_install)

    def test_arm_unbound_version_never_auto_confirms(self):
        self.wait_fixture(2)
        with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
        self.assertTrue(self.c.flow.awaiting_install)

    def test_f407_requires_confirmed_boot_metadata(self):
        self.wait_fixture(0)
        with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
        self.assertTrue(self.c.flow.awaiting_install)
        for bad in ({'state':5},{'pending':8},{'current':8},{'at':99}):
            self.c.boot_status=dict(at=101,queried_at=100.5,connection=self.a.vehicle.session.connection_generation,flow_generation=self.c.flow.generation,identity_boot=12,state=0,current=7,pending=0,size=len(self.c.flow.package['image']),crc=binascii.crc32(self.c.flow.package['image']))
            self.c.boot_status.update(bad)
            with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
            self.assertTrue(self.c.flow.awaiting_install)
        self.c.boot_status=dict(at=101,queried_at=100.5,connection=self.a.vehicle.session.connection_generation,flow_generation=self.c.flow.generation,identity_boot=12,state=0,current=7,pending=0,size=len(self.c.flow.package['image']),crc=binascii.crc32(self.c.flow.package['image']))
        with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()
        self.assertEqual(self.c.flow.phase,'complete')

    def confirmed_boot(self, **changes):
        self.wait_fixture(0)
        image=self.c.flow.package['image']
        self.c.boot_status=dict(at=101,queried_at=100.5,connection=self.a.vehicle.session.connection_generation,flow_generation=self.c.flow.generation,identity_boot=12,state=0,current=7,pending=0,size=len(image),crc=binascii.crc32(image))
        self.c.boot_status.update(changes)
        with patch('firmware_update.time.perf_counter',return_value=102):self.c.verify_install()

    def test_confirmed_legacy_metadata_can_retain_current_candidate_version(self):
        self.confirmed_boot(pending=7)
        self.assertEqual(self.c.flow.phase,'complete')

    def test_confirmed_boot_wrong_image_crc_does_not_complete(self):
        self.confirmed_boot(crc=123)
        self.assertTrue(self.c.flow.awaiting_install)

    def test_confirmed_boot_wrong_image_size_does_not_complete(self):
        self.confirmed_boot(size=1)
        self.assertTrue(self.c.flow.awaiting_install)

    def test_confirmed_boot_missing_image_evidence_does_not_complete(self):
        self.confirmed_boot(size=None,crc=None)
        self.assertTrue(self.c.flow.awaiting_install)

    def test_explicit_manual_resolution_is_local_and_cancel_does_nothing(self):
        self.wait_fixture(2)
        with patch('firmware_update.messagebox.askyesno',return_value=False):self.c.resolve_wait()
        self.assertTrue(self.c.flow.awaiting_install)
        with patch('firmware_update.messagebox.askyesno',return_value=True):self.c.resolve_wait()
        self.assertEqual(self.c.flow.phase,'idle');self.assertFalse(self.a.vehicle.session.jobs)
        self.assertIn('人工',self.c.progress.get())

    def test_boot_query_is_reachable_readonly_during_wait(self):
        self.wait_fixture(0)
        labels=[w['text'] for w in self.walk(self.a.vehicle.maintenance_details) if w.winfo_class()=='TButton']
        self.assertIn('读取 F407 启动状态',labels)
        with patch.object(self.a.vehicle.session,'request') as req:
            self.a.vehicle.action(self.c.read_boot_state)
        self.assertEqual(req.call_args.args[0],b'\x45')
        payload=b'\0\x45'+struct.pack('<7I',0,7,0,0,6,512,123)
        with patch('firmware_update.time.perf_counter',return_value=101):req.call_args.args[1](payload,None)
        self.assertEqual(self.c.boot_status['current'],7)
        self.assertEqual((self.c.boot_status['size'],self.c.boot_status['crc']),(512,123))


class FreshBaselineFlowTests(unittest.TestCase):
    setUp = OneClickTests.setUp
    send = FlowTests.send
    event = FlowTests.event
    reply = FlowTests.reply
    prepared = OneClickTests.prepared

    def waiting(self):
        self.callbacks = []
        self.flow.baseline_refresher = self.callbacks.append
        self.prepared()
        self.assertEqual(self.flow.phase, 'prepare')
        self.assertTrue(self.s.transition)
        self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))

    def test_fresh_query_is_mandatory_no_cached_fallback(self):
        self.flow.baseline_refresher = None
        self.flow.install_baseline = dict(boot=1, imu_boot=13, imu_valid=True)
        self.prepared()
        self.assertEqual(self.flow.phase, 'error'); self.assertFalse(self.s.transition)
        self.assertIsNone(self.flow.install_baseline)
        self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))

    def test_fresh_identity_copied_before_first_staging_request(self):
        self.waiting();info = dict(boot=12, imu_boot=14, imu_valid=True)
        self.callbacks[0](info, None);info['imu_boot'] = 99
        self.assertEqual(self.flow.install_baseline['imu_boot'], 14)
        self.assertEqual(self.flow.phase, 'upload');self.assertFalse(self.s.transition)
        self.assertEqual(self.sent[-1][1][0], 0x40)

    def test_failed_query_cannot_begin_staging(self):
        self.waiting();self.callbacks[0](None, 'query timeout')
        self.assertEqual(self.flow.phase, 'error');self.assertFalse(self.s.transition)
        self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))

    def test_cancel_during_query_drops_late_callback(self):
        self.waiting();self.flow.cancel(release=False);count=len(self.sent)
        self.callbacks[0](dict(boot=12, imu_boot=14, imu_valid=True), None)
        self.assertEqual(self.flow.phase, 'idle');self.assertEqual(len(self.sent),count)
        self.assertIsNone(self.flow.install_baseline)

    def test_invalid_or_incompatible_fresh_identity_rejected(self):
        for info in (None, dict(boot=0,imu_valid=True), dict(boot=12,imu_valid=False)):
            self.setUp();self.waiting();self.callbacks[0](info,None)
            self.assertEqual(self.flow.phase,'error');self.assertFalse(self.s.transition)
            self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))

    def test_status_expiry_mode_fault_lease_rechecked_after_query(self):
        for change in ('expiry','mode','fatal','lease'):
            self.setUp();self.waiting()
            if change=='expiry':self.clock.t+=2
            else:self.s.status[change]=0 if change=='mode' else 1
            self.callbacks[0](dict(boot=12,imu_boot=14,imu_valid=True),None)
            self.assertEqual(self.flow.phase,'error',change);self.assertFalse(self.s.transition)
            self.assertFalse(any(p[1][0] == 0x40 for p in self.sent))

    def test_f407_refresh_does_not_require_an_online_imu(self):
        self.package.update(target=0,image=ota_image(0,7))
        self.waiting();self.callbacks[0](dict(boot=12,imu_valid=False),None)
        self.assertEqual(self.flow.phase,'upload')


class FreshBaselineControllerTests(unittest.TestCase):
    setUpClass = classmethod(PanelTests.setUpClass.__func__)
    tearDownClass = classmethod(PanelTests.tearDownClass.__func__)

    def setUp(self):
        from types import SimpleNamespace
        self.a.ser=SimpleNamespace(is_open=True);self.c=self.a.vehicle.firmware
        self.c.flow=OneClickUpgrade(self.a.vehicle.session,self.c.render,self.c.clear_motion,
                                   baseline_refresher=self.c.refresh_install_baseline)
        self.c.flow.phase='prepare';self.c.baseline_request=None
        self.v=self.a.vehicle.versions;self.old_clock=self.v.clock;self.now=100.
        self.v.clock=lambda:self.now;self.v.reset(True)
        self.time_patch=patch('firmware_update.time.perf_counter',side_effect=lambda:self.now)
        self.time_patch.start();self.done=Mock()

    def tearDown(self):
        self.time_patch.stop();self.v.clock=self.old_clock;self.v.reset(False)
        self.c.baseline_request=None;self.c.flow.phase='idle';self.a.ser=None

    def query(self, seq=200):
        with patch.object(self.v,'send',return_value=seq):self.c.refresh_install_baseline(self.done)

    def report(self, compatible=1, generation=None, seq=200, at=None):
        from test_device_versions import protocol
        return self.v.receive(0xA1,seq,protocol(imu_boot=14,compatible=compatible),
                    ('device_versions',self.v.generation if generation is None else generation),
                    self.now if at is None else at)

    def test_dedicated_query_retires_cached_report_and_previous_generation(self):
        old_generation=self.v.generation
        self.v.info=dict(boot=12,imu_boot=13,at=99.)
        self.query();self.assertIsNone(self.v.info)
        self.assertFalse(self.report(generation=old_generation))
        self.c.service_baseline();self.done.assert_not_called()
        self.assertTrue(self.report());self.c.service_baseline()
        self.done.assert_called_once();self.assertEqual(self.done.call_args.args[0]['imu_boot'],14)
        self.assertIsNone(self.done.call_args.args[1])

    def test_timeout_and_queue_full_have_one_failure_callback(self):
        for seq in (200,None):
            self.done.reset_mock();self.query(seq)
            self.now+=1.26;self.v.tick(True,paused=True);self.c.service_baseline();self.c.service_baseline()
            self.done.assert_called_once();self.assertIsNone(self.done.call_args.args[0])
            self.assertIsNotNone(self.done.call_args.args[1])

    def test_late_or_future_receipt_cannot_capture_baseline(self):
        for now,received in ((100.3,100.),(100.,100.01)):
            self.now=100.;self.done.reset_mock();self.query();self.now=now
            self.assertFalse(self.report(at=received));self.c.service_baseline()
            self.done.assert_called_once();self.assertIsNotNone(self.done.call_args.args[1])

    def test_connection_generation_change_fails_query(self):
        self.query();self.v.reset(True);self.c.service_baseline()
        self.done.assert_called_once();self.assertIsNotNone(self.done.call_args.args[1])

    def test_old_flow_or_cancelled_generation_does_not_receive_callback(self):
        self.query();self.c.flow.generation+=1;self.c.service_baseline();self.done.assert_not_called()
        self.query();self.c.flow=OneClickUpgrade(self.a.vehicle.session,self.c.render,self.c.clear_motion)
        self.c.flow.phase='prepare';self.c.service_baseline();self.done.assert_not_called()

    def test_unsupported_protocol_info_fails_query(self):
        self.query();self.assertFalse(self.v.receive(0xFF,200,b'\x21\1',
                     ('device_versions',self.v.generation),self.now));self.c.service_baseline()
        self.done.assert_called_once();self.assertIsNotNone(self.done.call_args.args[1])



if __name__ == '__main__': unittest.main()
