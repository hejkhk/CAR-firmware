"""升级重连后的安装核验及UI解锁回归；真实Tk/Session，禁止物理串口。"""
import binascii
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock
from firmware_update import OneClickUpgrade
import test_firmware_update as panel_tests
from test_vehicle import ota_image

class ReconnectInstallTests(unittest.TestCase):
    setUpClass=classmethod(panel_tests.PanelTests.setUpClass.__func__)
    tearDownClass=classmethod(panel_tests.PanelTests.tearDownClass.__func__)
    def setUp(self):
        self.a.ser=SimpleNamespace(is_open=True);self.c=self.a.vehicle.firmware
        self.c.flow=OneClickUpgrade(self.a.vehicle.session,self.c.render,self.c.clear_motion)
        self.s=self.a.vehicle.session;self.s.jobs.clear();self.s.transition=False;self.s.lease_until=0
        self.now=102.;self.clock=patch('firmware_update.time.perf_counter',side_effect=lambda:self.now);self.clock.start()
        self.image=ota_image(0,7);self.c.flow.package=dict(target=0,version=7,image=self.image)
        self.c.flow.install_baseline=dict(boot=11,build=6)
        self.c.flow.wait_started=100.;self.c.flow.phase='unknown'
        self.a.vehicle.versions.info=dict(at=101.,boot=11,build=7,f407_compatible=True)
        self.s.status=dict(build=7,mode=0,epoch=2,fatal=0,lease=0,caps=0xfff,motion_flags=0,time_us=100,token=0)
        self.s.status_at=101.;self.s.clock=lambda:self.now
        self.c.boot_status=None;self.c.read_generation=None
        self.a.vehicle.unlocked.set(False);self.a.motor_armed.set(False)
    def tearDown(self):
        self.clock.stop();self.a.ser=None;self.s.disconnect()
        import time
        self.s.clock=time.monotonic
    def metadata(self,**changes):
        image=self.c.flow.package['image']
        p=dict(at=101.,queried_at=100.5,state=0,current=7,pending=7,size=len(image),crc=binascii.crc32(image),
               connection=self.s.connection_generation,flow_generation=self.c.flow.generation,identity_boot=11)
        p.update(changes);self.c.boot_status=p
    def test_same_boot_counter_after_power_loss_accepts_exact_confirmed_image(self):
        self.metadata();self.c.verify_install();self.assertEqual(self.c.flow.phase,'complete')
        self.assertFalse(self.c.flow.busy);self.assertIn('启动标识未变化',self.c.progress.get())
    def test_same_version_reinstall_reconciles_current_image_not_claim_new_reboot(self):
        self.c.flow.install_baseline['build']=7;self.metadata();self.c.verify_install()
        self.assertEqual(self.c.flow.phase,'complete');self.assertIn('不据此判定本次重启',self.c.progress.get())
    def test_complete_reenables_burn_and_mode_but_never_motion(self):
        self.metadata();self.c.render('unknown','断开');self.a.refresh_profile(force=True)
        self.assertEqual(str(self.a.mode_selector['state']),'disabled')
        self.c.verify_install();self.a.refresh_profile(force=True)
        self.assertEqual(str(self.a.firmware_panel.burn_button['state']),'normal')
        self.assertEqual(str(self.a.mode_selector['state']),'readonly')
        self.assertFalse(self.a.vehicle.unlocked.get());self.assertFalse(self.a.motor_armed.get());self.assertFalse(self.s.jobs)
    def test_new_boot_still_accepts_current_bound_metadata(self):
        self.a.vehicle.versions.info['boot']=12;self.metadata(identity_boot=12)
        self.c.verify_install();self.assertEqual(self.c.flow.phase,'complete')
    def test_old_connection_metadata_cannot_complete_even_with_new_boot(self):
        self.a.vehicle.versions.info['boot']=12;self.metadata(identity_boot=12,connection=self.s.connection_generation-1)
        self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)
    def test_another_flow_metadata_cannot_complete(self):
        self.a.vehicle.versions.info['boot']=12;self.metadata(identity_boot=12,flow_generation=self.c.flow.generation-1)
        self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)
    def test_old_identity_metadata_cannot_complete_new_identity(self):
        self.a.vehicle.versions.info['boot']=12;self.metadata(identity_boot=11)
        self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)
    def test_crc_size_state_and_version_are_not_relaxed(self):
        for bad in (dict(crc=123),dict(size=1),dict(state=5),dict(current=8),dict(pending=8),dict(at=99),dict(queried_at=99)):
            self.metadata(**bad);self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install,bad)
    def test_missing_baseline_or_incompatible_info_still_blocks(self):
        self.metadata();self.c.flow.install_baseline={};self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)
        self.c.flow.install_baseline=dict(boot=11,build=6);self.a.vehicle.versions.info['f407_compatible']=False
        self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)
    def test_stale_faulted_busy_or_wrong_status_still_blocks(self):
        self.metadata()
        for bad in (dict(fatal=1),dict(lease=1),dict(build=6)):
            old=self.s.status;self.s.status=dict(old,**bad);self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install,bad);self.s.status=old
        self.s.status_at=99.;self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)
    def query(self):
        self.cb=None
        def request(payload,callback=None,**kw):self.assertEqual(payload,b'\x45');self.cb=callback;return 71
        with patch.object(self.s,'request',side_effect=request):self.c.read_boot_state()
        self.assertIsNotNone(self.cb)
    def reply_metadata(self):
        image=self.image;self.cb(b'\0\x45'+struct.pack('<7I',0,7,7,0,6,len(image),binascii.crc32(image)),None)
    def test_boot_query_binds_connection_flow_and_current_identity(self):
        self.query();self.now+=.05;self.reply_metadata();b=self.c.boot_status
        self.assertEqual((b.get('connection'),b.get('flow_generation'),b.get('identity_boot')),(self.s.connection_generation,self.c.flow.generation,11))
    def test_delayed_callback_after_disconnect_does_not_poison_metadata(self):
        self.query();self.s.connection_generation+=1;self.reply_metadata();self.assertIsNone(self.c.boot_status)
    def test_delayed_callback_after_flow_replacement_is_ignored(self):
        self.query();self.c.flow=OneClickUpgrade(self.s,self.c.render,self.c.clear_motion)
        self.reply_metadata();self.assertIsNone(self.c.boot_status)
    def test_wait_reason_explains_image_evidence_without_replaying_install(self):
        self.metadata(crc=123);self.c.verify_install()
        self.assertIn('CRC',self.c.progress.get());self.assertFalse(self.s.jobs)
    def test_imu_rule_not_relaxed_by_f407_recovery(self):
        self.c.flow.package.update(target=1,image=ota_image(1,7))
        self.c.flow.install_baseline=dict(boot=11,imu_boot=21,imu_build=7)
        self.a.vehicle.versions.info.update(imu_boot=22,imu_build=7,imu_valid=True)
        self.metadata();self.c.verify_install();self.assertTrue(self.c.flow.awaiting_install)

if __name__=='__main__':unittest.main()
