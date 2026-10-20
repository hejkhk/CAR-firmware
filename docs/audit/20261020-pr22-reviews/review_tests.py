"""PR22两轮审查回归；仅假发送器/真实生产函数，禁止打开任何COM或电机。"""
import queue
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from pc_vqf_module import App, build_frame
from tx_scheduler import TxQueue, priority, ReadDeferred, TxExpired
from vehicle_session import VehicleSession
from vehicle_ui import VehicleUI
from test_vehicle import status

class StatusIssueWatermarkTests(unittest.TestCase):
    def setUp(self):
        self.now=100.;self.seq=0;self.fail=False
        def send(*args):
            if self.fail:return None
            self.seq+=1;return self.seq
        self.s=VehicleSession(send,Mock(),Mock(),clock=lambda:self.now)
        seq=self.s.request(b'\1');self.s.receive(0xc0,seq,status(),self.now)
    def test_mode_confirm_not_submitted_cannot_restore_old_normal(self):
        old=self.s.request(b'\1');self.now+=.01
        panel=SimpleNamespace(session=self.s,stop=Mock(),mode=Mock(),snapshots={},result=Mock())
        panel.mode.get.return_value='DEBUG';VehicleUI.change_mode(panel)
        mode=next(k for k,j in self.s.jobs.items() if j[0]==b'\2\1')
        self.fail=True;self.s.receive(0xc0,mode,b'\0\2',self.now)
        self.assertFalse(self.s.transition);self.assertIsNone(self.s.status)
        self.assertFalse(self.s.receive(0xc0,old,status(mode=0),self.now))
        with self.assertRaises(ValueError):self.s.ready(0)
    def test_new_query_error_still_fences_old_request(self):
        old=self.s.request(b'\1');self.now+=.01;new=self.s.request(b'\1')
        self.assertTrue(self.s.receive(0xc0,new,b'\x06\x01',self.now))
        self.assertFalse(self.s.receive(0xc0,old,status(mode=1),self.now))
        self.assertEqual(self.s.status['mode'],0)
    def test_same_clock_queries_have_distinct_order(self):
        old=self.s.request(b'\1');new=self.s.request(b'\1')
        self.assertFalse(self.s.receive(0xc0,old,status(mode=1),self.now))
        self.assertTrue(self.s.receive(0xc0,new,status(mode=0),self.now))
    def test_failed_send_updates_issue_watermark(self):
        old=self.s.request(b'\1');self.now+=.02;self.fail=True
        with self.assertRaises(ReadDeferred):self.s.request(b'\1')
        self.assertEqual(self.s.status_request_at,self.now)
        self.assertFalse(self.s.receive(0xc0,old,status(mode=1),self.now))
    def test_full_job_queue_fences_old_status_before_admission(self):
        old=self.s.request(b'\1')
        for i in range(11):self.s.request(b'\x41'+bytes([i]))
        self.now+=.02
        with self.assertRaises(ReadDeferred):self.s.request(b'\1')
        self.assertFalse(self.s.receive(0xc0,old,status(mode=1),self.now))
    def test_latest_query_still_accepts_real_reboot(self):
        seq=self.s.request(b'\1');self.s.receive(0xc0,seq,status(epoch=7,mode=1,stamp=2000000),self.now)
        self.now+=.01;seq=self.s.request(b'\1')
        self.assertTrue(self.s.receive(0xc0,seq,status(epoch=1,mode=0,stamp=1),self.now))
        self.assertEqual(self.s.status['epoch'],1)
    def test_unrelated_write_does_not_fence_status(self):
        seq=self.s.request(b'\1');self.now+=.01;self.s.request(b'\x50\1')
        self.assertTrue(self.s.receive(0xc0,seq,status(mode=1),self.now))
    def test_disconnect_resets_generation_and_clock_domain(self):
        self.s.request(b'\1');self.s.disconnect();self.now=1
        self.assertIsNone(self.s.status_request_at)
        seq=self.s.request(b'\1');self.assertTrue(self.s.receive(0xc0,seq,status(),self.now))

class StopWritePreservationTests(unittest.TestCase):
    def app(self,plain=False):
        a=App.__new__(App);a.pending={};a._pending_since={};a.seq=0;a.serial_open_token=7
        a.ser=SimpleNamespace(is_open=True);a.serial_tx_queue=queue.Queue() if plain else TxQueue()
        a.serial_tx_results=queue.Queue();a.log=Mock();a.lbl_conn=Mock()
        a.vehicle=SimpleNamespace(legacy_guard=Mock(),session=SimpleNamespace(jobs={}))
        return a
    def send(self,a,cmd,p):return a.send_frame(cmd,p,('fixture',p))
    def native(self,fn,params=b'',extended=True):
        raw=bytes([0xc5,1,fn])+params;raw+=bytes([sum(raw)&255,0x5c])
        return bytes([6,len(raw)])+struct.pack('<I',0x1000)+raw if extended else bytes([4,len(raw)])+raw
    def test_stop_preserves_config_writes_context_and_relative_order(self):
        a=self.app();cb=Mock();writes=[]
        for cmd,p in ((0x10,b'\x08\x50'),(0x30,self.native(0x62,b'\1')),(1,b'echo')):
            seq=self.send(a,cmd,p);writes.append(seq);a.vehicle.session.jobs[seq]=(p,999,cb)
        read=self.send(a,0x21,b'\1');control=self.send(a,0x40,b'\5'+bytes(4))
        stop=self.send(a,0x40,b'\3')
        self.assertEqual(a.serial_tx_queue.get_nowait()[3],stop)
        self.assertEqual([a.serial_tx_queue.get_nowait()[3] for _ in writes],writes)
        for seq in writes:
            self.assertIn(seq,a.pending);self.assertIn(seq,a._seq_tx_pending);self.assertIn(seq,a.vehicle.session.jobs);self.assertIn(seq,a._pending_since)
        for seq in (read,control):self.assertNotIn(seq,a.pending);self.assertNotIn(seq,a._seq_tx_pending);self.assertNotIn(seq,a._pending_since)
        cb.assert_not_called()
    def test_ota_chunks_keep_order_and_pending_callbacks(self):
        a=self.app();seqs=[];callbacks=[]
        for p in (b'\x40'+bytes(13),b'\x41'+struct.pack('<I',0)+b'abc',b'\x41'+struct.pack('<I',3)+b'def',b'\x42'):
            seq=self.send(a,0x40,p);seqs.append(seq);cb=Mock();callbacks.append(cb);a.vehicle.session.jobs[seq]=(p,999,cb)
        stop=self.send(a,0x40,b'\3');self.assertEqual(a.serial_tx_queue.get_nowait()[3],stop)
        self.assertEqual([a.serial_tx_queue.get_nowait()[3] for _ in seqs],seqs)
        for seq,cb in zip(seqs,callbacks):self.assertIn(seq,a.vehicle.session.jobs);cb.assert_not_called()
    def test_raw_speed_and_enable_are_cancelled_not_preserved_as_writes(self):
        a=self.app()
        payloads=(self.native(0xf1,b'\0\x64'+struct.pack('>f',10.)),self.native(0xfa,b'\0',False),b'\2\x64'+struct.pack('<ff',10.,10.))
        for p in payloads:self.send(a,0x30,p)
        stop=self.send(a,0x40,b'\3');self.assertEqual(a.serial_tx_queue.qsize(),1);self.assertEqual(a.serial_tx_queue.get_nowait()[3],stop)
    def test_native_stop_priority_and_no_age_expiration(self):
        p=self.native(0xfa,b'\1');self.assertEqual(priority(0x30,p),0)
        a=self.app();clock=[0.];q=TxQueue(clock=lambda:clock[0]);frame=build_frame(0x30,19,p);q.put(frame);clock[0]=10
        port=SimpleNamespace(is_open=False,write=Mock(return_value=len(frame)))
        a._serial_tx_worker(7,port,q);port.write.assert_called_once_with(frame)
    def test_raw_selected_speed_obeys_stop_generation(self):
        a=self.app();q=queue.Queue();frame=build_frame(0x30,18,self.native(0xf1,b'\0\x64'+struct.pack('>f',10.)));q.put(frame);q.put(None);written=[]
        class Port:
            is_open=True
            @property
            def write_timeout(self):return .5
            @write_timeout.setter
            def write_timeout(self,v):a._tx_control_generation=a.__dict__.get('_tx_control_generation',0)+1
            def write(self,p):written.append(p);return len(p)
        a._serial_tx_worker(7,Port(),q);self.assertEqual(written,[]);self.assertIsInstance(a.serial_tx_results.get_nowait()[1],TxExpired)
    def test_broken_cancel_callback_does_not_prevent_stop(self):
        a=self.app();seq=self.send(a,0x40,b'\1');cb=Mock(side_effect=RuntimeError('injected callback'));a.vehicle.session.jobs[seq]=(b'\1',999,cb)
        stop=self.send(a,0x40,b'\3');self.assertEqual(a.serial_tx_queue.get_nowait()[3],stop);self.assertNotIn(seq,a.vehicle.session.jobs)
        self.assertEqual(a.last_stop_callback_error,'injected callback')
    def test_selected_write_is_not_forgotten_by_stop(self):
        a=self.app();seq=self.send(a,1,b'config');a.serial_tx_queue.get_nowait();self.send(a,0x40,b'\3')
        self.assertIn(seq,a.pending);self.assertIn(seq,a._seq_tx_pending)
    def test_write_age_is_preserved_when_read_lane_is_removed(self):
        now=[0.];q=TxQueue(clock=lambda:now[0]);write=build_frame(1,1,b'config');q.put(write);q.put(build_frame(0x21,2,b'\1'));now[0]=.3
        self.assertEqual(len(q.discard_for_stop()),1);frame,age=q.get_timed();self.assertEqual(frame,write);self.assertEqual(age,.3)
    def test_plain_queue_compatibility_preserves_writes(self):
        a=self.app(plain=True);write=self.send(a,1,b'config');read=self.send(a,0x21,b'\1');self.send(a,0x40,b'\3')
        self.assertIn(write,a.pending);self.assertNotIn(read,a.pending);self.assertEqual(a.serial_tx_queue.get_nowait()[3],write)
    def test_shutdown_sentinel_survives_selective_purge(self):
        q=TxQueue();q.put(None);q.put(build_frame(0x21,2,b'\1'))
        self.assertEqual(len(q.discard_for_stop()),1);self.assertIsNone(q.get_nowait())

if __name__=='__main__':unittest.main()
