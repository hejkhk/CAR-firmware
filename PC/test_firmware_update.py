"""简洁升级流程离线回归；不打开COM、不擦写实物。"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from firmware_update import read_image, UpgradeFlow, FirmwareUpdateDialog, RELEASE, PACKAGES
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
        self.assertEqual(self.flow.phase, 'error'); self.assertIn('PC0', self.messages[-1][1])
        self.assertIsNone(self.s.verified_image); self.assertEqual(len(self.sent), count)
    def test_arm_error_names_pc1_not_pc0(self):
        self.package.update(image=ota_image(2, 7), target=2); self.prepared(); self.reply(b'\x06\x40')
        self.assertIn('PC1', self.messages[-1][1])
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


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pc_vqf_module import App
        cls.ports = patch('pc_vqf_module.list_ports.comports', return_value=[])
        cls.serial = patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('no COM'))
        cls.ports.start(); cls.serial.start(); cls.a = App(); cls.a.withdraw(); cls.a.update()
    @classmethod
    def tearDownClass(cls):
        for timer in cls.a.tk.call('after', 'info'): cls.a.after_cancel(timer)
        cls.a.destroy(); cls.serial.stop(); cls.ports.stop()
    def setUp(self):
        self.d = FirmwareUpdateDialog(self.a.vehicle); self.a.vehicle.upgrade_wizard = self.d
        self.d.withdraw(); self.a.update()
    def tearDown(self):
        self.a.vehicle.upgrade_wizard = None; self.d.destroy()
    def test_default_imu_and_no_io_on_open(self):
        self.assertEqual(self.d.package['target'], 1)
        self.assertFalse(self.a.vehicle.session.jobs)
        self.assertEqual(str(self.d.install_button['state']), 'disabled')
    def test_singleton_window_entry(self):
        old = self.d; self.a.vehicle.open_upgrade()
        self.assertIs(self.a.vehicle.upgrade_wizard, old)
    def test_invalid_file_does_not_send(self):
        self.d.load(''); self.assertIsNone(self.d.package)
        self.d.upload(); self.assertFalse(self.a.vehicle.session.jobs)
    def test_user_cancels_upload_confirmation_no_commands(self):
        with patch('firmware_update.messagebox.askyesno', return_value=False): self.d.upload()
        self.assertFalse(self.a.vehicle.session.jobs)
    def test_install_button_is_not_authority(self):
        with patch('firmware_update.messagebox.askyesno', side_effect=AssertionError('must not confirm')):
            self.d.install()
        self.assertFalse(self.a.vehicle.session.jobs)
    def test_disconnect_after_install_confirmation_is_unknown_not_cancelled(self):
        self.d.flow.phase = 'activate'
        self.d.event('halt', '连接已断开；重新连接后需显式启动')
        self.assertEqual(self.d.flow.phase, 'unknown')
        self.assertIn('安装结果待核验', self.d.progress.get())
        self.assertEqual(str(self.d.install_button['state']), 'disabled')


if __name__ == '__main__': unittest.main()
