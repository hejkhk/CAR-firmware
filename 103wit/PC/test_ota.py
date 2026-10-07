import unittest,struct
import test_vehicle as fixtures
from test_vehicle import status, ota_image
from vehicle_protocol import validate_image,decode_flash,response_matches
class ImageTests(unittest.TestCase):
 def test_all_targets(self):
  for node in range(3):self.assertTrue(validate_image(ota_image(node,7),node,7))
 def test_wrong_target_and_version(self):
  for node,ver in [(2,7),(1,8),(0,7)]:
   with self.assertRaises(ValueError):validate_image(ota_image(1,7),node,ver)
 def test_missing_tag_and_vectors(self):
  for off in [0,4,496,500,504,508]:
   b=bytearray(ota_image());b[off]^=255
   with self.subTest(off=off),self.assertRaises(ValueError):validate_image(b,0,99)
 def test_partition_limits(self):
  for node,limit in [(0,0x20000),(1,0xDC00),(2,0xDC00)]:
   self.assertTrue(validate_image(ota_image(node,1,limit),node,1))
   with self.assertRaises(ValueError):validate_image(ota_image(node,1,limit+1),node,1)
 def test_backends(self):
  for backend in range(4):
   b=bytearray(30);b[1]=0x30;b[5]=backend
   self.assertEqual(decode_flash(b)['backend'],backend)
 def test_boot_exact_length(self):
  self.assertTrue(response_matches(0xC0,b'\0\x45'+bytes(28),b'\x45'))
  self.assertFalse(response_matches(0xC0,b'\0\x45'+bytes(27),b'\x45'))
class ActivationTests(unittest.TestCase):
 setUp=fixtures.SessionTests.setUp
 def prepare(self):
  q=self.s.request(b'\1');self.s.receive(0xC0,q,status(mode=2))
  self.s.begin_stage(ota_image(),0,99)
  while self.s.stage:
   q=len(self.sent)-1;p=self.sent[-1][1];self.s.receive(0xC0,q,bytes([0,p[0]]))
 def test_no_activate_before_verified(self):
  q=self.s.request(b'\1');self.s.receive(0xC0,q,status(mode=2))
  with self.assertRaises(ValueError):self.s.activate()
 def test_old_capability_no_stage(self):
  q=self.s.request(b'\1');b=bytearray(status(mode=2));struct.pack_into('<I',b,76,63);self.s.receive(0xC0,q,b)
  with self.assertRaises(ValueError):self.s.begin_stage(ota_image(),0,99)
 def test_activation_checks_fresh_backend(self):
  self.prepare();q=self.s.activate();self.assertEqual(self.sent[-1][1],b'\x30')
  b=bytearray(30);b[1]=0x30;b[2]=1;b[4]=1;b[5]=1;struct.pack_into('<I',b,26,512)
  self.s.receive(0xC0,q,b);self.assertEqual(self.sent[-1][1],b'\x43')
  self.assertIsNone(self.s.verified_image)
 def test_wrong_backend_cancels_activation(self):
  self.prepare();q=self.s.activate();b=bytearray(30);b[1]=0x30;b[4]=1;b[5]=2;struct.pack_into('<I',b,26,512)
  self.s.receive(0xC0,q,b);self.assertFalse(any(x[1][0]==0x43 for x in self.sent))
 def test_disconnect_loses_activation_authority(self):
  self.prepare();self.s.disconnect();self.assertIsNone(self.s.verified_image)
 def test_release_command(self):
  self.prepare();self.s.release_update();self.assertEqual(self.sent[-1][1],b'\x44');self.assertIsNone(self.s.verified_image)

