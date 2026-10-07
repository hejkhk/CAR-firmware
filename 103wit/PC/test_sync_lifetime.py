import unittest,struct
from unittest.mock import patch
from types import SimpleNamespace
import pc_vqf_module as m
class Sink:
 def set(self,x):self.value=x
class SyncLifetimeTests(unittest.TestCase):
 def app(self):
  a=m.App.__new__(m.App)
  a.f407_pc_sync_samples=[];a.f407_pc_sync_rebase_samples=[]
  a.f407_pc_sync_valid=False;a.f407_pc_sync_last_good_at=0
  a.f407_pc_sync_pending=False;a.f407_pc_sync_seq=7
  a.f407_last_sync_clock_us=None;a.f407_sample_pc_us=None
  a.f407_pc_sync_rtt_rejects=0;a.f407_pc_sync_offset_rejects=0
  a.f407_pc_sync_warmup=3;a.f407_minus_pc_us=0
  a.vehicle=SimpleNamespace(sync_good_at=0)
  return a
 def feed(self,a,now,index=0,delay=200):
  t0=1_000_000+index*1_000_000;t1=t0+5000+delay//2;t2=t1+50;t3=t0+delay+50
  p=bytes([0,m.F407_SUB_TIME_SYNC])+struct.pack('<QQQ',t0,t1,t2)
  with patch.object(m.time,'monotonic',return_value=now),patch.object(m.time,'perf_counter_ns',return_value=t3*1000):
   a.handle_f407_response(7,p,('f407_time_sync',t0),t3)
 def warm(self):
  a=self.app()
  for i in range(3):self.feed(a,100+i*.1,i)
  return a
 def test_three_samples_map_known_clock_offset(self):
  a=self.warm();self.assertTrue(a.f407_pc_sync_valid)
  self.assertEqual(a.f407_minus_pc_us,5000);self.assertEqual(a.f407_pc_sync_rtt_us,200)
 def test_ttl_boundary_clears_pose_and_vehicle_clock(self):
  a=self.warm();a.f407_sample_pc_us=123
  self.assertTrue(a.f407_check_sync_freshness(103.199))
  self.assertFalse(a.f407_check_sync_freshness(103.2))
  self.assertIsNone(a.f407_sample_pc_us);self.assertEqual(a.vehicle.sync_good_at,0)
  self.assertEqual(a.f407_pc_sync_samples,[])
 def test_monotonic_clock_reversal_invalidates(self):
  a=self.warm();self.assertFalse(a.f407_check_sync_freshness(99))
 def test_recovery_requires_three_new_samples(self):
  a=self.warm();a.f407_check_sync_freshness(104)
  self.feed(a,105,4);self.assertFalse(a.f407_pc_sync_valid)
  self.feed(a,105.1,5);self.assertFalse(a.f407_pc_sync_valid)
  self.feed(a,105.2,6);self.assertTrue(a.f407_pc_sync_valid)
 def test_rejected_rtt_does_not_extend_lifetime(self):
  a=self.warm();last=a.f407_pc_sync_last_good_at
  self.feed(a,102,3,delay=20_000)
  self.assertEqual(a.f407_pc_sync_last_good_at,last)
  self.assertFalse(a.f407_check_sync_freshness(104))
 def test_old_low_rtt_is_removed_before_selection(self):
  a=self.warm();a.f407_pc_sync_samples.insert(0,(1,5000,90))
  self.feed(a,101,3)
  self.assertEqual(a.f407_pc_sync_rtt_us,200)
  self.assertTrue(all(x[2]>=96 for x in a.f407_pc_sync_samples))
 def test_outlier_does_not_refresh_valid_mapping(self):
  a=self.warm();last=a.f407_pc_sync_last_good_at
  t0=9_000_000;p=bytes([0,m.F407_SUB_TIME_SYNC])+struct.pack('<QQQ',t0,t0+30000,t0+30050)
  with patch.object(m.time,'monotonic',return_value=102),patch.object(m.time,'perf_counter_ns',return_value=(t0+250)*1000):a.handle_f407_response(7,p,('f407_time_sync',t0),t0+250)
  self.assertEqual(a.f407_pc_sync_last_good_at,last)
 def test_invalid_chain_status_discards_previous_sample(self):
  a=self.warm();a.f407_sample_pc_us=123;a.f407_status=Sink()
  a.f407_pending_seq=9;a.f407_request_pending=True;a.f407_protocol_received=False
  a.handle_f407_response(9,bytes([13,m.F407_SUB_GET])+bytes(14),('f407_pose',),0)
  self.assertIsNone(a.f407_sample_pc_us)
if __name__=='__main__':unittest.main()
