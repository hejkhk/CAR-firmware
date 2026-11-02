"""Offline protocol, transaction, telemetry and GUI integration regressions."""
import json
import math
import queue
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import vehicle_protocol as p
from vehicle_session import VehicleSession
from vehicle_ui import TelemetryInbox
from pc_vqf_module import App, FrameParser

def status(epoch=1, mode=0, token=0, stamp=1000000):
    r=bytearray(80);r[1:4]=bytes([1,1,mode]);struct.pack_into('<IQI',r,4,20261003,stamp,epoch)
    r[64]=1;struct.pack_into('<II',r,72,token,0xFF)
    return bytes(r)

def ota_image(target=0,version=99,size=512):
    base=0x08020000 if target==0 else 0x08002000
    raw=bytearray(size);struct.pack_into('<II',raw,0,0x20001000,base+9)
    struct.pack_into('<4I',raw,size-16,0x3241544F,target,base,version)
    return bytes(raw)

class Clock:
    def __init__(self):self.t=10.0
    def __call__(self):return self.t

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.sent=[];self.forgot=[];self.events=[];self.clock=Clock()
        def send(cmd,payload,context):
            seq=len(self.sent)%256;self.sent.append((cmd,payload,context));return seq
        self.s=VehicleSession(send,self.forgot.append,lambda k,v:self.events.append((k,v)),self.clock)
        seq=self.s.request(b'\1');self.s.receive(0xC0,seq,status())
    def test_no_heartbeat_at_startup(self):
        self.clock.t+=.1;self.s.tick();self.assertEqual(len(self.sent),1)
    def test_semantic_mismatch_preserves_transaction(self):
        seq=self.s.request(b'\x50\1')
        for cmd,payload in [(0xA0,b'\0\x50\1'),(0xC0,b'\0\x50\2'),(0xC0,b'\0\x50')]:
            self.assertFalse(self.s.receive(cmd,seq,payload));self.assertIn(seq,self.s.jobs)
        self.assertTrue(self.s.receive(0xC0,seq,b'\0\x50\1'))
    def test_wrong_seq_does_not_complete(self):
        seq=self.s.request(b'\3');self.assertFalse(self.s.receive(0xC0,seq+1,b'\0\3'))
        self.assertIn(seq,self.s.jobs)
    def test_heartbeat_only_explicit_lease(self):
        self.s.start_lease(2,'test');self.s.tick()
        self.assertEqual(self.sent[-1][1],b'\5'+struct.pack('<I',1))
        self.s.receive(0xC0,len(self.sent)-1,b'\0\5');self.s.stop()
        count=len(self.sent);self.clock.t+=.1;self.s.tick();self.assertEqual(len(self.sent),count)
    def test_ui_pause_cannot_renew_expired_motion(self):
        self.s.start_lease(10,'test');self.clock.t+=.3;self.s.tick()
        self.assertFalse(self.s.lease_until);self.assertEqual(self.sent[-1][1],b'\3')
    def test_lost_heartbeat_halts_without_motion_retry(self):
        self.s.start_lease(10,'test');self.s.tick();self.clock.t+=.23;self.s.tick()
        self.assertFalse(self.s.lease_until)
        self.assertEqual(sum(x[1][0]==5 for x in self.sent),1)
    def test_epoch_change_invalidates_control(self):
        self.s.start_lease(10,'test');seq=self.s.request(b'\1')
        self.s.receive(0xC0,seq,status(epoch=2));self.assertFalse(self.s.lease_until)
        self.assertEqual(self.s.status['epoch'],2)
    def test_clock_rollback_invalidates_control(self):
        self.s.start_lease(10,'test');seq=self.s.request(b'\1')
        self.s.receive(0xC0,seq,status(stamp=10));self.assertFalse(self.s.lease_until)
    def test_stale_status_and_transition_gate(self):
        self.s.transition=True
        with self.assertRaises(ValueError):self.s.ready()
        self.s.transition=False;self.clock.t+=2
        with self.assertRaises(ValueError):self.s.start_lease(10,'test')
    def test_token_monotonic_shared_domains(self):
        self.assertEqual((self.s.next_token(),self.s.next_token()),(1,2))
        seq=self.s.request(b'\1');self.s.receive(0xC0,seq,status(token=1))
        self.assertEqual(self.s.next_token(),3)
    def test_disconnect_forgets_and_does_not_resume(self):
        self.s.start_lease(10,'test');self.s.request(b'\x24');self.s.disconnect()
        self.assertFalse(self.s.jobs);self.assertIsNone(self.s.status);self.assertFalse(self.s.lease_until)
    def test_two_domains_require_explicit_stop(self):
        self.s.start_lease(5,'chassis')
        with self.assertRaises(ValueError):self.s.start_lease(5,'arm')
    def test_image_async_ack_chain_and_crc(self):
        seq=self.s.request(b'\1');self.s.receive(0xC0,seq,status(mode=2))
        image=ota_image()
        self.s.begin_stage(image,0,99)
        self.assertEqual(len(self.sent[-1][1]),14)
        self.assertEqual(self.sent[-1][1][0],0x40)
        while self.s.stage:
            seq=len(self.sent)-1;req=self.sent[-1][1]
            self.s.receive(0xC0,seq,bytes([0,req[0]]))
        chunks=[x[1] for x in self.sent if x[1][0]==0x41]
        self.assertEqual([struct.unpack_from('<I',x,1)[0] for x in chunks],[0,192,384])
        self.assertEqual(b''.join(x[5:] for x in chunks),image)
        self.assertFalse(any(x[1][0]==0x43 for x in self.sent))
        self.assertIn('CRC',self.events[-2][1] if self.events[-2][0]=='stage' else str(self.events))
    def test_stage_cancel_ignores_inflight_ack(self):
        seq=self.s.request(b'\1');self.s.receive(0xC0,seq,status(mode=2))
        self.s.begin_stage(ota_image(1,1,32),1,1);seq=len(self.sent)-1;self.s.cancel_stage()
        self.s.receive(0xC0,seq,b'\0\x40');self.assertEqual(len(self.sent),seq+1)
    def test_stage_error_never_commits(self):
        seq=self.s.request(b'\1');self.s.receive(0xC0,seq,status(mode=2))
        self.s.begin_stage(ota_image(1,1,32),1,1);seq=len(self.sent)-1
        self.s.receive(0xC0,seq,b'\6\x40');self.assertIsNone(self.s.stage)
        self.assertFalse(any(x[1][0]==0x42 for x in self.sent))

class CodecTests(unittest.TestCase):
    def test_exact_lengths_and_status_namespace(self):
        for sub,size in p.LENGTHS.items():
            req=bytes([sub,1]) if sub==0x50 else bytes([sub])
            good=bytearray(size);good[1]=sub
            if sub==1:good[:]=status()
            if sub==0x50:good[2]=1
            if sub==0x46:good[2]=1
            if sub==0x15:good[2]=1
            if sub==0x73:good[2]=1
            with self.subTest(sub=sub):
                self.assertTrue(p.response_matches(0xC0,good,req))
                self.assertFalse(p.response_matches(0xC0,good+b'\0',req))
                self.assertFalse(p.response_matches(0xC0,good[:-1],req))
                self.assertTrue(p.response_matches(0xC0,bytes([2,sub]),req))
                self.assertFalse(p.response_matches(0xC0,bytes([14,sub]),req))
                self.assertFalse(p.response_matches(0xC0,bytes([2,sub,0]),req))
    def test_status_fields(self):
        d=p.decode_status(status(7,1,33));self.assertEqual((d['epoch'],d['mode'],d['token']),(7,1,33))
        self.assertEqual(d['caps'],255);self.assertEqual(len(d['stack_words']),6)
    def test_config_round_trip(self):
        blob=p.config_blob([.1,.5,8,300],[-1]*6,[1]*6)
        self.assertEqual(len(blob),68);self.assertEqual(p.decode_config(blob)['lower'],(-1,)*6)
        self.assertTrue(p.response_matches(0xC0,b'\0\x32'+blob,b'\x32'))
        self.assertTrue(p.response_matches(0xC0,b'\0\x32',b'\x32'))
        self.assertFalse(p.response_matches(0xC0,b'\0\x32'+blob+b'\0',b'\x32'))
    def test_geometry_only_config_does_not_require_invented_arm_limits(self):
        blob=p.config_blob([.1,.5,8,300],[],[],flags=1)
        self.assertEqual(p.decode_config(blob)['flags'],1)
        self.assertEqual(blob[20:],bytes(48))
    def test_nan_inf_geometry_limits_targets(self):
        for invalid in (math.nan,math.inf,-math.inf):
            with self.assertRaises(ValueError):p.geometry([invalid,.5,8,300])
            with self.assertRaises(ValueError):p.limits([invalid]*6,[1]*6)
            with self.assertRaises(ValueError):p.arm_target(1,1,1000000,1000,[invalid]*6)
        with self.assertRaises(ValueError):p.limits([1]*6,[1]*6)
    def test_arm_target_layout(self):
        raw=p.arm_target(2,3,444444,1000,[.1]*6)
        self.assertEqual(len(raw),46);self.assertEqual(raw[-1],0)
        self.assertEqual(struct.unpack_from('<IIQI',raw,1),(2,3,444444,1000))
    def test_arm_status_finite(self):
        raw=bytearray(100);raw[1]=0x24;struct.pack_into('<f',raw,52,math.nan)
        self.assertFalse(p.response_matches(0xC0,raw,b'\x24'))
    def test_raw_reply_strict_inner_packet(self):
        raw=bytes.fromhex('C5 01 20 01 10 0A 01 5C')
        raw=raw[:-2]+bytes([sum(raw[:-2])&255,0x5C])
        r=b'\0\x26'+struct.pack('<Q',987)+bytes([0,0x20,1,len(raw)])+raw
        self.assertTrue(p.response_matches(0xC0,r,b'\x26'))
        self.assertFalse(p.response_matches(0xC0,r[:-1]+b'\0',b'\x26'))
        self.assertFalse(p.response_matches(0xC0,r+b'\0',b'\x26'))
    def test_telemetry_all_topics(self):
        cases=[bytes([1,1,1,0])+bytes(52),bytes([2,1,0,0])+bytes(68),
               bytes([3,1,1,0])+bytes(24),bytes([4,1,1,0x90])+bytes(8)+bytes([0,2,0x50,0x34,21])+bytes(42),
               bytes([5,1,0,1])+bytes(8)+b'\0\x09'+bytes(230)]
        for i,raw in enumerate(cases,1):
            self.assertEqual(p.decode_telemetry(raw)['topic'],i)
            with self.assertRaises(ValueError):p.decode_telemetry(raw+b'\0')
        self.assertIn('非采样',p.decode_telemetry(cases[3])['timestamp_kind'])
    def test_invalid_can_dlc(self):
        raw=bytearray([3,1,1,0])+bytearray(24);raw[16]=9
        with self.assertRaises(ValueError):p.decode_telemetry(raw)
    def test_frame_roundtrip_new_messages(self):
        from pc_vqf_module import build_frame
        for cmd in (0x40,0xC0,0xE0):
            for n in (2,30,46,68,70,72,80,96,100,244,256):
                payload=bytes(n);frame=build_frame(cmd,91,payload);parser=FrameParser();out=[]
                for byte in frame:out+=parser.feed(bytes([byte]))
                self.assertEqual(out,[(cmd,91,payload)])

class InboxTests(unittest.TestCase):
    def test_unknown_topics_cannot_grow_render_cache(self):
        inbox=TelemetryInbox()
        for topic in range(256):
            for reg in range(256):
                raw=bytearray(20);raw[0]=topic;raw[15]=reg
                inbox.offer(1,1,raw)
        self.assertLessEqual(len(inbox.latest),9)
    def test_latest_values_are_bounded_and_registers_separate(self):
        inbox=TelemetryInbox()
        for n in range(1000):inbox.offer(1,n,bytes([1,1,0,0])+bytes(52))
        self.assertEqual(len(inbox.latest),1);self.assertEqual(inbox.replaced,999)
        for reg in (0x34,0x51):inbox.offer(1,1000,bytes([4,1,1,0x90])+bytes(8)+bytes([0,2,0x50,reg,4])+bytes(8))
        self.assertEqual(len(inbox.drain()),3);self.assertFalse(inbox.latest)
    def test_recording_drains_and_preserves_raw_frames(self):
        inbox=TelemetryInbox()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'log.jsonl';inbox.start_record(path)
            for i in range(20):inbox.offer(7,i,b'\1\1\0\0'+bytes(52))
            inbox.stop_record();inbox.writer.join(3);self.assertFalse(inbox.writer.is_alive())
            lines=[json.loads(x) for x in path.read_text().splitlines()]
            self.assertEqual(len(lines),22);self.assertEqual(lines[-1]['record_drops'],0)
            self.assertEqual(lines[1]['connection'],7)

class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a=App();cls.a.withdraw();cls.a.update_idletasks()
    @classmethod
    def tearDownClass(cls):cls.a.destroy()
    def setUp(self):
        self.a.vehicle.session.disconnect();self.a.vehicle.online=False
        self.a.pending.clear();self.a._closing=False
        self.a._seq_quarantine_until={};self.a._seq_tx_pending=set()
        self.a.ser=type('FakeSerial',(),{'is_open':True})()
        self.a.serial_tx_queue=queue.Queue(maxsize=128)
        self.a.motor_armed.set(False);self.a.vehicle.unlocked.set(False)
    def test_all_pages_construct(self):
        self.assertTrue(self.a.t_motor.winfo_exists());self.assertTrue(self.a.vehicle.frame.winfo_exists())
    def test_shared_transport_full_status_exchange(self):
        seq=self.a.vehicle.session.request(b'\1')
        frame=self.a.serial_tx_queue.get_nowait()
        self.assertEqual(FrameParser().feed(frame),[(0x40,seq,b'\1')])
        self.a.handle(0xC0,seq,status())
        self.assertNotIn(seq,self.a.pending);self.assertEqual(self.a.vehicle.session.status['build'],20261003)
    def test_bad_ack_preserves_app_and_session_pending(self):
        seq=self.a.vehicle.session.request(b'\x50\1')
        self.a.handle(0xC0,seq,b'\0\x50\2')
        self.assertIn(seq,self.a.pending);self.assertIn(seq,self.a.vehicle.session.jobs)
        self.a.handle(0xC0,seq,b'\0\x50\1');self.assertNotIn(seq,self.a.pending)
    def test_telemetry_seq0_does_not_consume_command(self):
        self.a.pending[0]=('vehicle',b'\1')
        self.a.handle(0xE0,0,bytes([1,1,1,0])+bytes(52),123)
        self.assertIn(0,self.a.pending)
    def test_seq_wrap_skips_live_context(self):
        self.a.seq=255;self.a.pending[255]=('vehicle',b'\1');self.a.pending[0]=('vehicle',b'\1')
        seq=self.a.send_frame(0x40,b'\x24',('vehicle',b'\x24'));self.assertEqual(seq,1)
    def test_old_motor_ping_allowed_normal_motion_blocked(self):
        self.a.vehicle.session.status=p.decode_status(status());self.a.vehicle.session.status_at=time.monotonic()
        read=bytes([6,5])+struct.pack('<I',0x1000)+bytes.fromhex('C5 01 20 E6 5C')
        self.assertIsNotNone(self.a.send_frame(0x30,read,('motor_cmd',6,0x20)))
        with self.assertRaises(ValueError):self.a.send_frame(0x30,b'\3\0',('motor_cmd',3,0))
    def test_debug_motion_requires_both_unlocks(self):
        s=self.a.vehicle.session;s.status=p.decode_status(status(mode=1));s.status_at=time.monotonic()
        with self.assertRaises(ValueError):self.a.send_frame(0x30,b'\3\0',('motor_cmd',3,0))
        self.a.motor_armed.set(True);self.a.vehicle.unlocked.set(True)
        self.assertIsNotNone(self.a.send_frame(0x30,b'\3\0',('motor_cmd',3,0)))
        self.assertEqual(s.lease_source,'legacy')
    def test_stop_purges_queued_motion(self):
        self.a.serial_tx_queue.put(b'\xaa\x55\x30\x05\0\0\0\0')
        self.a.vehicle.session.stop()
        frames=[]
        while not self.a.serial_tx_queue.empty():frames+=FrameParser().feed(self.a.serial_tx_queue.get_nowait())
        self.assertEqual([x[2] for x in frames],[b'\3'])
    def test_direct_f103_does_not_gain_vehicle_gate(self):
        self.assertIsNotNone(self.a.send_frame(0x10,b'\x05\x50',('jy_ping',)))
    def test_mode_change_requires_fresh_epoch_confirmation(self):
        v=self.a.vehicle;s=v.session
        s.status=p.decode_status(status());s.status_at=time.monotonic();v.mode.set('DEBUG')
        v.change_mode();self.assertTrue(s.transition)
        mode_seq=next(k for k,j in s.jobs.items() if j[0][0]==2)
        self.a.handle(0xC0,mode_seq,b'\0\2')
        with self.assertRaises(ValueError):s.ready(1)
        query=next(k for k,j in s.jobs.items() if j[0][0]==1)
        self.a.handle(0xC0,query,status(epoch=2,mode=1))
        self.assertFalse(s.transition);self.assertEqual(s.ready(1)['epoch'],2)
    def test_gui_geometry_config_and_normal_velocity(self):
        v=self.a.vehicle;s=v.session
        s.status=p.decode_status(status(mode=1));s.status_at=time.monotonic()
        for var,value in zip(v.geometry_vars,('.1','.5','8','300')):var.set(value)
        v.apply_geometry()
        seq=next(k for k,j in s.jobs.items() if j[0][0]==0x10)
        self.assertEqual(len(s.jobs[seq][0]),17)
        self.a.handle(0xC0,seq,b'\0\x10')
        s.status=p.decode_status(status(mode=0));v.unlocked.set(True);v.vx.set('.1');v.wz.set('0')
        v.drive()
        req=next(j[0] for j in s.jobs.values() if j[0][0]==0x11)
        self.assertEqual(struct.unpack_from('<II',req,1),(1,1))
        self.assertEqual(s.lease_source,'chassis')
    def test_invalid_sample_time_shows_unavailable_not_huge_age(self):
        v=self.a.vehicle;self.a.f407_pc_sync_valid=True;v.sync_good_at=time.monotonic()
        v.telemetry(time.perf_counter_ns()//1000,bytes([1,1,0,0])+bytes(52))
        self.assertIsNone(v.snapshots[(1,0)]['pc_sample_age_ms'])
    def test_full_vqf_stream_does_not_complete_pose_poll(self):
        v=self.a.vehicle
        self.a.pose_request_pending=True;self.a.pose_pending_seq=123
        raw=bytes([5,1,0,0])+bytes(8)+b'\0\x09'+bytes(230)
        with patch.object(self.a,'update_pose_view') as render:
            v.telemetry(time.perf_counter_ns()//1000,raw);render.assert_called_once_with(raw[12:])
        self.assertTrue(self.a.pose_request_pending);self.assertEqual(self.a.pose_pending_seq,123)
    def test_normal_calibration_is_not_transmitted(self):
        v=self.a.vehicle;v.session.status=p.decode_status(status());v.session.status_at=time.monotonic()
        self.assertIsNone(self.a.send_frame(0x10,b'\4\x50\1',('jy_action',)))
        self.assertTrue(self.a.serial_tx_queue.empty())

if __name__=='__main__':unittest.main()
