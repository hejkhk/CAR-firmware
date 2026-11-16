"""记录生命周期/时间边界及真实Tk按钮回归；全部是假数据，无物理I/O。"""
import math
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from odometry_recording import OdomRecording, OdomRecordingPanel, OdomSample


def sample(t=0, x=0., y=0., yaw=0., path=0., **kw):
    s = OdomSample(1, 10, 1, 9_000_000+t, 1_000_000+t, 1_000_000+t,
                   x, y, yaw, path)
    return replace(s, **kw)


class RecordingTests(unittest.TestCase):
    def setUp(self):
        self.r = OdomRecording(); self.r.bind_connection(1); self.r.start(1_000_000)

    def feed(self, t=0, **kw):
        return self.r.feed(sample(t, **kw), 1_000_000+t)

    def test_waiting_does_not_invent_distance_or_time(self):
        self.r.tick(9_000_000)
        self.assertTrue(self.r.recording)
        self.assertFalse(self.r.have_data)
        self.assertEqual((self.r.distance_m, self.r.duration_s), (0, 0))
        self.assertIn('等待', self.r.status)

    def test_first_sample_only_anchors_existing_total(self):
        self.assertTrue(self.feed(x=10, y=20, path=123))
        self.assertEqual((self.r.distance_m, self.r.displacement_m), (0, 0))

    def test_forward_reverse_path_and_net_displacement(self):
        self.feed(); self.feed(50_000, x=.01, path=.01); self.feed(100_000, path=.02)
        self.assertAlmostEqual(self.r.distance_m, .02)
        self.assertAlmostEqual(self.r.displacement_m, 0)
        self.assertAlmostEqual(self.r.duration_s, .1)

    def test_initial_heading_rotates_record_axes(self):
        self.feed(x=10, y=20, yaw=math.pi/2, path=1)
        self.feed(50_000, x=10, y=20.01, yaw=math.pi/2, path=1.01)
        self.assertAlmostEqual(self.r.dx_m, .01)
        self.assertAlmostEqual(self.r.dy_m, 0)
        self.assertAlmostEqual(self.r.distance_m, .01)

    def test_in_place_rotation_has_zero_centre_path(self):
        self.feed(); self.feed(50_000, yaw=.2)
        self.assertEqual(self.r.distance_m, 0)
        self.assertAlmostEqual(self.r.heading_rad, .2)

    def test_heading_wrap(self):
        self.feed(yaw=math.radians(179)); self.feed(50_000, yaw=math.radians(-179))
        self.assertAlmostEqual(math.degrees(self.r.heading_rad), 2)

    def test_stop_freezes_and_restart_does_not_count_pause(self):
        self.feed(); self.feed(50_000, x=.01, path=.01); self.r.stop()
        self.assertFalse(self.feed(100_000, x=1, path=1))
        self.assertAlmostEqual(self.r.distance_m, .01)
        self.r.start(2_000_000)
        self.feed(1_000_000, x=1, path=1)
        self.feed(1_050_000, x=1.02, path=1.02)
        self.assertAlmostEqual(self.r.distance_m, .03)
        self.assertAlmostEqual(self.r.dx_m, .03)
        self.assertAlmostEqual(self.r.duration_s, .1)

    def test_double_start_is_noop(self):
        self.feed(); self.feed(50_000, x=.01, path=.01)
        previous = self.r.previous
        self.assertFalse(self.r.start(1_100_000))
        self.assertIs(previous, self.r.previous)

    def test_clear_stopped_and_new_origin(self):
        self.feed(); self.feed(50_000, x=.01, path=.01); self.r.stop(); self.r.clear(1_060_000)
        self.assertFalse(self.r.recording)
        self.assertEqual((self.r.distance_m, self.r.dx_m, self.r.duration_s), (0, 0, 0))
        self.r.start(1_070_000)
        self.assertTrue(self.feed(100_000, x=2, path=10, boot=11))
        self.assertEqual(self.r.distance_m, 0)

    def test_clear_running_rebases_without_counting_gap(self):
        self.feed(); self.feed(50_000, x=.01, path=.01); self.r.clear(1_060_000)
        self.assertTrue(self.r.recording)
        self.assertTrue(self.feed(100_000, x=1, path=1))
        self.assertEqual(self.r.distance_m, 0)
        self.feed(150_000, x=1.01, path=1.01)
        self.assertAlmostEqual(self.r.distance_m, .01)

    def test_pre_start_source_received_late_is_ignored(self):
        old = sample(-1, received_pc_us=1_010_000)
        self.assertFalse(self.r.feed(old, 1_010_000))
        self.assertIsNone(self.r.previous)

    def test_pre_clear_packet_received_after_clear_is_ignored(self):
        self.feed(); self.r.clear(1_050_000)
        self.assertFalse(self.r.feed(sample(49_999, received_pc_us=1_060_000), 1_060_000))
        self.assertEqual(self.r.distance_m, 0)

    def test_duplicate_and_reordered_samples_are_ignored(self):
        self.feed(); self.feed(50_000, x=.01, path=.01)
        self.assertFalse(self.feed(50_000, x=.02, path=.02))
        self.assertFalse(self.feed(40_000, x=.03, path=.03))
        self.assertAlmostEqual(self.r.distance_m, .01)

    def test_future_old_queue_and_foreign_connection_are_ignored(self):
        for s, now in [(sample(1), 1_000_000), (sample(), 1_250_001),
                       (sample(connection=2), 1_000_000),
                       (sample(received_pc_us=999_999), 1_000_000)]:
            with self.subTest(s=s): self.assertFalse(self.r.feed(s, now))
        self.assertTrue(self.r.recording)

    def test_source_epoch_or_boot_change_requires_explicit_clear(self):
        for change in ({'epoch': 2}, {'boot': 11}):
            self.setUp(); self.feed(); self.feed(50_000, x=.01, path=.01)
            self.assertFalse(self.feed(100_000, **change))
            self.assertTrue(self.r.clear_required)
            self.assertFalse(self.r.start(1_110_000))
            self.assertAlmostEqual(self.r.distance_m, .01)
            self.r.clear(1_110_000); self.assertTrue(self.r.start(1_110_000))
            self.assertTrue(self.feed(120_000, **change))

    def test_connection_loss_stops_but_preserves_statistics(self):
        self.feed(); self.feed(50_000, x=.01, path=.01); self.r.bind_connection(None)
        self.assertFalse(self.r.recording)
        self.assertAlmostEqual(self.r.distance_m, .01)
        self.r.bind_connection(2)
        self.assertFalse(self.r.recording)
        self.assertTrue(self.r.clear_required)
        self.assertFalse(self.r.start(1_100_000))
        self.assertFalse(self.feed(150_000, connection=2))
        old_segment = self.r.segment_id
        self.assertTrue(self.r.begin_segment(sample(150_000, connection=2), 1_150_000))
        self.assertEqual(self.r.segment_id, old_segment+1)
        self.assertAlmostEqual(self.r.distance_m, .01)

    def test_stale_source_stops_without_auto_resume(self):
        self.feed(); self.r.tick(1_250_001)
        self.assertFalse(self.r.recording)
        self.assertFalse(self.feed(260_000, x=.01, path=.01))

    def test_invalid_or_discontinuous_source_stops(self):
        for flags in ({'valid': False}, {'continuous': False}):
            self.setUp(); self.feed()
            self.assertFalse(self.feed(50_000, **flags))
            self.assertFalse(self.r.recording)

    def test_jump_path_regression_and_time_domain_mismatch_stop(self):
        rows = [sample(50_000, x=1, path=1), sample(50_000, path=-1),
                sample(50_000, x=.05), sample(50_000, yaw=2),
                sample(50_000, source_us=9_100_000), sample(250_001)]
        for s in rows:
            self.setUp(); self.feed()
            self.assertFalse(self.r.feed(s, s.received_pc_us))
            self.assertFalse(self.r.recording)
            self.assertEqual(self.r.distance_m, 0)

    def test_bad_fields_do_not_create_statistics(self):
        for kw in ({'x_m': float('nan')}, {'path_m': float('inf')}, {'yaw_rad': 360},
                   {'valid': 1}, {'continuous': 1}):
            self.setUp(); self.assertFalse(self.feed(**kw))
            self.assertFalse(self.r.recording)
        for kw in ({'boot': 0}, {'epoch': -1}, {'connection': True}, {'source_us': 0}):
            self.setUp(); self.assertFalse(self.feed(**kw))
            self.assertEqual(self.r.distance_m, 0)


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        cls.root = tk.Tk(); cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.app = SimpleNamespace(ser=SimpleNamespace(is_open=True), serial_open_token=1,
                                   vehicle=SimpleNamespace(stop=Mock(), session=Mock()))
        self.panel = OdomRecordingPanel(self.app, self.root)

    def tearDown(self):
        self.panel.frame.destroy()

    def test_three_buttons_and_waiting_without_motion_io(self):
        p = self.panel
        self.assertEqual([b['text'] for b in (p.start_button, p.stop_button, p.clear_button)],
                         ['开始记录', '停止记录', '清零'])
        p.start_button.invoke(); self.assertTrue(p.model.recording)
        self.assertIn('等待', p.status.get()); self.assertIn('0.000 m', p.values.get())
        p.stop_button.invoke(); self.assertFalse(p.model.recording)
        p.clear_button.invoke(); self.assertEqual(p.model.distance_m, 0)
        self.app.vehicle.stop.assert_not_called()
        self.app.vehicle.session.request.assert_not_called()

    def test_panel_accepts_valid_samples_and_clear_is_local(self):
        p = self.panel
        with patch('odometry_recording.now_us', return_value=1_000_000):
            p.start_button.invoke(); self.assertTrue(p.feed(sample()))
        with patch('odometry_recording.now_us', return_value=1_050_000):
            self.assertTrue(p.feed(sample(50_000, x=.01, path=.01)))
            self.assertIn('0.010 m', p.values.get())
            p.clear_button.invoke(); self.assertEqual(p.model.distance_m, 0)
            self.assertTrue(p.model.recording)
        self.app.vehicle.stop.assert_not_called()
        self.app.vehicle.session.request.assert_not_called()


class DriveIntegrationTests(unittest.TestCase):
    def test_recording_panel_and_stop_remain_visible_at_minimum_window(self):
        from pc_vqf_module import App
        with patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('physical IO forbidden')), \
             patch('pc_vqf_module.list_ports.comports', return_value=[]), \
             patch('drive_ui.load_directions', return_value=None):
            a = App(); a.withdraw()
            try:
                a.geometry('1050x760'); a.deiconify(); a.update()
                a.main_tabs.select(a.t_drive)
                d = a.drive_ui; p = d.recording_panel
                for status in ['记录中：等待新的有效融合里程数据',
                               '连接已变化，记录停止；重新开始不会计入断线期间的路程',
                               '设备重启或里程起点变化，记录停止；请清零后重新开始']:
                    p.model.status = status; p.refresh(); a.update_idletasks()
                    self.assertLessEqual(d.frame.winfo_reqheight(), d.frame.winfo_height())
                    self.assertLessEqual(p.frame.winfo_rootx()+p.frame.winfo_width(),
                                         d.frame.winfo_rootx()+d.frame.winfo_width())
                    self.assertGreater(a.stop_button.winfo_width(), 80)
            finally:
                for ident in a.tk.call('after', 'info'): a.after_cancel(ident)
                a.destroy()

    def test_production_drive_page_contains_panel_and_uses_existing_tick(self):
        from pc_vqf_module import App
        with patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('physical IO forbidden')), \
             patch('pc_vqf_module.list_ports.comports', return_value=[]), \
             patch('drive_ui.load_directions', return_value=None):
            a = App(); a.withdraw()
            try:
                d = a.drive_ui; p = d.recording_panel
                self.assertEqual(str(p.frame.master), str(d.pad))
                self.assertEqual(str(d.pad.winfo_toplevel()), str(a))
                self.assertEqual(str(d.remote_map.frame.master), str(a.t_drive))
                with patch.object(a, 'send_frame') as send, patch.object(a.vehicle, 'stop') as stop:
                    p.start_button.invoke(); p.stop_button.invoke(); p.clear_button.invoke()
                    send.assert_not_called(); stop.assert_not_called()
                with patch.object(p, 'refresh') as refresh:
                    d.tick(); refresh.assert_called_once()
            finally:
                for ident in a.tk.call('after', 'info'): a.after_cancel(ident)
                a.destroy()


if __name__ == '__main__':
    unittest.main()
