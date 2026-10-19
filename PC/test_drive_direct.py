"""Explicit hold authorizes only that hold; no physical IO."""
import unittest,time,tempfile,json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from drive_ui import DriveUI,load_directions,save_directions
from vehicle_session import VehicleSession
class Var:
 def __init__(self,v):self.v=v
 def get(self):return self.v
 def set(self,v):self.v=v
class DirectDriveTests(unittest.TestCase):
 def setUp(self):
  self.sent=[]
  def send(cmd,p,ctx):self.sent.append(bytes(p));return len(self.sent)
  self.s=VehicleSession(send,lambda seq:None,lambda *args:None)
  self.s.status=dict(mode=0,caps=0x7ff,epoch=7,fatal=0,motion_flags=0,token=0)
  self.s.status_at=self.s.clock()
  self.v=SimpleNamespace(session=self.s,unlocked=Var(False),firmware=SimpleNamespace(flow=SimpleNamespace(busy=False)))
  self.v.movement=lambda mode,source:self.s.start_lease(10,source)
  self.d=DriveUI.__new__(DriveUI);d=self.d;d.app=SimpleNamespace(serial_open_token=1);d.vehicle=self.v
  d.confirmed=Var(True);d.dirs=[Var(v) for v in (0,0,1,1)];d.speed=Var('.1');d.feedback=Var('')
  d.active=False;d.probing=False;d.generation=0;d.policy_ready_at=time.monotonic();d.policy_identity=d.identity(self.s.status)
 def test_press_is_authorization_without_per_run_checkbox_or_enable(self):
  self.d.press('N');self.assertTrue(self.d.active);self.assertTrue(self.v.unlocked.get())
  self.assertEqual([p[0] for p in self.sent],[0x13]);self.assertEqual(self.s.lease_source,'drive')
 def test_release_cancels_and_late_ack_never_resumes(self):
  self.d.press('N');callback=next(iter(self.s.jobs.values()))[2];self.d.release();before=len(self.sent)
  callback(bytes([0,0x13]),None);self.assertEqual(len(self.sent),before);self.assertFalse(self.d.active)
  self.assertFalse(self.v.unlocked.get());self.assertEqual(self.s.lease_until,0);self.assertEqual(self.sent[-1],b'\3')
 def test_probe_press_not_saved_for_delayed_launch(self):
  self.d.probing=True
  with self.assertRaises(ValueError):self.d.press('N')
  self.d.probing=False;self.assertFalse(self.sent);self.assertFalse(self.d.active)
 def test_old_firmware_cannot_claim_auto_start(self):
  self.s.status['caps']=0x3ff
  with self.assertRaises(ValueError):self.d.press('N')
  self.assertFalse(self.sent)
 def test_expired_preparation_and_connection_change_never_start(self):
  for change in ('age','connection','epoch'):
   with self.subTest(change=change):
    self.d.policy_ready_at=time.monotonic();self.d.policy_identity=self.d.identity(self.s.status)
    if change=='age':self.d.policy_ready_at-=2
    elif change=='connection':self.d.app.serial_open_token+=1
    else:self.s.status['epoch']+=1
    with self.assertRaises(ValueError):self.d.press('N')
    self.assertFalse(self.sent)
 def test_unknown_wheel_direction_stays_unknown(self):
  self.d.confirmed.set(False)
  with self.assertRaises(ValueError):self.d.press('N')
  self.assertFalse(self.sent)
 def test_maintenance_fault_and_upgrade_deny(self):
  for key in ('maintenance','fatal','upgrade'):
   with self.subTest(key=key):
    self.s.status.update(mode=2 if key=='maintenance' else 0,fatal=1 if key=='fatal' else 0)
    self.v.firmware.flow.busy=key=='upgrade';self.d.policy_identity=self.d.identity(self.s.status)
    with self.assertRaises(ValueError):self.d.press('N')
    self.assertFalse(self.d.active);self.assertFalse(self.s.lease_until)
 def test_error_ack_revokes_intent_and_lease(self):
  self.d.press('N');callback=next(iter(self.s.jobs.values()))[2];callback(None,'BUSY')
  self.assertFalse(self.d.active);self.assertFalse(self.s.lease_until);self.assertEqual(self.sent[-1],b'\3')
 def test_repeated_press_does_not_build_motion_backlog(self):
  self.d.press('N')
  with self.assertRaises(ValueError):self.d.press('N')
  self.assertEqual(sum(p[0]==0x13 for p in self.sent),1);self.assertFalse(self.s.lease_until)
 def test_directions_persist_only_configuration_not_motion_authority(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'directions.json';self.assertIsNone(load_directions(p))
   save_directions([0,1,0,1],p);self.assertEqual(load_directions(p),[0,1,0,1])
   data=json.loads(p.read_text());self.assertEqual(set(data),{'schema','verified','forward_dirs'})
   self.assertFalse(p.with_suffix('.tmp').exists())
 def test_bad_settings_never_confirm_unknown_directions(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'directions.json'
   for obj in ({},[],dict(schema=1,verified=True,forward_dirs=[True,0,1,1]),dict(schema=1,verified=False,forward_dirs=[0]*4)):
    p.write_text(json.dumps(obj));self.assertIsNone(load_directions(p))
 def test_press_queue_error_revokes_automatically_granted_lease(self):
  self.s.send=lambda *a:None
  with self.assertRaises(RuntimeError):self.d.press('N')
  self.assertFalse(self.d.active);self.assertFalse(self.s.lease_until);self.assertFalse(self.v.unlocked.get())
if __name__=='__main__':unittest.main()
