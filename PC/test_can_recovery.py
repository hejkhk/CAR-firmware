"""纪元绑定的显式CAN解锁；不连接串口、不建立运动租约。"""
import struct
import unittest
from types import SimpleNamespace
from vehicle_session import VehicleSession
from vehicle_ui import VehicleUI
from test_stop_epoch import status

class CanRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.sent=[]
        def send(cmd,p,context):
            seq=len(self.sent);self.sent.append((cmd,p,context));return seq
        self.s=VehicleSession(send,lambda *a:None,lambda *a:None,lambda:10.)
        seq=self.s.request(b'\1');p=bytearray(status());struct.pack_into('<I',p,76,0x1fff)
        self.s.receive(0xc0,seq,p);self.ui=SimpleNamespace(session=self.s)
    def test_epoch_payload_no_lease(self):
        before=len(self.sent);VehicleUI.recover_can_lock(self.ui)
        self.assertEqual([p for _,p,_ in self.sent[before:]],[b'\4'+struct.pack('<I',1)])
        self.assertFalse(self.s.lease_until)
    def test_stale_status_sends_nothing(self):
        self.s.status_at-=2;before=len(self.sent)
        with self.assertRaises(ValueError):VehicleUI.recover_can_lock(self.ui)
        self.assertEqual(len(self.sent),before)
    def test_old_capability_has_no_legacy_fallback(self):
        self.s.status['caps']=0xfff;before=len(self.sent)
        with self.assertRaises(ValueError):VehicleUI.recover_can_lock(self.ui)
        self.assertEqual(len(self.sent),before)
    def test_active_motion_not_unlocked(self):
        self.s.start_lease(1,'drive');before=len(self.sent)
        with self.assertRaises(ValueError):VehicleUI.recover_can_lock(self.ui)
        self.assertEqual(len(self.sent),before)
    def test_new_status_epoch_is_used(self):
        seq=self.s.request(b'\1');p=bytearray(status(2));struct.pack_into('<I',p,76,0x1fff)
        self.s.receive(0xc0,seq,p);VehicleUI.recover_can_lock(self.ui)
        self.assertEqual(self.sent[-1][1],b'\4'+struct.pack('<I',2))
    def test_send_failure_no_unversioned_retry(self):
        self.s.send=lambda *a:None;before=len(self.sent)
        with self.assertRaises(RuntimeError):VehicleUI.recover_can_lock(self.ui)
        self.assertEqual(len(self.sent),before);self.assertFalse(self.s.lease_until)

if __name__=='__main__':unittest.main()
