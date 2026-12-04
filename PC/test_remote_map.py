"""Passive map math, continuity and real Tk layout. No physical I/O."""
import math
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

from odometry_recording import OdomSample
from remote_map import RemoteTrace, RemoteMap, screen_point


def sample(t=0, x=0, y=0, yaw=0, path=0, **kw):
    return replace(OdomSample(1, 2, 3, 1_000_000+t, 1_000_000+t,
                              1_000_000+t, x, y, yaw, path), **kw)


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.r = RemoteTrace(); self.r.bind(1, 1_000_000)

    def feed(self, t=0, **kw):
        return self.r.feed(sample(t, **kw), 1_000_000+t)

    def test_sensor_warmup_before_origin_waits_then_starts_automatically(self):
        for t in (0, 100_000, 200_000):
            self.assertFalse(self.feed(t, valid=False, continuous=True))
            self.assertFalse(self.r.model.clear_required)
            self.assertTrue(self.r.model.recording)
            self.assertFalse(self.r.model.have_data)
            self.assertIsNone(self.r.model.previous)
            self.assertEqual((self.r.revision, len(self.r.points)), (0, 0))
        self.assertTrue(self.feed(300_000, x=3, y=4, path=7))
        self.assertEqual(self.r.pose, (0, 0, 0))
        self.assertEqual(self.r.model.distance_m, 0)
        self.assertTrue(self.feed(400_000, x=3.1, y=4, path=7.1))
        self.assertAlmostEqual(self.r.model.distance_m, .1)

    def test_reset_during_warmup_does_not_require_another_clear(self):
        self.r.reset(1_050_000)
        self.assertFalse(self.feed(100_000, valid=False))
        self.assertFalse(self.r.model.clear_required)
        self.assertTrue(self.feed(200_000, x=10, path=10))
        self.assertEqual(self.r.pose, (0, 0, 0))
        self.assertEqual(self.r.model.distance_m, 0)

    def test_explicit_discontinuity_before_origin_still_latches(self):
        self.assertFalse(self.feed(valid=False, continuous=False))
        self.assertTrue(self.r.model.clear_required)
        self.assertFalse(self.feed(100_000, valid=False, continuous=True))
        self.assertFalse(self.feed(200_000))
        self.assertTrue(self.r.model.clear_required)

    def test_waiting_frame_after_origin_preserves_freeze(self):
        self.feed(); self.feed(100_000, x=.1, path=.1)
        before = list(self.r.points)
        self.assertFalse(self.feed(200_000, valid=False, continuous=True))
        self.assertTrue(self.r.model.clear_required)
        self.assertFalse(self.feed(300_000, x=.3, path=.3))
        self.assertEqual(list(self.r.points), before)
        self.assertAlmostEqual(self.r.model.distance_m, .1)

    def test_non_sample_input_still_rejected(self):
        self.assertFalse(self.r.feed(None, 1_000_000))
        self.assertFalse(self.r.model.have_data)

    def test_auto_anchor_transforms_to_first_vehicle_heading(self):
        self.assertTrue(self.feed(x=5, y=6, yaw=math.pi/2, path=10))
        self.assertTrue(self.feed(100_000, x=5, y=6.1, yaw=math.pi/2, path=10.1))
        self.assertAlmostEqual(self.r.pose[0], .1)
        self.assertAlmostEqual(self.r.pose[1], 0)
        self.assertAlmostEqual(self.r.model.distance_m, .1)

    def test_square_closure_uses_measurement_not_button_commands(self):
        self.feed()
        for i, (x, y) in enumerate(((.1, 0), (.1, .1), (0, .1), (0, 0)), 1):
            self.assertTrue(self.feed(i*100_000, x=x, y=y, path=.1*i))
        self.assertAlmostEqual(self.r.model.distance_m, .4)
        self.assertAlmostEqual(self.r.model.displacement_m, 0)
        self.assertEqual(len(self.r.points), 5)

    def test_heading_wrap_and_direction(self):
        self.feed(yaw=math.radians(179))
        self.feed(100_000, yaw=math.radians(-179))
        self.assertAlmostEqual(math.degrees(self.r.pose[2]), 2)
        self.assertEqual(screen_point(1, 2, 400, 300, 10), (180, 140))

    def test_bad_and_stale_samples_do_not_move_map(self):
        self.feed()
        self.assertFalse(self.r.feed(sample(100_000, x=1), 1_400_000))
        self.assertEqual(self.r.pose, (0, 0, 0))
        self.assertFalse(self.feed(100_000, x=math.nan))
        self.assertTrue(self.r.model.clear_required)

    def test_duplicate_and_backwards_samples_ignored(self):
        self.feed(); self.feed(100_000, x=.1, path=.1)
        before = list(self.r.points)
        self.assertFalse(self.feed(100_000, x=.1, path=.1))
        self.assertFalse(self.feed(50_000, x=.05, path=.05))
        self.assertEqual(list(self.r.points), before)

    def test_transport_gap_resumes_current_position_without_join_or_distance(self):
        self.feed(); self.r.tick(1_250_001)
        self.assertTrue(self.r.stale)
        self.assertFalse(self.r.model.clear_required)
        self.assertTrue(self.feed(300_000, x=.3, path=.3))
        self.assertEqual(list(self.r.points), [(0.,0.),None,(.3,0.)])
        self.assertEqual(self.r.model.distance_m, 0)
        self.assertFalse(self.r.stale)
        self.assertTrue(self.feed(400_000, x=.4, path=.4))
        self.assertAlmostEqual(self.r.model.distance_m,.1)
        self.r.reset(1_350_000)
        self.assertTrue(self.feed(400_000, x=4, path=4))
        self.assertEqual(self.r.pose, (0, 0, 0))

    def test_clock_offset_jump_keeps_display_segmented(self):
        self.feed()
        s=sample(100_000,x=.1,path=.1,source_pc_us=1_090_000)
        self.assertTrue(self.r.feed(s,1_100_000))
        self.assertTrue(self.r.had_gap)
        self.assertIn(None,self.r.points)
        self.assertEqual(self.r.model.distance_m,0)

    def test_host_gap_does_not_authorize_impossible_jump(self):
        self.feed()
        self.assertFalse(self.feed(300_000,x=3,path=3))
        self.assertTrue(self.r.model.clear_required)

    def test_disconnect_reconnect_requires_new_origin(self):
        self.feed(); self.r.bind(None); self.r.bind(2)
        self.assertFalse(self.r.feed(sample(100_000, connection=2), 1_100_000))
        self.assertTrue(self.r.model.clear_required)
        self.r.reset(1_200_000)
        self.assertTrue(self.r.feed(sample(300_000, connection=2), 1_300_000))

    def test_reset_while_offline_accepts_next_new_connection(self):
        self.r.bind(None); self.r.reset(1_100_000); self.r.bind(2, 1_100_001)
        self.assertTrue(self.r.feed(sample(200_000, connection=2), 1_200_000))

    def test_epoch_boot_and_invalid_continuity_freeze(self):
        for changes in ({'boot': 4}, {'epoch': 4}, {'continuous': False}, {'valid': False}):
            with self.subTest(changes=changes):
                self.setUp(); self.feed()
                self.assertFalse(self.feed(100_000, **changes))
                self.assertTrue(self.r.model.clear_required)

    def test_limited_trace_but_full_distance_retained(self):
        for i in range(6100):
            self.assertTrue(self.feed(i*100_000, x=i*.01, path=i*.01))
        self.assertEqual(len(self.r.points), 6000)
        self.assertTrue(self.r.trimmed)
        self.assertAlmostEqual(self.r.model.distance_m, 60.99)

    def test_plot_decimation_does_not_decimate_accounting(self):
        for i in range(11):
            self.feed(i*10_000, x=i*.001, path=i*.001)
        self.assertEqual(len(self.r.points), 2)
        self.assertAlmostEqual(self.r.model.distance_m, .01)

    def test_reset_drops_queued_pre_reset_samples(self):
        self.feed(); self.r.reset(1_100_000)
        self.assertFalse(self.r.feed(sample(50_000), 1_150_000))
        self.assertFalse(self.r.model.have_data)


class WidgetTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk(); self.root.geometry('580x560')
        self.map = RemoteMap(self.root); self.root.update_idletasks()

    def tearDown(self):
        self.root.destroy()

    def test_blank_map_has_no_fabricated_heading(self):
        self.map.refresh(None, True)
        self.assertFalse(self.map.canvas.find_withtag('heading'))
        self.assertIn('—', self.map.metrics.get())

    def test_render_freeze_zoom_and_no_repaint_when_unchanged(self):
        v = self.map; t = time.perf_counter_ns()//1000
        v.trace.bind(1, t-1000)
        s = sample(source_us=t, source_pc_us=t, received_pc_us=t)
        v.observe(s); v.refresh(1, True)
        self.assertTrue(v.canvas.find_withtag('heading'))
        with patch.object(v, 'draw') as draw:
            v.refresh(1, True); draw.assert_not_called()
        v.zoom_to(100); self.assertEqual(v.zoom, 8)
        v.refresh(None, True)
        self.assertIn('冻结', v.status.get())
        self.assertEqual(v.canvas.itemcget(v.canvas.find_withtag('heading')[0], 'fill'), '#8794a5')

    def test_hidden_map_does_not_draw(self):
        with patch.object(self.map, 'draw') as draw:
            self.map.refresh(1, False); draw.assert_not_called()


class IntegrationTests(unittest.TestCase):
    def test_production_warmup_packet_recovers_without_clear_or_motion(self):
        import odometry_live as live
        from test_odometry_live import StartTests, packet
        from types import SimpleNamespace
        from unittest.mock import Mock
        p = StartTests().panel(); a = p.app
        r = RemoteTrace(); r.bind(1, 1_000_000)
        a.drive_ui.remote_map = SimpleNamespace(trace=r, observe=r.feed)
        a.drive_ui.recording_panel = p
        a.drive_ui.on_odometry_sample = Mock(return_value=False)
        a.f407_check_sync_freshness = Mock(); a.f407_pc_sync_valid = True
        a.serial_open_token=1; a.f407_boot_id=42; a.f407_minus_pc_us=0
        # Real OL_WAIT: snapshot has a nonzero filter source timestamp, but
        # does not yet have both observations; continuity has not been lost.
        warmup = packet(1_000_000, flags=4); warmup[3]=0; warmup[64]=0
        with patch('odometry_live.time.perf_counter_ns', return_value=1_060_000_000):
            live.receive(a, 1_060_000, warmup)
        self.assertFalse(r.model.clear_required)
        self.assertFalse(r.model.have_data)
        for t, x in ((1_100_000, 3), (1_200_000, 3.1)):
            with patch('odometry_live.time.perf_counter_ns', return_value=(t+60_000)*1000):
                live.receive(a, t+60_000, packet(t, x=x, path=x))
        self.assertTrue(r.model.have_data)
        self.assertAlmostEqual(r.model.distance_m, .1, places=6)
        self.assertFalse(p.model.recording)
        a.vehicle.session.request.assert_not_called()

    def test_production_receive_tracks_without_recording_or_requests(self):
        import odometry_live as live
        from test_odometry_live import StartTests, packet
        from types import SimpleNamespace
        from unittest.mock import Mock
        p = StartTests().panel(); a = p.app
        r = RemoteTrace(); r.bind(1, 1_000_000)
        a.drive_ui.remote_map = SimpleNamespace(trace=r, observe=r.feed)
        a.drive_ui.recording_panel = p
        a.drive_ui.on_odometry_sample = Mock(return_value=False)
        a.f407_check_sync_freshness = Mock(); a.f407_pc_sync_valid = True
        a.serial_open_token=1; a.f407_boot_id=42; a.f407_minus_pc_us=0
        for source, x in ((1_000_000, 0), (1_100_000, .1)):
            with patch('odometry_live.time.perf_counter_ns', return_value=(source+60_000)*1000):
                live.receive(a, source+60_000, packet(source, x=x, path=x))
        self.assertFalse(p.model.recording)
        self.assertAlmostEqual(r.model.distance_m, .1, places=6)
        a.vehicle.session.request.assert_not_called()
        before = r.revision
        with patch('odometry_live.time.perf_counter_ns', return_value=1_260_000_000):
            live.receive(a, 1_260_000, packet(1_200_000, x=.2, path=.2, boot=41))
        self.assertEqual(r.revision, before)

    def test_real_app_map_and_existing_controls_no_new_io(self):
        from pc_vqf_module import App
        with patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('physical IO forbidden')), \
             patch('pc_vqf_module.list_ports.comports', return_value=[]):
            a = App()
            try:
                a.geometry('1050x760'); a.main_tabs.select(a.t_drive); a.update()
                d = a.drive_ui; v = d.remote_map
                with patch.object(a, 'send_frame') as send, patch.object(a.vehicle, 'stop') as stop:
                    v.reset(); v.refresh(None, True)
                    v.zoom_to(2); v.zoom_to(1)
                    send.assert_not_called(); stop.assert_not_called()
                self.assertGreater(v.canvas.winfo_width(), 350)
                self.assertGreater(v.canvas.winfo_height(), 100)
                self.assertLessEqual(v.frame.winfo_rootx()+v.frame.winfo_width(), a.winfo_rootx()+a.winfo_width())
                self.assertLess(d.direction_buttons['N'].winfo_rooty(), d.frame.winfo_rooty()+d.frame.winfo_height())
                self.assertGreater(a.stop_button.winfo_width(), 80)
            finally:
                for ident in a.tk.call('after', 'info'): a.after_cancel(ident)
                a.destroy()


if __name__ == '__main__':
    unittest.main()
