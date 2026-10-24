"""Real App/session/writer OTA cancellation races; no physical serial IO."""
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import pc_vqf_module as m
from tx_scheduler import TxQueue

class OtaTxRevocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a=m.App();cls.a.withdraw()
    @classmethod
    def tearDownClass(cls):
        cls.a.ser=None
        for job in cls.a.tk.call('after','info'):cls.a.after_cancel(job)
        cls.a.destroy()
    def setUp(self):
        a=self.a;a.ser=SimpleNamespace(is_open=True);a.serial_tx_queue=TxQueue()
        a._seq_tx_pending=set();a.pending.clear();a._pending_since.clear();a._seq_quarantine_until={}
        a.vehicle.session.jobs.clear();a.vehicle.session.status=None;a.vehicle.session.lease_until=0
        a.vehicle.firmware.flow.phase='activate';a.vehicle.firmware.flow.wait_started=None
        a.vehicle.firmware.flow.install_authorization=('old',)
        a.__dict__.pop('_last_application_fault',None);a.__dict__.pop('_application_errors',None)
        a.serial_tx_results=queue.Queue();self.written=[]
    def tearDown(self):
        self.a.ser=None;self.a.serial_tx_queue=None;self.a.vehicle.session.disconnect()
    def submit(self,sub=0x43):
        return self.a.vehicle.session.request(bytes([sub])+b'\0',Mock())
    def fault(self):self.a._handle_application_failure('OTA tx boundary',KeyError('injected'))
    def run_writer(self,lane=None,write=None):
        a=self.a;q=lane or a.serial_tx_queue
        def record(part):self.written.append(part);return len(part)
        port=SimpleNamespace(is_open=False,write=write or record) # drain queued frames, then exit on empty
        m.App._serial_tx_worker(a,a.serial_open_token,port,q)
    def frames(self):return m.FrameParser().feed(b''.join(self.written))
    def test_queued_activation_is_removed_before_usb_write(self):
        seq=self.submit();self.fault();self.run_writer()
        self.assertFalse(any(c==0x40 and p[:1]==b'\x43' for c,_,p in self.frames()))
        self.assertEqual(self.a.vehicle.firmware.flow.phase,'error')
        self.assertNotIn(seq,self.a.vehicle.session.jobs)
        self.assertTrue(any(c==0x40 and p==b'\3' for c,_,p in self.frames()))
    def test_taken_activation_is_cancelled_before_first_write(self):
        q=self.a.serial_tx_queue;original=q.get_timed;ready=threading.Event();resume=threading.Event()
        def taken(*args,**kw):
            result=original(*args,**kw)
            if result[0] is not None and result[0][6]==0x43:
                ready.set()
                if not resume.wait(3):raise TimeoutError('test did not release writer')
            return result
        q.get_timed=taken;seq=self.submit();worker=threading.Thread(target=self.run_writer,args=(q,))
        worker.start()
        try:
            self.assertTrue(ready.wait(3));self.fault()
        finally:resume.set();worker.join(3)
        self.assertFalse(worker.is_alive());self.assertFalse(any(p[:1]==b'\x43' for _,_,p in self.frames()))
        self.assertNotIn(seq,self.a.vehicle.session.jobs)
    def test_partial_activation_finishes_frame_but_stays_unknown(self):
        seq=self.submit();first=True
        def write(part):
            nonlocal first
            if first:
                first=False;self.written.append(part[:3]);self.fault();return 3
            self.written.append(part);return len(part)
        self.run_writer(write=write)
        self.assertEqual(sum(p[:1]==b'\x43' for _,_,p in self.frames()),1)
        self.assertEqual(self.a.vehicle.firmware.flow.phase,'unknown')
        self.assertIn(seq,self.a.vehicle.session.jobs);self.assertIsNone(self.a.vehicle.session.jobs[seq][2])
        self.assertEqual(self.frames()[0][2][:1],b'\x43')
    def test_non_ota_config_write_is_preserved(self):
        frame=m.build_frame(1,200,b'config');self.a.serial_tx_queue.put(frame)
        self.fault();self.run_writer();self.assertIn((1,200,b'config'),self.frames())
    def test_all_four_ota_subcommands_cancel_after_dequeue(self):
        for sub in (0x40,0x41,0x42,0x43):
            with self.subTest(sub=sub):
                q=TxQueue();frame=m.build_frame(0x40,9,bytes([sub,0]));q.put(frame)
                self.assertEqual(q.get_timed()[0],frame);self.assertEqual(q.revoke_ota(),[frame])
                write=Mock(return_value=len(frame));self.assertIsNone(q.write_ota(frame,frame,write));write.assert_not_called()
    def test_new_generation_can_write_but_cancelled_old_one_stays_dead(self):
        q=TxQueue();old=m.build_frame(0x40,9,b'\x43\0');q.put(old);q.get_timed();q.revoke_ota()
        new=m.build_frame(0x40,10,b'\x40\0');q.put(new);q.get_timed();write=Mock(side_effect=len)
        self.assertEqual(q.write_ota(new,new,write),len(new));self.assertIsNone(q.write_ota(old,old,write))
        self.assertEqual(write.call_count,1)
    def test_full_activation_before_ack_stays_unknown(self):
        seq=self.submit();self.run_writer();self.fault()
        self.assertEqual(self.a.vehicle.firmware.flow.phase,'unknown')
        self.assertIn(seq,self.a.vehicle.session.jobs);self.assertIsNone(self.a.vehicle.session.jobs[seq][2])
        self.assertEqual(sum(p[:1]==b'\x43' for _,_,p in self.frames()),1)
    def test_acknowledged_install_stays_unknown(self):
        seq=self.submit();self.run_writer();self.a.vehicle.firmware.flow.phase='submitted'
        self.a.vehicle.firmware.flow.activation_acknowledged=True;self.fault()
        self.assertEqual(self.a.vehicle.firmware.flow.phase,'unknown')
        self.assertIn(seq,self.a.vehicle.session.jobs)
    def test_queued_seq_retires_but_taken_seq_remains_reserved(self):
        seq=self.submit();self.fault();self.assertNotIn(seq,self.a._seq_tx_pending)
        self.a.__dict__.pop('_last_application_fault',None)
        seq=self.submit();frame=self.a.serial_tx_queue.get_nowait() # STOP has priority; take OTA next
        if frame[6:7]==b'\3':frame=self.a.serial_tx_queue.get_nowait()
        self.assertEqual(frame[3],seq);self.fault();self.assertIn(seq,self.a._seq_tx_pending)
    def test_ui_error_cleanup_failure_still_revokes_activation(self):
        from unittest.mock import patch
        self.submit()
        with patch.object(self.a.vehicle.firmware,'render',side_effect=ValueError('bad view')):self.fault()
        self.run_writer();self.assertFalse(any(p[:1]==b'\x43' for _,_,p in self.frames()))
    def test_write_attempt_error_is_unknown_and_not_retried(self):
        self.submit()
        def write(part):self.fault();raise OSError('injected write result unknown')
        self.run_writer(write=write)
        self.assertEqual(self.a.vehicle.firmware.flow.phase,'unknown')
        self.assertFalse(any(frame and frame[6:7]==b'\x43' for frame in self.a.serial_tx_queue.queue))
    def test_plain_stop_does_not_cancel_ordered_ota(self):
        self.submit();self.a.vehicle.session.request(b'\3');self.run_writer()
        self.assertEqual([p[:1] for _,_,p in self.frames()],[b'\3',b'\x43'])
    def test_cancelled_queued_record_cannot_cancel_later_config_seq(self):
        q=TxQueue();frame=m.build_frame(0x40,7,b'\x43\0');q.put(frame);self.assertTrue(q.cancel(7))
        config=m.build_frame(1,7,b'config');q.put(config);self.assertEqual(q.revoke_ota(),[])
        self.assertEqual(q.get_nowait(),config)
    def test_repeat_fault_does_not_skip_newly_authorized_upgrade(self):
        from unittest.mock import patch
        with patch.object(m.time,'perf_counter',return_value=100):
            self.submit();self.fault();self.a.vehicle.firmware.flow.phase='activate'
            seq=self.submit();self.fault()
        self.assertNotIn(seq,self.a.vehicle.session.jobs)
        self.run_writer();self.assertFalse(any(p[:1]==b'\x43' for _,_,p in self.frames()))

if __name__=='__main__':unittest.main()
