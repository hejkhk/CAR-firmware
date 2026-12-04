import struct
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import odometry_live as live
from odometry_recording import OdomRecording

def packet(t=1_000_000,x=0,path=0,flags=5,boot=42,epoch=1):
    p=bytearray(96);p[:4]=bytes((8,1,flags,1));struct.pack_into('<4Q',p,4,boot,epoch,t,t+60000)
    struct.pack_into('<7f',p,36,x,0,0,path,.15,0,0);p[64]=15;return p

class CodecTests(unittest.TestCase):
    def test_urdf_geometry(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
        from read_car_geometry import geometry
        g=geometry(Path(__file__).resolve().parents[1]/'docs/model/CAR_V4.urdf')
        self.assertAlmostEqual(g['front_track_m'],.23318)
        self.assertAlmostEqual(g['rear_track_m'],.2354)
        self.assertAlmostEqual(g['track_m'],live.TRACK_M)
    def test_configuration(self):
        p=live.configuration([0,0,1,1],True)
        self.assertEqual(len(p),20);self.assertEqual(p[:4],b'\x60\x01\x0f\x01')
        self.assertEqual(struct.unpack_from('<4b',p,16),(1,1,-1,-1))
    def test_invalid_directions(self):
        for d in [[0]*3,[True,0,1,1],[0,0,1,3]]:
            with self.assertRaises(ValueError):live.configuration(d)
    def test_fresh_mapped_source(self):
        p=packet(2_000_000)
        s=live.decode(p,7,42,1_000_000,1_060_000,1_065_000)
        self.assertEqual(s.source_pc_us,1_000_000);self.assertEqual(s.received_pc_us,1_060_000)
    def test_real_trace_changes_record(self):
        m=OdomRecording();m.bind_connection(1);m.start(1_000_000)
        for i in range(10):
            t=1_000_000+i*100000;p=packet(t,i*.015,i*.015)
            self.assertTrue(m.feed(live.decode(p,1,42,0,t+60000,t+60000),t+60000))
        self.assertAlmostEqual(m.distance_m,.135,places=5)
    def test_bad_layout(self):
        for mutate in [lambda p:p.pop(),lambda p:p.__setitem__(1,2),lambda p:p.__setitem__(2,128),lambda p:p.__setitem__(3,99),lambda p:p.__setitem__(65,1)]:
            p=packet();mutate(p)
            with self.assertRaises(ValueError):live.decode(p,1,42,0,1060000,1060000)
    def test_old_boot(self):
        with self.assertRaises(ValueError):live.decode(packet(boot=41),1,42,0,1060000,1060000)
    def test_old_queue(self):
        with self.assertRaises(ValueError):live.decode(packet(),1,42,0,1060000,1400000)
    def test_future_source(self):
        with self.assertRaises(ValueError):live.decode(packet(),1,42,-1000000,1060000,1060000)
    def test_invalid_numerics(self):
        p=packet();struct.pack_into('<f',p,36,float('nan'))
        with self.assertRaises(ValueError):live.decode(p,1,42,0,1060000,1060000)
    def test_missing_wheel_valid_bit_rejected(self):
        p=packet();p[64]=7
        with self.assertRaises(ValueError):live.decode(p,1,42,0,1060000,1060000)
    def test_topic8_is_separate_latest_value(self):
        from vehicle_ui import TelemetryInbox
        inbox=TelemetryInbox();inbox.offer(1,1,b'\7\1');inbox.offer(1,2,packet());inbox.offer(1,3,packet())
        rows=inbox.drain();self.assertEqual(len(rows),2);self.assertEqual(rows[-1][2][0],8)
    def test_response_matching(self):
        from vehicle_protocol import response_matches
        self.assertTrue(response_matches(0xC0,b'\0\x60',live.configuration([0]*4)))
    def test_raw_diagnostics_nan_rejected(self):
        p=packet();struct.pack_into('<f',p,80,float('nan'))
        with self.assertRaises(ValueError):live.decode(p,1,42,0,1060000,1060000)
    def test_disconnected_pending_start_reenables_button(self):
        import tkinter as tk
        from odometry_recording import OdomRecordingPanel
        root=tk.Tk();root.withdraw()
        try:
            app=NS(ser=NS(is_open=True),serial_open_token=2)
            panel=OdomRecordingPanel(app,root);panel.start_pending=True;panel.pending_connection=1;panel.refresh()
            self.assertFalse(panel.start_pending);self.assertEqual(str(panel.start_button['state']),'normal')
        finally:root.destroy()

class WirelessTimeTests(unittest.TestCase):
    def app(self,wifi=True):
        panel=NS(model=OdomRecording(),observed_identity=None)
        return NS(serial_open_token=3,f407_boot_id=42,f407_capabilities=0x800,
                  f407_pc_sync_valid=True,f407_pc_sync_rtt_us=44174,
                  f407_minus_pc_us=85459331,
                  f407_check_sync_freshness=Mock(),ser=NS(_car_wifi=wifi),
                  route_ui=Mock(),drive_ui=NS(recording_panel=panel,on_odometry_sample=Mock(return_value=True)))

    def receive(self,a,source,publication,rx,now):
        payload=packet(source)
        struct.pack_into('<Q',payload,28,publication)
        with patch('odometry_live.time.perf_counter_ns',return_value=now*1000):
            return live.receive(a,rx,payload)

    def test_captured_wifi_route_gap_accepts_fresh_valid_samples(self):
        # 平移 PC 时轴，保留 4.jsonl 的 RTT、时差和连续帧；没有会话凭据。
        for source,published,rx,now in (
            (86256623,86325119,865264,891021),
            (86354341,86425131,965463,990000),
        ):
            a=self.app();self.assertTrue(self.receive(a,source,published,rx,now))
            s=a.route_ui.observe.call_args.args[0]
            self.assertEqual(s.source_pc_us,source-85481418)
            self.assertLess(1000000-s.source_pc_us,250000)
        # 旧的中点校验（仍用于 USB）误拒首帧的发布时刻。
        a=self.app(wifi=False);self.assertFalse(self.receive(a,86256623,86325119,865264,891021))
        a.route_ui.observe.assert_not_called()

    def test_wifi_keeps_possible_future_and_conservative_staleness_checks(self):
        for published,rx,now in ((86481419,1000000,1000000), (86325119,990000,1000000)):
            a=self.app()
            # 未来超出上界 1µs；或中点年龄 240ms、保守龄 262ms。
            source=published-66000 if published==86481419 else 86219331
            self.assertFalse(self.receive(a,source,published,rx,now))
            a.route_ui.observe.assert_not_called()

    def test_wifi_refuses_invalid_bounds(self):
        for delay in (-1,80001,float('nan')):
            a=self.app();a.f407_pc_sync_rtt_us=delay
            self.assertFalse(self.receive(a,86256623,86325119,865264,891021))
            a.route_ui.observe.assert_not_called()

class StartTests(unittest.TestCase):
    def panel(self):
        session=NS(status={'caps':0x800},status_at=time.monotonic(),request=Mock())
        app=NS(f407_protocol_received=True,f407_protocol_compatible=True,f407_capabilities=0x800,f103_capabilities=0x800,f103_protocol_compatible=True,vehicle=NS(session=session),
               drive_ui=NS(confirmed=NS(get=lambda:True),dirs=[NS(get=lambda:0) for _ in range(4)]))
        return NS(app=app,connection=lambda:1,model=OdomRecording(),start_pending=False,start_generation=0,refresh=Mock())
    def test_wireless_records_read_only_current_profile(self):
        p=self.panel();p.app.ser=NS(_car_wifi=True);p.app.vehicle.session.status['caps']|=0x2000
        p.app.drive_ui.dirs=[NS(get=lambda d=d:d) for d in (0,0,1,1)]
        live.start(p);self.assertTrue(p.model.recording);p.app.vehicle.session.request.assert_not_called()
    def test_wireless_never_rearms_discontinuous_history(self):
        p=self.panel();p.app.ser=NS(_car_wifi=True);p.app.vehicle.session.status['caps']|=0x2000
        p.app.drive_ui.dirs=[NS(get=lambda d=d:d) for d in (0,0,1,1)]
        p.model.rearm_required=True;live.start(p)
        self.assertFalse(p.model.recording);p.app.vehicle.session.request.assert_not_called();self.assertIn('USB',p.model.status)
    def test_wifi_host_gap_can_start_new_local_record_only_for_current_epoch(self):
        for same_epoch in (False,True):
            with self.subTest(same_epoch=same_epoch):
                p=self.panel();p.app.ser=NS(_car_wifi=True);p.app.vehicle.session.status['caps']|=0x2000
                p.app.f407_pc_sync_valid=True
                p.app.drive_ui.dirs=[NS(get=lambda d=d:d) for d in (0,0,1,1)]
                t=1_000_000
                p.model.bind_connection(1);p.model.start(t)
                self.assertTrue(p.model.feed(live.decode(packet(t),1,42,0,t+60000,t+60000),t+60000))
                p.model.tick(t+250001)
                self.assertTrue(p.model.transport_break)
                epoch=1 if same_epoch else 2
                t2=t+500000
                p.last_good_sample=live.decode(packet(t2,x=.2,path=.2,epoch=epoch),1,42,0,t2+60000,t2+60000)
                p.observed_identity=(42,epoch)
                with patch('odometry_live.time.perf_counter_ns',return_value=(t2+60000)*1000):
                    live.start(p,resegment=True)
                self.assertEqual(p.model.recording,same_epoch)
                self.assertEqual(p.model.distance_m,0)
                p.app.vehicle.session.request.assert_not_called()
    def test_first_record_preserves_embedded_epoch(self):
        p=self.panel();live.start(p)
        self.assertEqual(p.app.vehicle.session.request.call_args.args[0][3],0)
    def test_healthy_local_clear_does_not_request_embedded_reset(self):
        p=self.panel();p.model.have_data=True;p.model.clear(0);live.start(p)
        self.assertEqual(p.app.vehicle.session.request.call_args.args[0][3],0)
    def test_failed_rearm_retains_explicit_reset_requirement(self):
        p=self.panel();p.model.clear_required=True;p.model.clear(0);live.start(p)
        args=p.app.vehicle.session.request.call_args.args
        self.assertEqual(args[0][3],1);args[1](None,'timeout')
        self.assertTrue(p.model.rearm_required)
    def test_setup_is_not_motion(self):
        p=self.panel();live.start(p);self.assertTrue(p.start_pending);self.assertFalse(p.model.recording)
        args=p.app.vehicle.session.request.call_args.args;self.assertEqual(args[0][0],0x60)
        args[1](b'\0\x60',None);self.assertTrue(p.model.recording)
    def test_old_firmware_explains_no_data(self):
        p=self.panel();p.app.f407_capabilities=0;live.start(p)
        self.assertIn('F407',p.model.status);self.assertIn('更新',p.model.status);p.app.vehicle.session.request.assert_not_called()
    def test_old_node_explains_missing_gyro(self):
        p=self.panel();p.app.f103_capabilities=0;live.start(p)
        self.assertIn('103-1',p.model.status);p.app.vehicle.session.request.assert_not_called()
    def test_cancelled_callback_does_not_start(self):
        p=self.panel();live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        p.start_generation+=1;callback(b'\0\x60',None);self.assertFalse(p.model.recording)
    def test_start_configuration_failure(self):
        p=self.panel();p.app.vehicle.session.request.side_effect=RuntimeError('full');live.start(p)
        self.assertFalse(p.start_pending);self.assertIn('full',p.model.status)
    def test_unconfirmed_wheels_dont_start(self):
        p=self.panel();p.app.drive_ui.confirmed.get=lambda:False;live.start(p)
        p.app.vehicle.session.request.assert_not_called()
    def test_invalid_telemetry_preserves_prior_record(self):
        p=self.panel();p.model.bind_connection(1);p.model.start(0);p.model.have_data=True;p.model.distance_m=.5
        p.app.drive_ui.recording_panel=p;p.app.f407_check_sync_freshness=Mock();p.app.f407_pc_sync_valid=True
        p.app.serial_open_token=1;p.app.f407_boot_id=42;p.app.f407_minus_pc_us=0
        with patch('odometry_live.time.perf_counter_ns',return_value=1_060_000_000):
            self.assertFalse(live.receive(p.app,1060000,packet(flags=6)))
        self.assertFalse(p.model.recording);self.assertTrue(p.model.clear_required);self.assertEqual(p.model.distance_m,.5)

if __name__=='__main__':unittest.main()
