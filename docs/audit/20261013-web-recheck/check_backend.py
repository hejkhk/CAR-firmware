"""复查探针：分别记录已改善行为与仍存缺陷；全为模拟I/O，不连接真实设备。"""
import argparse,sys,pathlib,json,time,struct,tempfile,unittest,ast
from unittest.mock import patch
# 审计共享夹具仅提取真实分派函数，不改产品文件。
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'replay'))
from receive_path import serial_tick
p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--out',required=True);a=p.parse_args();source=pathlib.Path(a.source).resolve();sys.path.insert(0,str(source))
from bridge import server
from bridge.serial_transport import SerialTransport,Transaction,FrameParser,encode_frame
from bridge.controller_guard import ControllerGuard
from bridge.mock_device import MockDevice
from bridge.telemetry_recorder import TelemetryRecorder
import tornado.testing,tornado.websocket,tornado.httpclient
E=[]
def note(name,status,**d):E.append(dict(probe=name,status=status,**d))
class FakeSerial:
 is_open=True;in_waiting=1
 def __init__(self):self.writes=[]
 def write(self,b):self.writes.append(b);return len(b)
 def close(self):self.is_open=False

def transport():
 t=SerialTransport();t.ser=FakeSerial();t.running=True;t.token=1;return t

def tx(t,rx,cmd=0xc0,payload=b'\0\1',sub=1):
 calls=[];t.pending[7]=Transaction(0x40,7,0xc0,sub,lambda *x:calls.append(x),deadline=101.,created_perf_us=100000000,deadline_perf_us=101000000)
 t.rx_frames.put((1,rx,cmd,7,payload))
 with patch('bridge.serial_transport.time.perf_counter_ns',return_value=100500000000),patch('bridge.serial_transport.time.monotonic',return_value=100.5):frames=t.drain_frames()
 return calls,frames
class TransportReview(unittest.TestCase):
 def test_normal_timing_gates_fixed(self):
  for name,rx,err in [('late',101000001,'TIMEOUT_LATE'),('stale',100100000,'STALE_QUEUE'),('far_future',100600000,'FUTURE_TIMESTAMP'),('on_time',100490000,None)]:
   c,_=tx(transport(),rx);self.assertEqual(c[0][-1],err);note(name,'FIXED',error=c[0][-1])
 def test_short_sub_and_wrong_error_fixed(self):
  for name,cmd,payload in [('short_sub',0xc0,b'\0'),('wrong_error',0xff,b'\x10\5')]:
   t=transport(); c,_=tx(t,100490000,cmd,payload);self.assertEqual(c,[])
   self.assertIn(7,t.pending)  # 无效帧不得吞掉事务，后续正确帧必须仍能完成。
   pending_after_invalid=len(t.pending)
   t.rx_frames.put((1,100490001,0xc0,7,b'\0\1'))
   with patch('bridge.serial_transport.time.perf_counter_ns',return_value=100500000000),patch('bridge.serial_transport.time.monotonic',return_value=100.5):t.drain_frames()
   self.assertEqual(len(c),1);self.assertIsNone(c[0][-1]);self.assertNotIn(7,t.pending)
   note(name,'FIXED',callbacks_after_invalid=0,pending_after_invalid=pending_after_invalid,valid_reply_callbacks=len(c))
 def test_near_future_still_accepted(self):
  c,_=tx(transport(),100510000);self.assertIsNone(c[0][-1]);note('future_10ms','OPEN',callback_error=c[0][-1],future_us=10000)
 def test_error_reply_bypasses_time_gate(self):
  c,_=tx(transport(),101100000,0xff,b'\x40\5');self.assertEqual(c[0][-1],'DEVICE_ERROR_0x05');note('late_error_bypass','OPEN',error=c[0][-1],arrival_past_deadline_us=100000)
 def test_invalid_transactions_still_forwarded_raw(self):
  c,frames=tx(transport(),101100000);self.assertEqual(c[0][-1],'TIMEOUT_LATE');self.assertEqual(len(frames),1);note('late_raw_forward','OPEN',callback_error=c[0][-1],forwarded_raw_frames=len(frames))
 def test_sub_none_accepts_empty_body(self):
  c,_=tx(transport(),100490000,payload=b'',sub=None);self.assertIsNone(c[0][-1]);note('empty_body_no_sub','OPEN',callback_error=c[0][-1])
 def test_close_cancels_and_clears_fixed(self):
  t=transport();t.connection_epoch='OLD';c=[];t.pending[1]=Transaction(1,1,0x81,None,lambda *x:c.append(x),deadline=time.monotonic()+1);t.send_frame(b'old');t.rx_frames.put((1,1,1,1,b''));t.close()
  self.assertEqual((t.token,t.connection_epoch,t.tx_queue.qsize(),t.rx_frames.qsize(),c[0][-1]),(2,'',0,0,'DISCONNECTED'));note('close_cleanup','FIXED',token=t.token,callback_error=c[0][-1])
 def test_full_queue_no_orphan_fixed(self):
  t=transport()
  for _ in range(128):t.tx_queue.put(b'x')
  with self.assertRaises(RuntimeError):t.request(1,b'x',0x81,lambda *x:None)
  self.assertEqual(len(t.pending),0);note('queue_full','FIXED',pending=0)
 def test_partial_write_fixed(self):
  t=transport();t.send_frame(b'abcdef');old=t.ser;c=[]
  def wr(b):c.append(b);t.running=len(c)<3;return min(2,len(b))
  old.write=wr;t._tx_loop();self.assertEqual(c,[b'abcdef',b'cdef',b'ef']);self.assertEqual(t.total_tx_bytes,6);note('partial_write','FIXED',calls=[x.decode() for x in c],accounted=6)
 def test_old_tx_worker_cannot_write_new_serial_fixed(self):
  t=transport();old=t.ser;new=FakeSerial()
  def get(timeout):t.ser=new;t.running=False;return b'old-motion'
  t.tx_queue.get=get;t._tx_loop();self.assertEqual(new.writes,[]);note('old_tx_new_port','FIXED',new_port_writes=0,old_port_writes=len(old.writes))
 def test_rx_exception_still_connected(self):
  t=transport()
  def rd(_):raise OSError('AUDIT injected RX failure')
  t.ser.read=rd;t._rx_loop();self.assertTrue(t.is_open());note('rx_exception','OPEN',is_open=t.is_open())
 def test_stop_dequeued_frame_still_sent(self):
  t=transport();old=t.ser;motion=encode_frame(0x40,7,b'\x11'+bytes(16))
  def get(timeout):t.send_emergency_stop();t.running=False;return motion
  t.tx_queue.get=get;t._tx_loop();self.assertEqual(old.writes,[motion]);note('stop_inflight_queue_race','OPEN',sent_sub=FrameParser().feed(old.writes[0])[0][2][0],queued_stop_frames=t.tx_queue.qsize())
 def test_stop_pending_not_cancelled(self):
  t=transport();t.pending[7]=Transaction(0x40,7,0xc0,0x11,lambda *x:None,deadline=time.monotonic()+1);t.send_frame(b'old');t.send_emergency_stop();self.assertIn(7,t.pending);frames=[]
  while not t.tx_queue.empty():frames+=FrameParser().feed(t.tx_queue.get_nowait())
  self.assertEqual([p for c,s,p in frames],[b'\3\3',b'\3']);note('stop_queue','PARTIAL',queued_old_motion_removed=True,pending_old_motion=len(t.pending),payloads=[p.hex() for c,s,p in frames])
class ApiReview(tornado.testing.AsyncHTTPTestCase):
 def get_app(self):
  with patch.object(server,'get_local_ip',return_value='127.0.0.1'):self.state=server.AppState(True,'audit-token')
  self.tmp=tempfile.TemporaryDirectory();self.state.recorder.record_dir=self.tmp.name;self.sent=[];self.state.transport.open=lambda *x:(_ for _ in ()).throw(RuntimeError('REAL SERIAL FORBIDDEN'));return server.create_app(self.state)
 def tearDown(self):self.state.recorder.stop();self.tmp.cleanup();super().tearDown()
 def post(self,path,data,auth=True):
  h={'Content-Type':'application/json','Origin':'https://untrusted.invalid'}
  if auth:h['X-Session-Token']='audit-token'
  r=self.fetch(path,method='POST',headers=h,body=json.dumps(data));return r,json.loads(r.body) if r.code!=500 else r.body.decode()
 def op(self,kind,params=None,auth=True,**kw):return self.post('/api/v1/operation',dict(kind=kind,params=params or {},**kw),auth)
 def capture(self):
  self.state.demo_mode=False;self.state.transport.is_open=lambda:True;self.state.transport.send_frame=lambda b,**kw:self.sent.extend(FrameParser().feed(b));self.transport_stop_calls=[];self.state.transport.send_emergency_stop=lambda:self.transport_stop_calls.append('STOP')
 def holder(self):return self.state.guard.acquire_controller('A','local',True)['lease_id']
 def test_four_500_branches_fixed(self):
  self.capture();lease=self.holder()
  for kind,params in [('sync_time',{}),('subscribe_telemetry',{}),('chassis_drive',{'vx':1}),('enable_wheels',{'enabled':True})]:
   r,_=self.op(kind,params,client_id='A',lease_id=lease);self.assertEqual(r.code,200);note('http_'+kind,'FIXED',http=r.code)
 def test_wire_required_fields_fixed(self):
  self.capture()
  for kind,params,expected in [('jy_action',{'action_id':7},'045007'),('jy_read_reg',{'reg':52},'02503401'),('motor_cmd',{'node':1,'function':32},'0405c50120e65c')]:
   r,_=self.op(kind,params);self.assertEqual(r.code,200);self.assertEqual(self.sent[-1][2].hex(),expected);note('wire_'+kind,'FIXED',hex=expected)
 def test_no_auth_mutations_rejected_fixed(self):
  self.capture()
  for kind in ['set_mode','motor_cmd']:
   r,_=self.op(kind,auth=False);self.assertEqual(r.code,401);note('auth_'+kind,'FIXED',http=r.code)
  r,_=self.post('/api/v1/connect',{'port':'DEMO'},False);self.assertEqual(r.code,401)
 def test_receipt_anchor_fixed(self):
  events=[];self.state.broadcast_event=lambda *x:events.append(x);t=transport();self.state.transport=t
  encoded=encode_frame(0xa0,7,b'\0\4'+bytes(24))
  def read(_):t.running=False;return encoded
  t.ser.read=read
  with patch.object(server.time,'perf_counter_ns',return_value=5000000000):t._rx_loop()
  queued=list(t.rx_frames.queue);self.assertEqual(len(queued),1);actual_input=queued[0][1];self.assertEqual(actual_input,5000000);t.running=True
  with patch.object(server.time,'perf_counter_ns',return_value=5500000000):serial_tick(source,self.state)()
  out=events[0][1]['rx_us'];self.assertEqual(out,str(actual_input));note('read_anchor','FIXED',queued_rx_us=actual_input,rx_us=out,path='actual _rx_loop→drain_frames→extracted main.serial_tick→on_device_frame')
 def test_offline_503_fixed(self):
  self.state.demo_mode=False;r,_=self.op('query_rtos_status');self.assertEqual(r.code,503);note('offline','FIXED',http=503)
 def test_invalid_lease_still_drives(self):
  self.holder();r,_=self.op('chassis_drive',{'vx':1},client_id='A',lease_id='WRONG');self.assertEqual(r.code,200);self.assertEqual(self.state.mock.motion_vx,1);self.assertFalse(self.state.guard.motion_active);note('invalid_lease','OPEN',http=200,demo_vx=1,motion_watchdog=False)
 def test_expired_holder_still_drives(self):
  lease=self.holder();self.state.guard.last_heartbeat_at-=1;r,_=self.op('chassis_drive',{'vx':1},client_id='A',lease_id=lease);self.assertEqual(r.code,200);self.assertFalse(self.state.guard.motion_active);note('expired_lease','OPEN',http=200,demo_vx=self.state.mock.motion_vx)
 def test_motor_motion_no_holder_gate(self):
  self.capture();r,_=self.op('motor_cmd',{'node':1,'function':0xf6,'data_hex':'000064006400'});self.assertEqual(r.code,200);self.assertFalse(self.state.guard.get_status()['has_controller']);note('raw_motor_no_holder','OPEN',http=200,frame=self.sent[-1][2].hex(),holder=False)
 def test_fixed_seq_and_no_transaction(self):
  self.capture()
  for act in [1,7]:self.op('jy_action',{'action_id':act})
  self.assertEqual([s for c,s,p in self.sent],[5,5]);self.assertEqual(len(self.state.transport.pending),0);note('fixed_seq','OPEN',seqs=[5,5],pending=0)
 def test_bad_epoch_token_and_no_ack(self):
  self.capture();lease=self.holder();requests=[];callbacks=[];original_request=self.state.transport.request
  def request_spy(*args,**kwargs):
   requests.append((args[0],args[1].hex()));original_callback=kwargs.get('callback',args[3] if len(args)>3 else None)
   def callback(*x):callbacks.append(x);return original_callback(*x)
   if 'callback' in kwargs:kwargs['callback']=callback
   else:args=(*args[:3],callback,*args[4:])
   return original_request(*args,**kwargs)
  with patch.object(self.state.transport,'request',side_effect=request_spy):r,_=self.op('chassis_drive',{'vx':1},client_id='A',lease_id=lease)
  epoch,token=struct.unpack_from('<II',self.sent[-1][2],1);self.assertEqual((epoch,token),(1,100));self.assertEqual(r.code,200)
  pending_before_reply=list(self.state.transport.pending);self.assertEqual(requests,[]);self.assertEqual(pending_before_reply,[])
  reply_seq=self.sent[-1][1];self.state.transport.rx_frames.put((self.state.transport.token,time.perf_counter_ns()//1000,0xc0,reply_seq,b'\0\x11'))
  forwarded=self.state.transport.drain_frames();self.assertEqual(len(forwarded),1);self.assertEqual(callbacks,[])
  note('wrong_device_identity','OPEN',epoch=epoch,token=token,known_demo_epoch=self.state.mock.epoch,known_demo_token=self.state.mock.token,
       http_success=r.code==200,request_calls=len(requests),pending_before_reply=pending_before_reply,
       injected_reply_seq=reply_seq,forwarded_reply_count=len(forwarded),transaction_callback_count=len(callbacks),
       transaction_ack_completed=any(x[-1] is None for x in callbacks))
 def test_demo_switch_retains_holder_and_motion(self):
  self.capture();lease=self.holder();self.state.guard.start_motion_lease('A',lease,10)
  with patch.object(self.state,'on_emergency_stop',wraps=self.state.on_emergency_stop) as app_stop:r,_=self.post('/api/v1/connect',{'port':'DEMO'})
  self.assertEqual(r.code,200);self.assertTrue(self.state.guard.motion_active);self.assertEqual(app_stop.call_count,0);self.assertEqual(self.transport_stop_calls,[])
  note('demo_switch','OPEN',active_motion=self.state.guard.motion_active,application_stop_calls=app_stop.call_count,transport_stop_calls=len(self.transport_stop_calls))
 def test_invalid_input_500(self):
  r,_=self.op('motor_cmd',{'data_hex':'NOTHEX'});self.assertEqual(r.code,500);note('invalid_hex','OPEN',http=500)
 def test_record_auth_missing(self):
  r,_=self.post('/api/v1/record/start',{},False);self.assertEqual(r.code,200)
  stopped,_=self.post('/api/v1/record/stop',{},False);self.assertEqual(stopped.code,200)
  note('record_no_auth','OPEN',start_http=r.code,stop_http=stopped.code)
 @tornado.testing.gen_test
 async def test_ws_auth_and_origin_fixed_but_lease_broadcast(self):
  url=self.get_url('/api/v1/ws').replace('http:','ws:')
  try:foreign=await tornado.websocket.websocket_connect(tornado.httpclient.HTTPRequest(url,headers={'Origin':'https://untrusted.invalid'}))
  except tornado.httpclient.HTTPClientError as e:foreign_status=e.code;self.assertEqual(foreign_status,403)
  else:
   foreign.close()
   self.fail('foreign-origin WebSocket unexpectedly connected')
  ws=await tornado.websocket.websocket_connect(url);self.assertIsNone(await ws.read_message());ws.close()
  note('ws_lan_rejection','FIXED',foreign_origin_http=foreign_status,no_token_closed=True)
  ws=await tornado.websocket.websocket_connect(url+'?token=audit-token');await ws.read_message();lease=self.holder();event=json.loads(await ws.read_message());self.assertEqual(event['data']['lease_id'],lease);ws.close();note('ws_lease_public','OPEN',lease_disclosed=True)
 @tornado.testing.gen_test
 async def test_browser_heartbeat_no_device_heartbeat(self):
  self.capture();lease=self.holder();ws=await tornado.websocket.websocket_connect(self.get_url('/api/v1/ws?token=audit-token').replace('http:','ws:'));await ws.read_message();ws.write_message(json.dumps(dict(kind='heartbeat',client_id='A',lease_id=lease,counter=1)));ack=json.loads(await ws.read_message());ws.close();self.assertTrue(ack['lease_valid']);self.assertEqual(self.sent,[]);note('no_device_heartbeat','OPEN',browser_ack=True,serial_frames=0)
class GuardAndMockReview(unittest.TestCase):
 def test_heartbeat_replay_expiration_takeover_fixed(self):
  stops=[];g=ControllerGuard(lambda:stops.append(1),lambda *x:None)
  with patch('bridge.controller_guard.time.monotonic',return_value=100):lease=g.acquire_controller('A','local',True)['lease_id'];self.assertTrue(g.record_heartbeat('A',lease,5));self.assertFalse(g.record_heartbeat('A',lease,5));g.start_motion_lease('A',lease,10)
  with patch('bridge.controller_guard.time.monotonic',return_value=101):self.assertFalse(g.record_heartbeat('A',lease,6));g.acquire_controller('B','local',True)
  self.assertEqual(len(stops),1);note('guard_replay_takeover','FIXED',stop_calls=1)
 def test_mock_shapes_and_topics(self):
  f=[];m=MockDevice(lambda *x:f.append(x));m.process_incoming_frame(0x10,1,b'\2\x50\x36\1');self.assertEqual(len(f[-1][2]),7);self.assertEqual(struct.unpack_from('<h',f[-1][2],5)[0],2048);m.process_incoming_frame(0x30,1,bytes.fromhex('04 05 c5 04 24 ed 5c'));self.assertEqual(f[-1][2][3:5],b'\1\x24');note('mock_jy_motor','PARTIAL',gravity_g=1,request_node=4,reply_node=1,function=36)
  f.clear();m.tick_telemetry();self.assertEqual([p[0] for c,s,p in f],[1,2,3]);note('mock_topics','PARTIAL',topics=[1,2,3],missing=[4,5,6])
 def test_record_disk_failure_fixed_and_u64_preserved(self):
  with tempfile.TemporaryDirectory() as tmp:
   r=TelemetryRecorder(tmp);name=r.start();r.offer('AUDIT',9007199254740993,b'\1\1\0\0');d=r.stop();rows=[json.loads(x) for x in pathlib.Path(name).read_text().splitlines()];self.assertEqual(rows[1]['pc_rx_us'],'9007199254740993');self.assertEqual(d['frames_written'],1)
   r=TelemetryRecorder(tmp);r.current_file_path=str(pathlib.Path(tmp)/'missing/file');r.is_recording=True;r._writer_loop();self.assertFalse(r.is_recording);self.assertTrue(r.record_error);note('recorder_disk','FIXED',recording=False,u64='9007199254740993')
 def test_python_sources_parse(self):
  for f in source.rglob('*.py'):ast.parse(f.read_text('utf-8-sig'));note('parse_'+f.name,'CHECKED')
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]));pathlib.Path(a.out).write_text(json.dumps(dict(meaning='observations include FIXED and OPEN; not product acceptance',tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),evidence=E),ensure_ascii=False,indent=2),'utf8');print('RECHECK_TESTS',result.testsRun,'PROBE_FAILURES',len(result.failures)+len(result.errors),'NO_REAL_SERIAL');sys.exit(not result.wasSuccessful())
