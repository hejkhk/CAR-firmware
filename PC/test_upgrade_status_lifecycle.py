"""Status callbacks may issue STOP before the response event is rendered; no board IO."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from firmware_update import UpgradeFlow
from vehicle_session import VehicleSession
from vehicle_ui import VehicleUI
from test_vehicle import Clock, status, ota_image

class UpgradeStatusLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock();self.sent=[]
        self.v=VehicleUI.__new__(VehicleUI)
        self.v.app=SimpleNamespace();self.v.state=Mock();self.v.result=Mock()
        self.v.diagnostics=Mock();self.v.clear_legacy_motion=Mock();self.v.online=True
        def send(cmd,payload,context):
            self.sent.append((cmd,payload));return len(self.sent)-1
        self.s=VehicleSession(send,lambda _:None,self.v.event,self.clock)
        self.v.session=self.s
    def test_status_callback_stop_does_not_crash_or_restore_old_status(self):
        seq=self.s.request(b'\1',lambda p,e:self.s.request(b'\3'))
        self.assertTrue(self.s.receive(0xc0,seq,status()))
        self.assertIsNone(self.s.status)
        self.assertEqual(self.sent[-1][1],b'\3')
        self.v.diagnostics.insert.assert_not_called()
    def test_real_upgrade_prepare_can_advance_to_stop(self):
        flow=UpgradeFlow(self.s,Mock(),Mock())
        self.v.firmware=SimpleNamespace(event=flow.event)
        flow.begin(dict(image=ota_image(0,7),target=0,version=7))
        self.assertTrue(self.s.receive(0xc0,0,status()))
        self.assertEqual(flow.phase,'prepare');self.assertIsNone(self.s.status)
        self.assertEqual(self.sent[-1][1],b'\3')
    def test_stop_ack_then_new_query_does_not_restore_pre_stop_mode(self):
        seq=self.s.request(b'\1',lambda p,e:self.s.request(b'\3'))
        self.s.receive(0xc0,seq,status(mode=1))
        stop_seq=len(self.sent)-1;self.s.receive(0xc0,stop_seq,b'\0\3')
        self.assertIsNone(self.s.status)
        query_seq=len(self.sent)-1;self.s.receive(0xc0,query_seq,status(mode=0,epoch=2))
        self.assertEqual(self.s.status['epoch'],2)
        self.assertIn('NORMAL',self.v.state.set.call_args.args[0])
    def test_normal_status_still_renders(self):
        seq=self.s.request(b'\1');self.s.receive(0xc0,seq,status())
        self.v.diagnostics.insert.assert_called_once()
        self.assertIn('NORMAL',self.v.state.set.call_args.args[0])
    def test_failed_status_does_not_render(self):
        seq=self.s.request(b'\1');self.s.receive(0xc0,seq,b'\x07\1')
        self.v.diagnostics.insert.assert_not_called()
        self.assertIsNone(self.s.status)

if __name__=='__main__':unittest.main()
