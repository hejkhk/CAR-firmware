"""只读审计反例：通过表示旧缺陷被复现，不表示产品合格。禁止打开真实串口。"""
import argparse
import ast
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
# 使用交付原件中的完整RX→drain→serial_tick→广播逻辑。
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'replay'))
from receive_path import serial_tick

parser = argparse.ArgumentParser()
parser.add_argument('--source', required=True)
parser.add_argument('--pc', required=True)
parser.add_argument('--out', required=True)
args = parser.parse_args()
source = Path(args.source).resolve()
sys.path.insert(0, str(source))
sys.path.insert(0, str(Path(args.pc).resolve()))
import tornado.testing
import tornado.httpclient
import tornado.websocket
from bridge import server
from bridge.serial_transport import SerialTransport, Transaction, FrameParser, encode_frame
from bridge.controller_guard import ControllerGuard
from bridge.mock_device import MockDevice
# 原件server有历史PC绝对路径；审计必须重新优先绑定当前checkout的PC。
sys.path.insert(0, str(Path(args.pc).resolve()))
from vehicle_protocol import decode_telemetry

EVIDENCE = []
def observed(name, **fields):
    EVIDENCE.append(dict(probe=name, **fields))

class FakeSerial:
    is_open = True
    in_waiting = 1
    def __init__(self): self.writes = []
    def close(self): self.is_open = False
    def write(self, data): self.writes.append(data); return len(data)

def transport():
    t = SerialTransport(); t.ser = FakeSerial(); t.running = True; t.token = 1
    return t

class TransportAudit(unittest.TestCase):
    def test_late_stale_future_and_short_replies_are_accepted(self):
        for label, age, deadline_age, payload in [
            ('late', 0, .1, b'\0\1'), ('stale', .5, .1, b'\0\1'),
            ('future', -.1, -.2, b'\0\1'), ('short', 0, -.2, b'\0')]:
            with self.subTest(label=label):
                t = transport(); calls = []
                t.pending[7] = Transaction(0x40,7,0xC0,1,lambda *a: calls.append(a),time.monotonic()-deadline_age,b'\1')
                rx = time.perf_counter_ns()//1000-int(age*1000000)
                t.rx_frames.put((1,rx,0xC0,7,payload)); t.drain_frames()
                self.assertEqual(len(calls),1); self.assertIsNone(calls[0][-1])
                observed(label+'_reply', callback_error=calls[0][-1], payload=payload.hex(), age_seconds=age, deadline_age_seconds=deadline_age)

    def test_wrong_target_error_satisfies_transaction(self):
        t=transport(); calls=[]
        t.pending[7]=Transaction(0x40,7,0xC0,None,lambda *a:calls.append(a),time.monotonic()+1,b'\1')
        t.rx_frames.put((1,time.perf_counter_ns()//1000,0xFF,7,b'\x10\xEE'))
        t.drain_frames(); self.assertIsNone(calls[0][-1])
        observed('wrong_target_error', payload=calls[0][-2].hex(), callback_error=calls[0][-1])

    def test_stop_keeps_old_motion_and_motor_stop_is_short(self):
        t=transport(); motion=encode_frame(0x40,4,b'\x11'+bytes(16))
        t.send_frame(motion); t.send_emergency_stop()
        frames=[]
        while not t.tx_queue.empty(): frames += FrameParser().feed(t.tx_queue.get_nowait())
        self.assertEqual([x[0] for x in frames],[0x30,0x40,0x40])
        self.assertEqual(frames[0][2],b'\3'); self.assertEqual(frames[-1][2][0],0x11)
        observed('stop_queue', commands=[{'cmd':c,'seq':s,'payload':p.hex()} for c,s,p in frames])

    def test_close_leaves_tx_rx_and_epoch(self):
        t=transport(); t.connection_epoch='OLD'; t.send_frame(b'old-motion')
        t.rx_frames.put((1,1,1,1,b'')); token=t.token; t.close()
        self.assertEqual(t.tx_queue.qsize(),1); self.assertEqual(t.rx_frames.qsize(),1)
        self.assertEqual(t.token,token); self.assertEqual(t.connection_epoch,'OLD')
        observed('close_queues', tx=t.tx_queue.qsize(),rx=t.rx_frames.qsize(),token=t.token,epoch=t.connection_epoch)

    def test_old_read_can_be_tagged_with_new_connection_token(self):
        t=transport(); old=t.ser
        def read(_):
            t.ser=FakeSerial(); t.token=2; t.running=False
            return encode_frame(0xC0,7,b'\0\1')
        old.read=read; t._rx_loop()
        frames=t.drain_frames(); self.assertEqual(frames[0][0],2)
        observed('old_read_new_token', accepted_token=frames[0][0], original_token=1)

    def test_old_tx_worker_can_write_old_frame_into_new_serial(self):
        t=transport(); new=FakeSerial(); frame=encode_frame(0x40,7,b'\x11'+bytes(16))
        def get(timeout): t.ser=new; t.running=False; return frame
        t.tx_queue.get=get; t._tx_loop(); self.assertEqual(new.writes,[frame])
        observed('old_worker_new_serial', new_serial_writes=len(new.writes),old_motion_sent=True)

    def test_tx_failure_and_partial_write_not_invalidated(self):
        t=transport(); t.send_frame(b'abcdef')
        def write(_): raise OSError('AUDIT injected unplug')
        t.ser.write=write; t._tx_loop(); self.assertTrue(t.is_open())
        observed('io_error', is_open_after_worker_exit=t.is_open())
        t=transport(); t.send_frame(b'abcdef')
        def partial(data): t.running=False; return 2
        t.ser.write=partial; t._tx_loop(); self.assertEqual(t.total_tx_bytes,6)
        observed('partial_write', bytes_returned=2,bytes_accounted=t.total_tx_bytes)

    def test_tx_full_leaves_orphan_pending(self):
        t=transport()
        for _ in range(128): t.tx_queue.put(b'x')
        with self.assertRaises(RuntimeError): t.request(0x40,b'\1',0xC0,lambda *a:None)
        self.assertEqual(len(t.pending),1)
        observed('tx_full_orphan', pending_count=len(t.pending))

class GuardAudit(unittest.TestCase):
    def setUp(self):
        self.stops=[]; self.events=[]
        self.g=ControllerGuard(lambda:self.stops.append('STOP'), lambda *a:self.events.append(a))
    def test_expired_replayed_heartbeat_revives_holder(self):
        with patch('bridge.controller_guard.time.monotonic',return_value=100.):
            r=self.g.acquire_controller('A','local',True); self.g.record_heartbeat('A',r['lease_id'],5)
        with patch('bridge.controller_guard.time.monotonic',return_value=101.):
            self.assertTrue(self.g.record_heartbeat('A',r['lease_id'],5)); self.g.tick_watchdog()
        self.assertEqual(self.g.current_controller_id,'A'); self.assertEqual(self.stops,[])
        observed('replay_after_expiry', holder=self.g.current_controller_id,stop_calls=len(self.stops),counter=self.g.last_counter)
    def test_reacquire_and_expired_takeover_forget_motion_without_stop(self):
        for target,now in [('A',100.1),('B',101.)]:
            self.setUp()
            with patch('bridge.controller_guard.time.monotonic',return_value=100.):
                r=self.g.acquire_controller('A','local',True); self.g.start_motion_lease('A',r['lease_id'],10)
            with patch('bridge.controller_guard.time.monotonic',return_value=now):
                self.g.acquire_controller(target,'other',True); self.g.tick_watchdog()
            self.assertFalse(self.g.motion_active); self.assertEqual(self.stops,[])
            observed('takeover_'+target,motion_active=self.g.motion_active,stop_calls=0)

class BackendApiAudit(tornado.testing.AsyncHTTPTestCase):
    def get_app(self):
        with patch.object(server,'get_local_ip',return_value='127.0.0.1'):
            self.state=server.AppState(True,'audit-only-token')
        self.tmp=tempfile.TemporaryDirectory()
        self.state.recorder.record_dir=self.tmp.name
        # 所有I/O都被替代；无论请求体写什么端口，本审计都不允许打开设备。
        self.sent=[]
        self.state.transport.open=lambda *a: (_ for _ in ()).throw(RuntimeError('REAL SERIAL FORBIDDEN IN AUDIT'))
        return server.create_app(self.state)
    def tearDown(self):
        self.state.recorder.stop(); self.tmp.cleanup(); super().tearDown()
    def post(self,path,data):
        r=self.fetch(path,method='POST',headers={'Content-Type':'application/json','Origin':'https://untrusted.invalid'},body=json.dumps(data))
        return r, json.loads(r.body) if r.code!=500 else r.body.decode()
    def op(self,kind,params=None,**extra):
        return self.post('/api/v1/operation',dict(kind=kind,params=params or {},**extra))
    def capture(self):
        self.state.demo_mode=False
        self.state.transport.is_open=lambda:True
        self.state.transport.send_frame=lambda frame,**kw:self.sent.extend(FrameParser().feed(frame))
        self.state.transport.send_emergency_stop=lambda:None
    def test_struct_missing_four_operation_branches(self):
        self.capture(); self.state.guard.acquire_controller('A','local',True)
        for kind,params in [('sync_time',{}),('subscribe_telemetry',{}),('chassis_drive',{'vx':1}),('enable_wheels',{'enabled':True})]:
            r,_=self.op(kind,params,client_id='A',lease_id=self.state.guard.lease_id)
            self.assertEqual(r.code,500); observed('http_'+kind,status=r.code,cause='NameError: struct is not defined')
        self.assertEqual(self.sent,[])
    def test_lan_no_token_can_mutate_motor_mode_and_connection(self):
        self.capture()
        r,b=self.op('motor_cmd',{'function':0xF0,'data_hex':'000064006400'})
        self.assertEqual(r.code,200); self.assertFalse(self.state.guard.get_status()['has_controller'])
        observed('unauthenticated_motor',status=r.code,controller=False,frame=self.sent[-1][2].hex(),cors=r.headers.get('Access-Control-Allow-Origin'))
        r,_=self.op('set_mode',{'mode':1}); self.assertEqual(r.code,200)
        r,_=self.post('/api/v1/connect',{'port':'DEMO'}); self.assertEqual(r.code,200)
        observed('unauthenticated_mode_demo',status=r.code,demo_mode=self.state.demo_mode)
    def test_invalid_lease_still_starts_demo_motion(self):
        self.state.guard.acquire_controller('A','local',True)
        r,_=self.op('chassis_drive',{'vx':1,'duration':10},client_id='A',lease_id='WRONG')
        self.assertEqual(r.code,200); self.assertEqual(self.state.mock.motion_vx,1.)
        self.assertFalse(self.state.guard.motion_active)
        observed('invalid_lease_motion',status=r.code,vx=self.state.mock.motion_vx,motion_watchdog_active=self.state.guard.motion_active)
    def test_offline_real_silently_dispatches_to_mock(self):
        self.state.demo_mode=False; frames=[]; self.state.broadcast_event=lambda *a:frames.append(a)
        r,_=self.op('query_rtos_status'); self.assertEqual(r.code,200)
        raw=[data for kind,data in frames if kind=='raw_frame']
        self.assertEqual(raw[0]['cmd'],0xC0)
        observed('offline_fallback',demo_mode=False,status=r.code,virtual_response_cmd=raw[0]['cmd'])
    def test_jy_motor_payloads_missing_required_fields(self):
        self.capture()
        for kind,params,expected in [('jy_action',{'action_id':7},'045007'),('jy_read_reg',{'reg':0x34,'count':1},'02503401'),('motor_cmd',{'node':1,'function':0x20},'0405c50120e65c')]:
            r,_=self.op(kind,params); self.assertEqual(r.code,200)
            actual=self.sent[-1][2].hex(); self.assertNotEqual(actual,expected)
            observed('wire_'+kind,actual=actual,expected=expected)
    def test_same_kind_fixed_seq_and_no_pending(self):
        self.capture(); self.op('jy_action',{'action_id':1}); self.op('jy_action',{'action_id':7})
        self.assertEqual([s for c,s,p in self.sent],[5,5]); self.assertEqual(len(self.state.transport.pending),0)
        observed('fixed_seq_no_job',seqs=[s for c,s,p in self.sent],pending=0)
    def test_dispatch_replaces_receipt_anchor(self):
        frames=[]; self.state.broadcast_event=lambda *a:frames.append(a)
        t=transport(); self.state.transport=t
        encoded=encode_frame(0xA0,7,b'\0\4'+bytes(24))
        def read(_): t.running=False; return encoded
        t.ser.read=read
        with patch.object(server.time,'perf_counter_ns',return_value=5000000000): t._rx_loop()
        queued=list(t.rx_frames.queue); self.assertEqual(len(queued),1)
        actual_input_us=queued[0][1]; self.assertEqual(actual_input_us,5000000)
        t.running=True
        with patch.object(server.time,'perf_counter_ns',return_value=5500000000): serial_tick(source,self.state)()
        out=frames[0][1]['rx_us']; self.assertEqual(out,'5500000')
        observed('replaced_t3', serial_read_us=str(actual_input_us), queued_rx_us=queued[0][1], dispatch_us=out,
                 added_queue_delay_us=int(out)-actual_input_us, path='actual _rx_loop→drain_frames→extracted main.serial_tick→on_device_frame')
    def test_lan_acquire_auth_rejected_but_lease_public(self):
        r,_=self.post('/api/v1/controller/acquire',{'client_id':'A'}); self.assertEqual(r.code,403)
        res=self.state.guard.acquire_controller('A','local',True)
        r=self.fetch('/api/v1/system/info'); data=json.loads(r.body)
        self.assertEqual(data['controller']['lease_id'],res['lease_id'])
        observed('lease_leak',info_status=r.code,acquire_without_token_status=403,lease_disclosed=True)
    @tornado.testing.gen_test
    async def test_websocket_without_token_accepts_untrusted_origin(self):
        req=tornado.httpclient.HTTPRequest(self.get_url('/api/v1/ws').replace('http:','ws:'),headers={'Origin':'https://untrusted.invalid'})
        ws=await tornado.websocket.websocket_connect(req)
        data=json.loads(await ws.read_message()); self.assertEqual(data['kind'],'snapshot')
        ws.close(); observed('ws_origin_auth',connected=True,token_supplied=False,origin='https://untrusted.invalid')
    def test_invalid_input_unhandled_500(self):
        r,_=self.op('motor_cmd',{'data_hex':'NOTHEX'}); self.assertEqual(r.code,500)
        observed('invalid_motor_hex',status=r.code)
    def test_runtime_struct_injection_exposes_wrong_device_epoch_token(self):
        import struct
        self.capture(); self.state.guard.acquire_controller('A','local',True)
        # 只在内存补依赖，以越过第一个异常检查后续协议；候选文件完全不变。
        with patch.object(server,'struct',struct,create=True):
            for _ in range(2):
                r,_=self.op('chassis_drive',{'vx':1},client_id='A',lease_id=self.state.guard.lease_id)
                self.assertEqual(r.code,200)
        epoch,token=struct.unpack_from('<II',self.sent[-1][2],1)
        self.assertEqual((epoch,token),(1,100))
        observed('after_in_memory_import_only',sent_epoch=epoch,sent_token=token,known_mock_device_epoch=101,known_mock_device_token=1000,seqs=[s for c,s,p in self.sent],production_file_modified=False)
    @tornado.testing.gen_test
    async def test_browser_heartbeat_does_not_send_f407_heartbeat(self):
        self.capture(); result=self.state.guard.acquire_controller('A','local',True)
        ws=await tornado.websocket.websocket_connect(self.get_url('/api/v1/ws').replace('http:','ws:'))
        await ws.read_message()
        ws.write_message(json.dumps(dict(kind='heartbeat',client_id='A',lease_id=result['lease_id'],counter=1)))
        ack=json.loads(await ws.read_message());ws.close()
        self.assertTrue(ack['lease_valid']);self.assertEqual(self.sent,[])
        observed('browser_vs_device_heartbeat',browser_lease_valid=True,serial_heartbeat_frames=0)

class SourceAndMockAudit(unittest.TestCase):
    def test_all_python_sources_parse(self):
        files=sorted(source.rglob('*.py'))
        for file in files: ast.parse(file.read_text(encoding='utf8'),filename=str(file))
        self.assertEqual(Path(decode_telemetry.__code__.co_filename).resolve().parent,Path(args.pc).resolve())
        observed('python_syntax',files=len(files),result='OK',production_pc_source=decode_telemetry.__code__.co_filename)
    def test_mock_jy_reply_missing_address_and_gravity_unit_wrong(self):
        import struct
        frames=[]; d=MockDevice(lambda *a:frames.append(a))
        d.process_incoming_frame(0x10,6,b'\x02\x36\1')
        payload=frames[0][2]; self.assertEqual(len(payload),6)
        gravity=struct.unpack_from('<h',payload,4)[0]*16/32768
        self.assertAlmostEqual(gravity,9.8,places=3)
        observed('mock_jy_shape_gravity',actual_len=len(payload),expected_len=7,decoded_az_g=gravity,expected_stationary_g=1.)
    def test_mock_correct_motor_request_misparsed_and_arm_raw_wrong_shape(self):
        frames=[]; d=MockDevice(lambda *a:frames.append(a))
        d.process_incoming_frame(0x30,1,bytes.fromhex('04 05 C5 04 24 ED 5C'))
        raw=frames[-1][2][2:];self.assertEqual((raw[1],raw[2]),(1,4))
        d.process_incoming_frame(0x40,1,b'\x26')
        self.assertEqual(len(frames[-1][2]),28)
        observed('mock_wire_shapes',motor_request_node=4,motor_request_fn=36,reply_node=raw[1],reply_fn=raw[2],arm_raw_actual_len=28,arm_raw_expected_len=22)
    def test_mock_only_emits_two_telemetry_topics(self):
        frames=[]; MockDevice(lambda *a:frames.append(a)).tick_telemetry()
        self.assertEqual([p[0] for c,s,p in frames],[1,3])
        for c,s,p in frames: decode_telemetry(p)
        observed('mock_topics',actual=[p[0] for c,s,p in frames],claimed=[1,2,3,4,5,6])
    def test_recorder_positive_and_disk_error_stays_recording(self):
        from bridge.telemetry_recorder import TelemetryRecorder
        with tempfile.TemporaryDirectory() as tmp:
            r=TelemetryRecorder(tmp); path=r.start(); r.offer('AUDIT',9007199254740993,b'\1\1\0\0'); result=r.stop()
            rows=[json.loads(line) for line in Path(path).read_text().splitlines()]
            self.assertEqual(result['frames_written'],1);self.assertEqual(rows[1]['pc_rx_us'],'9007199254740993')
            observed('record_positive',frames=1,rx_us=rows[1]['pc_rx_us'],schema=rows[0]['schema'])
            # open(w)将必然失败：测试目标是目录，不是设备或用户已有文件。
            bad=Path(tmp)/'blocked';bad.mkdir();r=TelemetryRecorder(tmp)
            with patch('bridge.telemetry_recorder.os.path.exists',return_value=False): r.start('blocked')
            r.writer_thread.join(timeout=1)
            self.assertTrue(r.record_error);self.assertTrue(r.is_recording);self.assertFalse(r.writer_thread.is_alive())
            observed('record_write_error',is_recording=r.is_recording,writer_alive=False,error=r.record_error)
            r.stop()

if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    Path(args.out).write_text(json.dumps({'meaning':'PASS means defect signature reproduced, NOT product acceptance','tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'evidence':EVIDENCE},ensure_ascii=False,indent=2),encoding='utf8')
    print('AUDIT_PROBES',result.testsRun,'REPRODUCTION_FAILURES',len(result.failures)+len(result.errors),'NO_REAL_SERIAL')
    sys.exit(not result.wasSuccessful())
