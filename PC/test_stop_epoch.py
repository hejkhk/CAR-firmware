"""STOP之后只读取新状态，不复用旧控制纪元，不自动重新驾驶。"""
import struct
import unittest
from vehicle_session import VehicleSession


def status(epoch=1, stamp=1_000_000):
    p=bytearray(80);p[1:4]=bytes([1,1,0]);p[64]=1
    struct.pack_into('<IQI',p,4,2026102302,stamp,epoch)
    struct.pack_into('<II',p,72,0,0xfff)
    return bytes(p)


class StopEpochTests(unittest.TestCase):
    def setUp(self):
        self.sent=[];self.forgot=[];self.now=10.
        def send(cmd,p,context):
            seq=len(self.sent);self.sent.append((cmd,p,context));return seq
        self.s=VehicleSession(send,self.forgot.append,lambda *a:None,lambda:self.now)
        seq=self.s.request(b'\1');self.s.receive(0xc0,seq,status())

    def test_stop_invalidates_cached_control_state_immediately(self):
        self.s.start_lease(10,'drive');self.s.stop()
        self.assertIsNone(self.s.status)
        self.assertFalse(self.s.lease_until)
        with self.assertRaises(ValueError):self.s.ready()

    def test_status_query_started_before_stop_cannot_reopen_old_epoch(self):
        old=self.s.request(b'\1');self.s.stop()
        self.assertFalse(self.s.receive(0xc0,old,status()))
        self.assertIsNone(self.s.status)

    def test_stop_ack_triggers_only_read_and_explicit_restart_uses_new_epoch(self):
        self.s.start_lease(10,'drive');seq=self.s.stop()
        self.assertTrue(self.s.receive(0xc0,seq,b'\0\3'))
        self.assertEqual(self.sent[-1][1],b'\1')
        query=len(self.sent)-1;self.assertTrue(self.s.receive(0xc0,query,status(2,1_100_000)))
        self.assertEqual(self.s.ready()['epoch'],2);self.assertFalse(self.s.lease_until)
        before=len(self.sent);self.s.tick();self.assertEqual(len(self.sent),before)
        self.s.start_lease(1,'drive');self.s.tick()
        self.assertEqual(self.sent[-1][1],b'\5'+struct.pack('<I',2))

    def test_observing_remote_stop_epoch_does_not_send_another_stop(self):
        self.s.start_lease(10,'drive');seq=self.s.request(b'\1')
        self.s.receive(0xc0,seq,status(2,1_100_000))
        self.assertFalse(self.s.lease_until)
        self.assertFalse(any(p==b'\3' for _,p,_ in self.sent))
        self.assertEqual(self.s.ready()['epoch'],2)

    def test_failed_stop_send_still_invalidates_cache(self):
        self.s.send=lambda *a:None
        with self.assertRaises(RuntimeError):self.s.stop()
        self.assertIsNone(self.s.status)

    def test_ack_refresh_backpressure_does_not_resend_motion(self):
        seq=self.s.stop();self.s.send=lambda *a:None
        self.assertTrue(self.s.receive(0xc0,seq,b'\0\3'))
        self.assertIsNone(self.s.status);self.assertFalse(self.s.lease_until)


    def test_drive_disable_uses_only_stop_even_without_fresh_status(self):
        from types import SimpleNamespace
        from drive_ui import DriveUI
        for fresh in (True,False):
            with self.subTest(fresh=fresh):
                if not fresh:self.s.status=None
                ui=SimpleNamespace(active=True,vehicle=SimpleNamespace(stop=self.s.stop,session=self.s),
                    ready=self.s.ready,submission_failed=lambda exc:None)
                before=len(self.sent);DriveUI.enable(ui,False)
                self.assertFalse(ui.active)
                self.assertEqual([p for _,p,_ in self.sent[before:]],[b'\3'])
                self.assertIsNone(self.s.status)

    def test_vehicle_disable_uses_only_stop_even_without_fresh_status(self):
        from types import SimpleNamespace
        from vehicle_ui import VehicleUI
        for fresh in (True,False):
            with self.subTest(fresh=fresh):
                if not fresh:self.s.status=None
                ui=SimpleNamespace(session=self.s,stop=self.s.stop)
                before=len(self.sent);VehicleUI.enable_wheels(ui,False)
                self.assertEqual([p for _,p,_ in self.sent[before:]],[b'\3'])
                self.assertIsNone(self.s.status)


if __name__=='__main__':unittest.main()
