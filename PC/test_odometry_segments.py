"""显式分段、异步确认及落盘边界；模拟协议，不连接硬件。"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace
import test_odometry_state_review as state_review
from test_odometry_live import packet
from test_odometry_recording import sample
from odometry_recording import OdomRecording
import odometry_live as live


class SegmentTests(unittest.TestCase):
    def test_explicit_segment_preserves_distance_not_coordinates(self):
        m=OdomRecording();m.bind_connection(1);m.start(1_000_000)
        m.feed(sample(),1_000_000);m.feed(sample(50_000,x=.01,path=.01),1_050_000)
        m.break_segment('轮速不一致')
        s=sample(100_000,x=50,y=70,path=20,epoch=2,yaw=1.5)
        self.assertTrue(m.begin_segment(s,1_100_000))
        self.assertEqual(m.segment_id,2);self.assertAlmostEqual(m.distance_m,.01)
        self.assertEqual((m.dx_m,m.dy_m,m.heading_rad),(0,0,0))
        self.assertEqual(m.events[-2]['event'],'SEGMENT')
        self.assertTrue(m.feed(replace(s,source_us=s.source_us+50000,source_pc_us=1150000,
                                     received_pc_us=1150000,path_m=20.01),1150000))
        self.assertAlmostEqual(m.distance_m,.02)

    def test_repeated_break_is_idempotent(self):
        m=OdomRecording();m.break_segment('断段');m.break_segment('断段')
        self.assertEqual(sum(e['event']=='BREAK' for e in m.events),1)
        self.assertFalse(m.recording);self.assertTrue(m.clear_required)

    def test_epoch_change_never_auto_resumes(self):
        m=OdomRecording();m.bind_connection(1);m.start(1000000)
        m.feed(sample(),1000000)
        self.assertFalse(m.feed(sample(50000,epoch=2),1050000))
        self.assertTrue(m.clear_required);self.assertFalse(m.recording)
        self.assertTrue(any(e['event']=='BREAK' for e in m.events))

    def panel(self):
        p=state_review.StateReviewTests().panel();p.app.vehicle.session.status['mode']=0
        p.observed_identity=(42,1);p.observed_at_us=1_060_000
        p.app.drive_ui.on_odometry_sample=lambda s:p.model.feed(s,1_160_000)
        return p

    def request(self,p):
        with patch('odometry_live.time.perf_counter_ns',return_value=1_060_000_000):
            live.start(p,resegment=True)
        return p.app.vehicle.session.request.call_args.args[1]

    def receive(self,p,epoch=2,flags=5):
        with patch('odometry_live.time.perf_counter_ns',return_value=1_160_000_000):
            return live.receive(p.app,1_160_000,packet(t=1_100_000,epoch=epoch,flags=flags))

    def test_ack_is_not_new_epoch_confirmation(self):
        p=self.panel();p.model.distance_m=.4;p.model.clear_required=True
        cb=self.request(p);self.assertEqual(p.app.vehicle.session.request.call_args.args[0][3],1)
        cb(b'\0\x60',None);self.assertFalse(p.model.recording);self.assertTrue(p.start_pending)
        self.assertFalse(self.receive(p,epoch=1));self.assertFalse(p.model.recording)
        self.assertTrue(self.receive(p));self.assertTrue(p.model.recording)
        self.assertEqual(p.model.distance_m,.4)

    def test_new_epoch_before_ack_waits_for_next_fresh_sample(self):
        p=self.panel();cb=self.request(p);self.assertFalse(self.receive(p))
        cb(b'\0\x60',None);self.assertFalse(p.model.recording)
        self.assertTrue(self.receive(p))

    def test_cancelled_ack_cannot_start(self):
        p=self.panel();cb=self.request(p);p.start_generation+=1;p.start_pending=False
        cb(b'\0\x60',None);self.receive(p);self.assertFalse(p.model.recording)

    def test_failure_preserves_old_statistics(self):
        p=self.panel();p.model.distance_m=.6;cb=self.request(p)
        cb(None,'超时');self.assertFalse(p.start_pending);self.assertFalse(p.model.recording)
        self.assertEqual(p.model.distance_m,.6);self.assertTrue(p.model.clear_required)

    def test_wrong_new_epoch_is_not_accepted(self):
        p=self.panel();cb=self.request(p);cb(b'\0\x60',None)
        self.assertFalse(self.receive(p,epoch=3));self.assertFalse(p.model.recording)
        self.assertFalse(p.start_pending)

    def test_stale_identity_does_not_submit(self):
        p=self.panel();p.observed_at_us=0
        with patch('odometry_live.time.perf_counter_ns',return_value=1_060_000_000):live.start(p,resegment=True)
        p.app.vehicle.session.request.assert_not_called()

    def test_maintenance_does_not_submit(self):
        p=self.panel();p.app.vehicle.session.status['mode']=2
        with patch('odometry_live.time.perf_counter_ns',return_value=1_060_000_000):live.start(p,resegment=True)
        p.app.vehicle.session.request.assert_not_called()

    def test_late_old_fault_cannot_cancel_explicit_rearm(self):
        p=self.panel();cb=self.request(p);cb(b'\0\x60',None)
        self.assertFalse(self.receive(p,epoch=1,flags=6));self.assertTrue(p.start_pending)
        self.assertTrue(self.receive(p));self.assertTrue(p.model.recording)

    def test_rearm_has_bounded_timeout(self):
        p=self.panel();self.request(p)
        live.check_segment_wait(p,5_000_001)
        self.assertFalse(p.start_pending);self.assertTrue(p.model.clear_required)
        self.assertFalse(p.model.recording)

    def test_invalid_anchor_does_not_reset_previous_coordinates(self):
        m=OdomRecording();m.bind_connection(1);m.dx_m=.2;m.distance_m=.4
        self.assertFalse(m.begin_segment(sample(valid=False),1000000))
        self.assertEqual((m.dx_m,m.distance_m),(.2,.4))

    def test_stale_fault_publication_cannot_rearm(self):
        p=self.panel();data=packet(flags=6)
        with patch('odometry_live.time.perf_counter_ns',return_value=2_000_000_000):
            self.assertFalse(live.receive(p.app,2_000_000,data))
        self.assertEqual(p.observed_at_us,1060000)

    def test_mode_changes_before_sample_cancel_rearm(self):
        p=self.panel();cb=self.request(p);cb(b'\0\x60',None)
        p.app.vehicle.session.status['mode']=2
        self.assertFalse(self.receive(p));self.assertFalse(p.start_pending)
        self.assertFalse(p.model.recording)

    def test_direction_changes_before_sample_cancel_rearm(self):
        p=self.panel();cb=self.request(p);cb(b'\0\x60',None)
        p.app.drive_ui.dirs[0].get=lambda:1
        self.assertFalse(self.receive(p));self.assertFalse(p.start_pending)

    def test_fault_in_new_epoch_does_not_hide_failure(self):
        p=self.panel();cb=self.request(p);cb(b'\0\x60',None)
        self.assertFalse(self.receive(p,flags=6));self.assertFalse(p.start_pending)
        self.assertTrue(p.model.clear_required)

    def test_explicit_segment_requests_only_measurement_configuration(self):
        p=self.panel();self.request(p)
        self.assertEqual(p.app.vehicle.session.request.call_count,1)
        payload=p.app.vehicle.session.request.call_args.args[0]
        self.assertEqual(payload,live.configuration([0,0,0,0],True))

    def test_epoch_change_while_paused_is_logged(self):
        p=self.panel();p.model.source_identity=(42,1);p.model.distance_m=.25
        self.receive(p)
        self.assertTrue(p.model.clear_required);self.assertEqual(p.model.distance_m,.25)
        self.assertEqual(sum(e['event']=='BREAK' for e in p.model.events),1)

    def test_journal_close_drains_order_and_never_overwrites(self):
        from odometry_journal import OdomJournal
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'events.jsonl';j=OdomJournal(path)
            for i in range(100):self.assertTrue(j.emit({'event':'SAMPLE','i':i}))
            j.close();rows=[json.loads(x) for x in path.read_text(encoding='utf8').splitlines()]
            self.assertEqual([r['i'] for r in rows],list(range(100)))
            original=path.read_bytes();j=OdomJournal(path);j.emit({'event':'BREAK'});j.close()
            self.assertTrue(j.error);self.assertEqual(path.read_bytes(),original)

    def test_journal_size_limit_reports_incomplete_record(self):
        from odometry_journal import OdomJournal
        with tempfile.TemporaryDirectory() as tmp:
            j=OdomJournal(Path(tmp)/'events.jsonl');j.MAX_BYTES=1
            j.emit({'event':'BREAK'});j.close();self.assertIn('64MiB',j.error)

    def test_journal_break_and_sample_are_real_json(self):
        from odometry_journal import OdomJournal
        with tempfile.TemporaryDirectory() as tmp:
            j=OdomJournal(Path(tmp)/'record.jsonl')
            m=OdomRecording();m.event_sink=j.emit;m.bind_connection(1);m.start(1000000)
            m.feed(sample(),1000000);m.break_segment('测试断段');j.close()
            rows=[json.loads(x) for x in j.path.read_text(encoding='utf8').splitlines()]
            self.assertTrue(any(r['event']=='BREAK' for r in rows))
            self.assertTrue(any(r['event']=='SAMPLE' for r in rows));self.assertFalse(j.error)

    def test_journal_failure_is_not_silent(self):
        from odometry_journal import OdomJournal
        with tempfile.TemporaryDirectory() as tmp:
            j=OdomJournal(Path(tmp))
            j.emit({'event':'BREAK'});j.close();self.assertTrue(j.error)


if __name__=='__main__':unittest.main()
