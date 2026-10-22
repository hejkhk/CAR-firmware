"""Review regression: bounded dispatch, receipt deadlines and explicit zero-lease STOP."""
import inspect, queue, unittest
from unittest.mock import patch
import pc_vqf_module as m
from vehicle_session import VehicleSession
def drain_tick(s):
    if "defer_response_timeouts" in inspect.signature(s.tick).parameters:s.tick(defer_response_timeouts=True)
    else:s.tick()
class ReviewHardening(unittest.TestCase):
    def session(self):
        self.now=10.;self.sent=[];self.cb=[]
        def send(c,p,ctx):self.sent.append((c,p));return len(self.sent)
        return VehicleSession(send,lambda seq:None,lambda *a:None,lambda:self.now)
    def test_explicit_stop_without_lease(self):
        s=self.session();s.stop();self.assertIn((0x40,b'\x03'),self.sent)
    def test_explicit_stop_after_expired_lease(self):
        s=self.session();s.lease_until=9;s.stop();self.assertIn((0x40,b'\x03'),self.sent);self.assertEqual(s.lease_until,0)
    def test_dispatch_budget_yields_and_preserves_fifo(self):
        app=m.App.__new__(m.App);app.serial_rx_frames=queue.Queue();app.serial_open_token=1;seen=[]
        for n in range(100):app.serial_rx_frames.put((1,10_000_000,0xc0,n,b'\0\3'))
        clock=[0]
        def handle(*args):seen.append(args[1]);clock[0]+=2_000_000
        app.handle=handle
        with patch.object(m.time,'perf_counter_ns',side_effect=lambda:clock[0]):
            self.assertFalse(app.drain_serial_frames());self.assertEqual(seen,[0,1]);self.assertEqual(app.serial_rx_frames.qsize(),98)
    def test_queued_receipt_survives_slice_but_late_receipt_does_not(self):
        s=self.session();seq=s.request(b'\x03',lambda *a:self.cb.append(a),timeout=.1);self.now=10.106
        drain_tick(s);self.assertIn(seq,s.jobs)
        self.assertTrue(s.receive(0xc0,seq,b'\0\3',received_at=10.099));self.assertEqual(len(self.cb),1)
        seq=s.request(b'\x03',timeout=.1);self.now+=.106;drain_tick(s)
        self.assertFalse(s.receive(0xc0,seq,b'\0\3',received_at=self.now))
    def test_backlog_grace_is_bounded(self):
        s=self.session();seq=s.request(b'\3',timeout=.1);self.now+=.351;drain_tick(s);self.assertNotIn(seq,s.jobs)
    def test_backlog_does_not_extend_lease(self):
        s=self.session();s.lease_until=10.05;self.now=10.06;drain_tick(s)
        self.assertEqual(s.lease_until,0);self.assertIn((0x40,b'\3'),self.sent)
    def test_ota_guidance_distinguishes_handshake_and_storage(self):
        from firmware_update import ota_diagnostic_text,decode_ota_diagnostics
        from test_ota_stage_diagnostics import diagnostic
        d=decode_ota_diagnostics(diagnostic(stage=3,command=1,error=4))
        self.assertIn('PC0',ota_diagnostic_text(d))
        d['error']=6;d['remote_status']=3
        self.assertIn('EF4016',ota_diagnostic_text(d));self.assertNotIn('PC0',ota_diagnostic_text(d))
        d['stage']=5;self.assertIn('握手已通过',ota_diagnostic_text(d))
if __name__=='__main__':unittest.main()
