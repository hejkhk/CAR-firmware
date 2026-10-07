import unittest,struct,time
from unittest.mock import patch
import pc_vqf_module as m
import test_sync_lifetime as fixtures
import test_protocol as protocol_fixtures
import test_pps as pps_fixtures

class DispatchAgeTests(unittest.TestCase):
    def test_old_rx_cannot_establish_fresh_clock(self):
        a=fixtures.SyncLifetimeTests().app()
        for i in range(3):
            t0=1000000+i*1000000;rx=t0+250
            p=bytes([0,m.F407_SUB_TIME_SYNC])+struct.pack('<QQQ',t0,t0+5100,t0+5150)
            with patch.object(m.time,'monotonic',return_value=100+i*.1),patch.object(m.time,'perf_counter_ns',return_value=(rx+5000000)*1000):
                a.handle_f407_response(7,p,('f407_time_sync',t0),rx)
        self.assertFalse(a.f407_pc_sync_valid)
        self.assertEqual(a.f407_pc_sync_last_good_at,0)

    def test_ttl_uses_receive_not_dispatch_time(self):
        a=fixtures.SyncLifetimeTests().app()
        for i in range(3):
            t0=1000000+i*1000000;rx=t0+250
            p=bytes([0,m.F407_SUB_TIME_SYNC])+struct.pack('<QQQ',t0,t0+5100,t0+5150)
            with patch.object(m.time,'monotonic',return_value=100+i*.1),patch.object(m.time,'perf_counter_ns',return_value=(rx+100000)*1000):
                a.handle_f407_response(7,p,('f407_time_sync',t0),rx)
        self.assertTrue(a.f407_pc_sync_valid)
        self.assertAlmostEqual(a.f407_pc_sync_last_good_at,100.1)
        self.assertFalse(a.f407_check_sync_freshness(103.15))

    def test_expired_pps_reply_is_not_shown_as_locked(self):
        a=protocol_fixtures.ProtocolTests._system_app();a.f103_boot_id=42
        a.pending={9:('f407_system',4)}
        with patch.object(m.time,'monotonic',return_value=100),patch.object(m.time,'perf_counter_ns',return_value=5000000000):
            a.handle(m.RSP_SYSTEM_INFO,9,pps_fixtures.packet(),1000000)
        self.assertNotIn('已锁定',a.f407_system_text.value)

    def test_pps_display_expires_at_remote_sample_deadline(self):
        a=protocol_fixtures.ProtocolTests._system_app();a.f103_boot_id=42
        p=pps_fixtures.packet();struct.pack_into('<I',p,28,2_400_000)
        with patch.object(m.time,'monotonic',return_value=100):
            a.handle_f407_system_response(9,p,('f407_system',4))
            self.assertIn('已锁定',a.f407_pps_text())
        with patch.object(m.time,'monotonic',return_value=100.2):
            self.assertIn('已过期',a.f407_pps_text())

    def test_future_receive_stamp_rejected(self):
        a=fixtures.SyncLifetimeTests().app();t0=1000000;rx=t0+250
        p=bytes([0,m.F407_SUB_TIME_SYNC])+struct.pack('<QQQ',t0,t0+5100,t0+5150)
        with patch.object(m.time,'monotonic',return_value=100),patch.object(m.time,'perf_counter_ns',return_value=(rx-1)*1000):
            a.handle_f407_response(7,p,('f407_time_sync',t0),rx)
        self.assertEqual(a.f407_pc_sync_samples,[])

    def test_dispatch_limit_boundary(self):
        for delay,accepted in ((250000,True),(250001,False)):
            a=fixtures.SyncLifetimeTests().app();t0=1000000;rx=t0+250
            p=bytes([0,m.F407_SUB_TIME_SYNC])+struct.pack('<QQQ',t0,t0+5100,t0+5150)
            with patch.object(m.time,'monotonic',return_value=100),patch.object(m.time,'perf_counter_ns',return_value=(rx+delay)*1000):
                a.handle_f407_response(7,p,('f407_time_sync',t0),rx)
            self.assertEqual(bool(a.f407_pc_sync_samples),accepted)

if __name__=='__main__':unittest.main()
