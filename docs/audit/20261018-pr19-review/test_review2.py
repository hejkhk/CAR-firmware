"""PR19 second review: real App allocator/session and firmware controller, no hardware."""
import argparse
import json
import queue
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
args=p.parse_args();sys.path.insert(0,str(args.root/'PC'))
import pc_vqf_module as m
import firmware_update as f
from vehicle_session import VehicleSession
from test_vehicle import status, ota_image

class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.now=100.0
        self.patch=patch.object(m.time,'perf_counter',side_effect=lambda:self.now);self.patch.start();self.addCleanup(self.patch.stop)
        a=self.a=m.App.__new__(m.App);a.pending={};a._pending_since={};a.seq=0
        a.ser=SimpleNamespace(is_open=True);a.serial_tx_queue=queue.Queue(1024);a.serial_tx_results=queue.Queue()
        a.serial_open_token=7;a.log=Mock();a.lbl_conn=Mock()
    def cycle(self,context=True):
        ids=[]
        for _ in range(256):
            seq=self.a.send_frame(0x40,b'\3',('vehicle',b'\3') if context else None)
            ids.append(seq)
            if seq is not None:
                self.a.serial_tx_queue.get_nowait();self.a.pending.pop(seq,None)
                self.a.__dict__.get('_seq_tx_pending',set()).discard(seq)
        self.assertEqual(ids,list(range(256)))
    def test_fast_wrap_cannot_reuse_completed_id(self):
        self.cycle();self.assertIsNone(self.a.send_frame(0x40,b'\3',('vehicle',b'\3')))
    def test_no_context_traffic_has_same_quarantine(self):
        self.cycle(False);self.assertIsNone(self.a.send_frame(1,b'echo'))
    def test_exact_250ms_boundary_still_blocked(self):
        self.cycle();self.a.send_frame(0x40,b'\3');self.now+=.25
        self.assertIsNone(self.a.send_frame(0x40,b'\3'))
    def test_reuse_after_guard_preserves_new_context(self):
        self.cycle();self.a.send_frame(0x40,b'\3');self.now+=.251
        seq=self.a.send_frame(0x40,b'\3',('vehicle',b'\3'))
        self.assertEqual(seq,0);self.assertEqual(self.a.pending[seq],('vehicle',b'\3'))
    def test_queued_frame_is_not_reused_even_after_seconds(self):
        for _ in range(256):self.a.send_frame(1,b'x')
        self.now+=5
        self.assertIsNone(self.a.send_frame(1,b'y'))
    def test_pending_transactions_are_never_overwritten(self):
        self.a.pending={i:('vehicle',b'\3') for i in range(256)}
        self.assertIsNone(self.a.send_frame(1,b'x'));self.assertEqual(len(self.a.pending),256)
    def test_tx_worker_releases_reservation_only_after_write(self):
        seq=self.a.send_frame(1,b'x');seen=[];self.a.serial_tx_queue.put(None)
        port=SimpleNamespace(is_open=True)
        def write(frame):seen.append(seq in self.a.__dict__.get('_seq_tx_pending',set()));return len(frame)
        port.write=write;self.a._serial_tx_worker(7,port,self.a.serial_tx_queue)
        self.assertEqual(seen,[True]);self.assertNotIn(seq,self.a.__dict__.get("_seq_tx_pending",set()))
    def test_write_failure_releases_reservation_but_not_quarantine(self):
        seq=self.a.send_frame(1,b'x');self.a.serial_tx_queue.put(None)
        port=SimpleNamespace(is_open=True,write=Mock(side_effect=OSError('injected')))
        self.a._serial_tx_worker(7,port,self.a.serial_tx_queue)
        self.assertNotIn(seq,self.a.__dict__.get("_seq_tx_pending",set()));self.assertFalse(self.a.serial_tx_results.empty())
        self.a.seq=seq;self.assertNotEqual(self.a.send_frame(1,b'y'),seq)
    def test_stop_purges_queued_work_without_reusing_canceled_id(self):
        first=self.a.send_frame(1,b'x',('echo',))
        stop=self.a.send_frame(0x40,b'\3',('vehicle',b'\3'))
        self.assertNotEqual(stop,first);self.assertNotIn(first,self.a.pending)
        self.assertNotIn(first,self.a.__dict__.get("_seq_tx_pending",set()))
        self.assertEqual(self.a.serial_tx_queue.qsize(),1)
    def test_delayed_reply_between_schedule_and_enqueue_cannot_complete_wrap(self):
        self.cycle();callbacks=[];s=VehicleSession(self.a.send_frame,lambda seq:self.a.pending.pop(seq,None),lambda *a:None,lambda:self.now)
        try:seq=s.request(b'\3',lambda *a:callbacks.append(a))
        except RuntimeError:seq=None
        if seq is not None:
            self.now+=.0001;s.receive(0xc0,seq,b'\0\3',received_at=self.now)
        self.assertFalse(callbacks,'old ACK completed a new command after fast wrap')
        self.assertIsNone(seq,'new request must wait rather than queue a reused ID')

class InstallTests(unittest.TestCase):
    def controller(self,old=7,new=7,baseline_build=True):
        flow=SimpleNamespace(awaiting_install=True,package=dict(target=1,version=7,image=ota_image(1,7)),
                             wait_started=100,install_baseline=dict(boot=11,imu_boot=21),phase='submitted')
        if baseline_build:flow.install_baseline['imu_build']=old
        flow.show=lambda phase,text:(setattr(flow,'phase',phase),setattr(flow,'text',text))
        c=f.FirmwareController.__new__(f.FirmwareController);c.flow=flow;c.connected=lambda:True
        c.vehicle=SimpleNamespace(versions=SimpleNamespace(info=dict(at=101,imu_valid=True,imu_boot=22,imu_build=new)))
        return c
    def verify(self,c):
        with patch.object(f.time,'perf_counter',return_value=102):c.verify_install()
    def test_rollback_same_build_new_boot_never_completes(self):
        c=self.controller();self.verify(c);self.assertNotEqual(c.flow.phase,'complete')
    def test_missing_baseline_build_never_completes(self):
        c=self.controller(baseline_build=False);self.verify(c);self.assertNotEqual(c.flow.phase,'complete')
    def test_different_old_build_and_target_new_build_can_complete(self):
        c=self.controller(old=6);self.verify(c);self.assertEqual(c.flow.phase,'complete')
    def test_wrong_reported_build_never_completes(self):
        c=self.controller(old=6,new=6);self.verify(c);self.assertNotEqual(c.flow.phase,'complete')
    def test_old_boot_never_completes(self):
        c=self.controller(old=6);c.vehicle.versions.info['imu_boot']=21;self.verify(c);self.assertNotEqual(c.flow.phase,'complete')
    def test_invalid_or_stale_identity_never_completes(self):
        for key,value in [('imu_valid',False),('at',99),('at',90),('at',103)]:
            c=self.controller(old=6);c.vehicle.versions.info[key]=value;self.verify(c);self.assertNotEqual(c.flow.phase,'complete')
    def test_delivered_package_has_new_identity(self):
        manifest=json.loads((args.root/'固件/BUILD_MANIFEST.json').read_text('utf8'))
        image=(args.root/'固件/OTA/F103_IMU_OTA.bin').read_bytes()
        self.assertEqual(manifest['package_version'],20261018)
        self.assertEqual(struct.unpack_from('<I',image,len(image)-4)[0],20261018)

args.out.parent.mkdir(parents=True,exist_ok=True)
result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(['SequenceTests','InstallTests'],sys.modules[__name__]))
row=dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),root=str(args.root),hardware_IO=0)
args.out.write_text(json.dumps(row,indent=2),'utf8')
print('REVIEW2_REGRESSION tests={tests} failures={failures} errors={errors} hardware_IO=0'.format(**row))
sys.exit(not result.wasSuccessful())
