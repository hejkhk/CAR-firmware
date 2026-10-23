"""异常只产生BREAK，正常停止产生PAUSE；全部使用假测量，不打开串口。"""
import unittest
from dataclasses import replace
from odometry_recording import OdomRecording, OdomSample


def sample(t=0, **kw):
    return replace(OdomSample(1,10,1,9_000_000+t,1_000_000+t,1_000_000+t,0.,0.,0.,0.),**kw)


class AbnormalSegmentTests(unittest.TestCase):
    def setUp(self):
        self.r=OdomRecording();self.r.bind_connection(1);self.r.start(1_000_000)
        self.assertTrue(self.r.feed(sample(),1_000_000))
        self.assertTrue(self.r.feed(sample(50_000,x_m=.01,path_m=.01),1_050_000))
        self.r.events.clear()

    def check_break(self):
        self.assertFalse(self.r.recording)
        self.assertTrue(self.r.clear_required)
        self.assertEqual([x['event'] for x in self.r.events],['BREAK'])
        self.assertAlmostEqual(self.r.distance_m,.01)
        self.assertFalse(self.r.start(1_400_000))

    def test_timeout_breaks_once(self):
        self.r.tick(1_300_001);self.r.tick(1_800_000);self.check_break()

    def test_nonfinite_measurement_breaks(self):
        self.assertFalse(self.r.feed(sample(100_000,x_m=float('nan')),1_100_000));self.check_break()

    def test_position_jump_breaks(self):
        self.assertFalse(self.r.feed(sample(100_000,x_m=10,path_m=10),1_100_000));self.check_break()

    def test_sample_gap_breaks(self):
        self.assertFalse(self.r.feed(sample(350_000,x_m=.02,path_m=.02),1_350_000));self.check_break()

    def test_connection_change_breaks_and_locks_restart(self):
        self.r.bind_connection(None);self.r.bind_connection(2);self.check_break()

    def test_paused_connection_change_still_breaks(self):
        self.r.stop();self.r.events.clear();self.r.bind_connection(2);self.check_break()

    def test_identity_change_only_break_no_pause(self):
        self.assertFalse(self.r.feed(sample(100_000,epoch=2),1_100_000));self.check_break()

    def test_explicit_pause_is_not_a_fault(self):
        self.r.stop();self.assertFalse(self.r.clear_required)
        self.assertEqual([x['event'] for x in self.r.events],['PAUSE'])
        self.assertTrue(self.r.start(1_100_000))
        self.assertTrue(self.r.feed(sample(100_000,x_m=1,path_m=1),1_100_000))
        self.assertAlmostEqual(self.r.distance_m,.01)

    def test_new_confirmed_segment_preserves_totals_and_renumbers(self):
        self.r.tick(1_300_001);old=self.r.segment_id
        self.assertTrue(self.r.begin_segment(sample(400_000,epoch=2,x_m=100,path_m=100),1_400_000))
        self.assertEqual(self.r.segment_id,old+1);self.assertFalse(self.r.clear_required)
        self.assertEqual((self.r.dx_m,self.r.dy_m,self.r.heading_rad),(0,0,0))
        self.assertAlmostEqual(self.r.distance_m,.01)
        self.assertTrue(self.r.feed(sample(450_000,epoch=2,x_m=100.01,path_m=100.01),1_450_000))
        self.assertAlmostEqual(self.r.distance_m,.02)
        self.assertEqual(sum(x['event']=='BREAK' for x in self.r.events),1)

    def test_stale_or_foreign_packets_do_not_break_current_session(self):
        self.assertFalse(self.r.feed(sample(1_000_000),1_050_000))
        self.assertFalse(self.r.feed(sample(100_000,connection=2),1_100_000))
        self.assertTrue(self.r.recording);self.assertFalse(self.r.clear_required)
        self.assertEqual(list(self.r.events),[])


if __name__=='__main__':unittest.main()
