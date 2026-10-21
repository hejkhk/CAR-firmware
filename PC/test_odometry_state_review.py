"""Four PR23 lifecycle/subscription review regressions; no physical device IO."""
import struct,time,types,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import odometry_live as live
from odometry_recording import OdomRecording
from test_odometry_live import packet

class StateReviewTests(unittest.TestCase):
    def panel(self):
        session=NS(status={'caps':0x800},status_at=time.monotonic(),request=Mock())
        drive=NS(confirmed=NS(get=lambda:True),dirs=[NS(get=lambda:0) for _ in range(4)])
        app=NS(f407_protocol_received=True,f407_protocol_compatible=True,f407_capabilities=0x800,f103_capabilities=0x800,f103_protocol_compatible=True,
               vehicle=NS(session=session),drive_ui=drive,f407_check_sync_freshness=Mock(),
               f407_pc_sync_valid=True,serial_open_token=1,f407_boot_id=42,f407_minus_pc_us=0)
        m=OdomRecording();m.bind_connection(1)
        p=NS(app=app,model=m,start_pending=False,start_generation=0,connection=lambda:1,refresh=Mock())
        drive.recording_panel=p;drive.on_odometry_sample=Mock(return_value=True)
        return p
    def fault(self,p,flags=6,reason=4):
        data=packet(flags=flags);data[3]=reason
        with patch('odometry_live.time.perf_counter_ns',return_value=1060000000):
            self.assertFalse(live.receive(p.app,1060000,data))
    def test_inactive_fault_requires_clear_and_preserves_totals(self):
        p=self.panel();p.model.have_data=True;p.model.distance_m=.6;p.model.source_identity=(42,1)
        self.fault(p);self.assertTrue(p.model.clear_required);self.assertFalse(p.model.recording)
        self.assertEqual(p.model.distance_m,.6);self.assertIn('清零',p.model.status)
    def test_start_after_inactive_fault_does_not_submit_same_config(self):
        p=self.panel();p.model.have_data=True;self.fault(p);live.start(p)
        p.app.vehicle.session.request.assert_not_called();self.assertFalse(p.start_pending)
    def test_explicit_clear_after_fault_requests_new_epoch(self):
        p=self.panel();p.model.have_data=True;self.fault(p);self.assertTrue(p.model.clear_required)
        p.model.clear(0);live.start(p)
        args=p.app.vehicle.session.request.call_args.args;self.assertEqual(args[0][3],1)
        args[1](b'\0\x60',None);self.assertTrue(p.model.recording)
    def test_repeated_old_fault_after_clear_cannot_cancel_new_rearm(self):
        p=self.panel();p.model.have_data=True;self.fault(p);self.assertTrue(p.model.clear_required)
        p.model.clear(0);self.fault(p);self.assertFalse(p.model.clear_required)
        live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        self.fault(p);self.assertTrue(p.start_pending);self.assertFalse(p.model.clear_required)
        callback(b'\0\x60',None);self.assertTrue(p.model.recording)
    def test_new_fault_epoch_after_clear_latches_again(self):
        p=self.panel();self.fault(p);p.model.clear(0);data=packet(flags=6,epoch=2)
        with patch('odometry_live.time.perf_counter_ns',return_value=1060000000):
            self.assertFalse(live.receive(p.app,1060000,data))
        self.assertTrue(p.model.clear_required)
    def test_fault_before_first_sample_also_requires_rearm(self):
        p=self.panel();p.model.start(0);self.fault(p)
        self.assertTrue(p.model.clear_required);self.assertFalse(p.model.recording)
    def test_fault_invalidates_inflight_start_ack(self):
        p=self.panel();p.model.have_data=True;live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        self.fault(p);callback(b'\0\x60',None)
        self.assertFalse(p.model.recording);self.assertFalse(p.start_pending);self.assertTrue(p.model.clear_required)
    def test_ordinary_inactive_warmup_does_not_discard_previous_segment(self):
        p=self.panel();p.model.have_data=True;p.model.distance_m=.6;self.fault(p,flags=4,reason=0)
        self.assertFalse(p.model.clear_required);self.assertEqual(p.model.distance_m,.6)
    def test_cached_caps_without_current_compatibility_do_not_start(self):
        p=self.panel();p.app.f103_protocol_compatible=False;live.start(p)
        p.app.vehicle.session.request.assert_not_called();self.assertFalse(p.model.recording)
        self.assertIn('103-1',p.model.status)
    def test_missing_current_compatibility_is_not_assumed_true(self):
        p=self.panel();del p.app.f103_protocol_compatible;live.start(p)
        p.app.vehicle.session.request.assert_not_called()
    def test_compatibility_lost_while_setup_ack_pending_does_not_start(self):
        p=self.panel();live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        p.app.f103_protocol_compatible=False;callback(b'\0\x60',None)
        self.assertFalse(p.model.recording);self.assertFalse(p.start_pending)
    def test_malformed_fault_frame_does_not_latch_model(self):
        p=self.panel();p.model.have_data=True;data=packet(flags=6);data[1]=99
        with patch('odometry_live.time.perf_counter_ns',return_value=1060000000):
            self.assertFalse(live.receive(p.app,1060000,data))
        self.assertFalse(p.model.clear_required)

if __name__=='__main__':unittest.main()
