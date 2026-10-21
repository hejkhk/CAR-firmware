"""Normal-mode inventory must initialize live odometry without opening the pose page."""
import struct,time,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import test_firmware_update as panels
from test_device_versions import protocol
from odometry_recording import OdomRecording
import odometry_live as live

class CapabilityRouteTests(unittest.TestCase):
    setUpClass=classmethod(panels.PanelTests.setUpClass.__func__)
    tearDownClass=classmethod(panels.PanelTests.tearDownClass.__func__)
    def setUp(self):
        a=self.a;a.ser=NS(is_open=True);a.pending.clear();a.f407_running=False
        a.f407_protocol_received=a.f407_protocol_compatible=a.f103_protocol_compatible=False
        a.f407_capabilities=a.f103_capabilities=0;a.f407_boot_id=a.f103_boot_id=None
        a.vehicle.firmware.flow.phase='idle';a.vehicle.session.transition=False
        a.vehicle.session.status=dict(caps=0xfff,mode=0);a.vehicle.session.status_at=time.monotonic()
        self.v=a.vehicle.versions;self.old_clock=self.v.clock;self.v.clock=time.perf_counter;self.v.reset(True)
        self.panel=NS(app=a,connection=lambda:1,model=OdomRecording(),start_pending=False,start_generation=0,refresh=Mock())
        a.drive_ui.confirmed.set(True)
    def tearDown(self):
        self.v.clock=self.old_clock;self.v.reset(False);self.a.ser=None;self.a.pending.clear()
    def info(self,caps=0xfff,imu_caps=0xeff,**kw):
        p=bytearray(protocol(**kw));struct.pack_into('<I',p,8,caps);p[32:34]=bytes([1,3]);p[37]=2
        struct.pack_into('<I',p,40,imu_caps);struct.pack_into('<HH',p,44,232,256);struct.pack_into('<H',p,62,232)
        return bytes(p)
    def deliver(self,p=None,seq=198,age=0,context=None):
        self.v.reset(True)
        with patch.object(self.v,'send',return_value=seq):self.v.tick(True)
        ctx=('device_versions',self.v.generation) if context is None else context
        self.a.pending[seq]=ctx;stamp=time.perf_counter_ns()//1000-int(age*1e6)
        self.a.handle(0xa1,seq,self.info() if p is None else p,stamp)
    def test_inventory_alone_initializes_capabilities_and_identities(self):
        self.deliver();self.assertEqual((self.a.f407_capabilities,self.a.f103_capabilities),(0xfff,0xeff))
        self.assertEqual((self.a.f407_boot_id,self.a.f103_boot_id),(12,13));self.assertTrue(self.a.f407_protocol_received)
        self.assertTrue(self.a.f407_protocol_compatible);self.assertTrue(self.a.f103_protocol_compatible)
    def test_normal_direct_drive_start_submits_only_nonmotion_configuration(self):
        self.deliver()
        with patch.object(self.a.vehicle.session,'request',return_value=19) as req:
            live.start(self.panel)
        req.assert_called_once();self.assertEqual(req.call_args.args[0][0],0x60);self.assertTrue(self.panel.start_pending)
        self.assertFalse(self.a.f407_running);self.assertFalse(self.panel.model.recording)
    def test_startup_unknown_is_waiting_not_update_advice(self):
        live.start(self.panel);self.assertIn('等待',self.panel.model.status);self.assertNotIn('更新',self.panel.model.status)
    def test_stale_vehicle_status_is_not_old_firmware(self):
        self.deliver();self.a.vehicle.session.status_at-=2
        live.start(self.panel);self.assertIn('状态',self.panel.model.status);self.assertNotIn('不支持',self.panel.model.status)
    def test_bad_inventory_age_cannot_populate_capabilities(self):
        self.deliver(age=.4);self.assertEqual(self.a.f407_capabilities,0);self.assertFalse(self.a.f407_protocol_received)
    def test_wrong_inventory_generation_cannot_populate_capabilities(self):
        self.deliver(context=('device_versions',-1));self.assertEqual(self.a.f407_capabilities,0)
    def test_inventory_error_cannot_populate_capabilities(self):
        self.v.reset(True)
        with patch.object(self.v,'send',return_value=198):self.v.tick(True)
        self.a.pending[198]=('device_versions',self.v.generation)
        self.a.handle(0xff,198,b'\x21\x01',time.perf_counter_ns()//1000)
        self.assertEqual(self.a.f407_capabilities,0)
    def test_true_old_gateway_retains_explicit_update_advice(self):
        self.deliver(self.info(caps=0x7ff));live.start(self.panel)
        self.assertIn('F407',self.panel.model.status);self.assertIn('更新',self.panel.model.status)
    def test_true_old_imu_names_imu_not_gateway(self):
        self.deliver(self.info(imu_caps=0x6ff));live.start(self.panel)
        self.assertIn('103-1',self.panel.model.status);self.assertNotIn('F407不支持',self.panel.model.status)
    def test_current_node_incompatibility_is_not_overridden(self):
        self.deliver(self.info(compatible=0));live.start(self.panel)
        self.assertIn('103-1',self.panel.model.status);self.assertFalse(self.panel.start_pending)
    def test_inventory_updates_reboot_identity_without_starting_display(self):
        self.deliver();self.deliver(self.info(boot=22,imu_boot=23));self.assertEqual(self.a.f407_boot_id,22)
        self.assertEqual(self.a.f103_boot_id,23);self.assertFalse(self.a.f407_running)
    def test_stale_inventory_does_not_authorize_from_old_caps(self):
        self.deliver();self.v.info['at']-=7
        with patch.object(self.a.vehicle.session,'request') as req:live.start(self.panel)
        req.assert_not_called();self.assertIn('等待',self.panel.model.status)

if __name__=='__main__':unittest.main()
