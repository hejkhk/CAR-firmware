import struct
import unittest
from arm_info import decode_record, decode_diagnostics, READ_FUNCTIONS, diagnostic_deadline
from motor_official_ui import RESPONSE_DATA_LENGTHS
from vehicle_ui import TelemetryInbox, VehicleUI
from types import SimpleNamespace
import vehicle_protocol as vp

def sample(node=1,fn=0x31,source=2,success=True):
    n=RESPONSE_DATA_LENGTHS[fn]+5 if success else 6
    raw=bytearray(n);raw[:4]=bytes([0xC5,node,fn,1 if success else 0xE5]);raw[-2]=sum(raw[:-2])&255;raw[-1]=0x5C
    p=bytearray(52+n);p[:6]=bytes([6,1,source,n,node,fn]);struct.pack_into('<I4QII',p,8,1,42,1001000,1000000 if source else 0,1002000,1,0);p[52:]=raw
    return bytes(p)

class ArmTests(unittest.TestCase):
    def test_manual_read_never_starts_motion_lease(self):
        sent=[]
        ui=SimpleNamespace(native_node=SimpleNamespace(get=lambda:'1'),session=SimpleNamespace(ready=lambda *a:None,request=sent.append),movement=lambda *a,**k:self.fail('read started motion lease'))
        for fn in (0x20,0x94,0x96):
            raw=bytes([0xC5,1,fn,(0xC6+fn)&255,0x5C]);ui.native=SimpleNamespace(get=lambda:raw.hex())
            VehicleUI.raw_arm(ui)
        self.assertEqual(len(sent),3)
        raw=bytes([0xC5,1,0xFA,(0xC6+0xFA)&255,0x5C]);ui.native=SimpleNamespace(get=lambda:raw.hex())
        with self.assertRaises(ValueError):VehicleUI.raw_arm(ui)
        self.assertEqual(len(sent),3)
    def test_diagnostic_queue_age(self):
        self.assertEqual(diagnostic_deadline(1000000,1100000),2000000)
        self.assertEqual(diagnostic_deadline(1000000,1250000),2000000)
        self.assertEqual(diagnostic_deadline(1000000,1250001),0)
        self.assertEqual(diagnostic_deadline(1000000,999999),0)
    def test_all_six_all_commands(self):
        for node in range(1,7):
            for fn in READ_FUNCTIONS:
                with self.subTest(node=node,function=fn):
                    d=vp.decode_telemetry(sample(node,fn));self.assertEqual(d['node'],node);self.assertTrue(d['success']);self.assertEqual(d['clock_source'],'PPS')
    def test_invalid_crc_and_length(self):
        p=bytearray(sample());p[-2]^=1
        for bad in (bytes(p),sample()[:-1],sample()+b'\0'):
            with self.assertRaises(ValueError):decode_record(bad)
    def test_motor_error_is_not_zero_success(self):
        d=decode_record(sample(success=False));self.assertFalse(d['success']);self.assertEqual(d['fields'],{})
    def test_future_time_rejected(self):
        p=bytearray(sample());struct.pack_into('<Q',p,28,1002001)
        with self.assertRaises(ValueError):decode_record(p)
    def test_unsynced_retains_source_time(self):
        d=decode_record(sample(source=0));self.assertFalse(d['synced']);self.assertEqual(d['sample_us'],0);self.assertEqual(d['local_us'],1001000)
    def test_inbox_preserves_node_and_function(self):
        q=TelemetryInbox()
        for node in range(1,7):
            for fn in READ_FUNCTIONS:q.offer(1,100,sample(node,fn))
        self.assertEqual(len(q.drain()),126)
    def test_latest_replacement_is_per_key(self):
        q=TelemetryInbox();q.offer(1,100,sample(1));q.offer(1,200,sample(2));q.offer(1,300,sample(1))
        self.assertEqual(len(q.drain()),2);self.assertEqual(q.replaced,1)
    def test_unknown_keys_do_not_grow_cache(self):
        q=TelemetryInbox()
        for x in range(7,256):
            p=bytearray(sample());p[4]=x;q.offer(1,100,p)
        self.assertFalse(q.drain())
    def test_diagnostics(self):
        p=bytearray(46);p[:4]=b'\0\x27\x01\x02';struct.pack_into('<IIiiIIII',p,6,4,0,-123,1,2,3,4,5);p[38]=0x3F
        self.assertTrue(vp.response_matches(0xC0,p,b'\x27'));d=decode_diagnostics(p);self.assertEqual(d['rate_ppb'],-123);self.assertEqual(d['home_inputs'],63);self.assertFalse(d['configured'])

if __name__=='__main__': unittest.main()
