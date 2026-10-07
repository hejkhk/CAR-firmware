import struct
import time
import unittest
from unittest.mock import patch
import pc_vqf_module as protocol
from pps_diag import decode_pps, format_pps
import test_protocol as fixtures

def packet(source=2):
    p=bytearray(64);p[:4]=bytes([0,4,1,source])
    struct.pack_into('<4I2iI',p,4,40,39,35,2,-100000,3,25000)
    struct.pack_into('<QQIIQ',p,32,40000000,40100000,0,1,42)
    return p

class PpsTests(unittest.TestCase):
    def test_decode_signed_drift(self):
        d=decode_pps(packet());self.assertEqual(d['rate_ppb'],-100000)
        self.assertIn('-100.000ppm',format_pps(d));self.assertIn('非绝对精度',format_pps(d))

    def test_fallback_is_not_hardware_lock(self):
        for source in (0,1):
            self.assertNotIn('硬件同步已锁定',format_pps(decode_pps(packet(source))))

    def test_exact_length_schema_source(self):
        for p in (packet()[:-1],packet()+b'\0',bytes([0,4,2,2])+packet()[4:],bytes([0,4,1,3])+packet()[4:]):
            with self.assertRaises(ValueError):decode_pps(p)

    def test_locked_requires_fresh_sample_and_epoch(self):
        for offset,fmt,value in ((28,'<I',2500000),(32,'<Q',0),(40,'<Q',0),(56,'<Q',0)):
            p=packet();struct.pack_into(fmt,p,offset,value)
            with self.assertRaises(ValueError):decode_pps(p)

    def test_semantic_match(self):
        match=protocol.App._response_matches_context
        self.assertTrue(match(protocol.RSP_SYSTEM_INFO,packet(),('f407_system',4)))
        self.assertFalse(match(protocol.RSP_SYSTEM_INFO,packet(),('f407_system',3)))
        p=packet();p[2]=2
        self.assertFalse(match(protocol.RSP_SYSTEM_INFO,p,('f407_system',4)))

    def test_bad_schema_preserves_pending(self):
        app=protocol.App.__new__(protocol.App);app.pending={23:('f407_system',4)};app.log=lambda s:None
        p=packet();p[2]=2;app.handle(protocol.RSP_SYSTEM_INFO,23,p)
        self.assertIn(23,app.pending)

    def test_ui_reports_and_expires(self):
        app=fixtures.ProtocolTests._system_app();app.f103_boot_id=42
        with patch.object(protocol.time,'monotonic',return_value=10.0):
            app.handle_f407_system_response(9,packet(),('f407_system',4))
            self.assertIn('已锁定',app.f407_system_text.value)
        with patch.object(protocol.time,'monotonic',return_value=13.0):
            self.assertIn('已过期',app.f407_pps_text())
        with patch.object(protocol.time,'monotonic',return_value=9.0):
            self.assertIn('已过期',app.f407_pps_text())

    def test_wrong_boot_not_displayed_as_locked(self):
        app=fixtures.ProtocolTests._system_app();app.f103_boot_id=43
        app.handle_f407_system_response(9,packet(),('f407_system',4))
        self.assertNotIn('已锁定',app.f407_system_text.value)
        self.assertEqual(app.f407_pps_received_at,0.0)

    def test_invalid_packet_clears_old_lock(self):
        app=fixtures.ProtocolTests._system_app();app.f103_boot_id=42
        p=packet();struct.pack_into('<I',p,28,2500000)
        app.handle_f407_system_response(9,p,('f407_system',4))
        self.assertIn('诊断无效',app.f407_system_text.value)

if __name__=='__main__':unittest.main()
