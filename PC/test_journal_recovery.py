"""日志故障恢复及Tk退出不等待磁盘；不连接硬件。"""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from odometry_journal import OdomJournal
from odometry_recording import OdomRecordingPanel


class JournalRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        cls.root = tk.Tk(); cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = SimpleNamespace(ser=SimpleNamespace(is_open=True), serial_open_token=1,
                                   vehicle=SimpleNamespace(session=Mock(), stop=Mock()))
        self.p = OdomRecordingPanel(self.app, self.root)
        self.p.journal = OdomJournal(Path(self.tmp.name)/'old.jsonl')
        self.p.model.event_sink = self.p.journal.emit

    def tearDown(self):
        self.p.frame.destroy(); self.p.journal.close(); self.tmp.cleanup()

    def reopen(self):
        new = OdomJournal(Path(self.tmp.name)/'new.jsonl')
        with patch('odometry_journal.OdomJournal', return_value=new):
            self.p.new_journal()
        return new

    def test_limit_reopens_without_resetting_distance_or_automatic_resume(self):
        p=self.p; old=p.journal;old.MAX_BYTES=1
        old.emit({'event':'SAMPLE'});old.close();self.assertTrue(old.error)
        before=old.path.read_bytes();p.model.distance_m=2.5;p.model.duration_s=3
        p.refresh();new=self.reopen();new.close()
        self.assertIs(p.journal,new);self.assertFalse(new.error)
        self.assertEqual(old.path.read_bytes(),before)
        self.assertEqual((p.model.distance_m,p.model.duration_s),(2.5,3))
        self.assertTrue(p.model.clear_required);self.assertFalse(p.model.recording)
        rows=[json.loads(s) for s in new.path.read_text(encoding='utf8').splitlines()]
        self.assertEqual(rows[0]['event'],'JOURNAL_OPEN')
        self.assertEqual(rows[0]['previous_file'],str(old.path))
        self.assertTrue(rows[0]['previous_error'])
        self.assertIsNone(rows[0]['cross_segment_displacement'])
        self.app.vehicle.session.request.assert_not_called();self.app.vehicle.stop.assert_not_called()

    def test_io_failure_reopens_and_enables_explicit_segment(self):
        p=self.p;p.journal.path=Path(self.tmp.name)
        p.journal.emit({'event':'BREAK'});p.journal.close();p.refresh()
        new=self.reopen()
        self.assertEqual(str(p.segment_button['state']),'normal')
        self.assertEqual(str(p.start_button['state']),'disabled')
        new.close();self.assertFalse(new.error)

    def test_error_is_handled_once_and_clear_cannot_bypass(self):
        p=self.p;p.journal.error='disk full';p.refresh();generation=p.start_generation
        p.refresh();p.refresh();self.assertEqual(p.start_generation,generation)
        p.clear();p.start();p.new_segment()
        self.assertFalse(p.model.recording)
        self.app.vehicle.session.request.assert_not_called()

    def test_reopen_cancels_pending_generation(self):
        p=self.p;p.start_pending=True;p.segment_wait={'ack':False};g=p.start_generation
        p.journal.error='disk full';self.reopen()
        self.assertGreater(p.start_generation,g);self.assertFalse(p.start_pending)
        self.assertIsNone(p.segment_wait)

    def test_slow_old_worker_does_not_spawn_unbounded_replacements(self):
        p=self.p;p.journal.worker=Mock();p.journal.worker.is_alive.return_value=True
        with patch('odometry_journal.OdomJournal') as factory:
            for _ in range(10):p.new_journal()
            factory.assert_not_called()
        p.journal.worker.join.assert_not_called()
        self.assertTrue(p.journal.closed.is_set());self.assertFalse(p.model.recording)
        p.journal.worker=None

    def test_destroy_requests_close_without_join(self):
        p=self.p;worker=Mock();p.journal.worker=worker
        p.close_journal(SimpleNamespace(widget=p.frame))
        worker.join.assert_not_called();self.assertTrue(p.journal.closed.is_set())
        p.journal.worker=None

    def test_nonblocking_close_still_drains_real_worker(self):
        j=self.p.journal
        for i in range(100):j.emit({'event':'SAMPLE','i':i})
        j.close(wait=False);j.worker.join(timeout=2)
        self.assertFalse(j.worker.is_alive());self.assertFalse(j.error)
        rows=[json.loads(x) for x in j.path.read_text(encoding='utf8').splitlines()]
        self.assertEqual([x['i'] for x in rows],list(range(100)))

    def test_new_file_failure_stays_visible(self):
        p=self.p;p.journal.error='old error'
        new=OdomJournal(Path(self.tmp.name))
        with patch('odometry_journal.OdomJournal',return_value=new):p.new_journal()
        new.close();p.refresh()
        self.assertTrue(new.error);self.assertFalse(p.model.recording)
        self.assertEqual(str(p.segment_button['state']),'disabled')


if __name__=='__main__':unittest.main()
