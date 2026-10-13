"""在内存变异候选，验证审计测试能检出回退；不写候选源码、不打开串口。"""
import argparse,json,sys,runpy,pathlib,tempfile,unittest,struct,time
from unittest.mock import patch
p=argparse.ArgumentParser();p.add_argument('--script',required=True);p.add_argument('--source',required=True);p.add_argument('--out',required=True);p.add_argument('--expect',choices=['caught','missed'],default='caught');a=p.parse_args();out=pathlib.Path(a.out);out.parent.mkdir(parents=True,exist_ok=True);tmp=out.parent/'temp';tmp.mkdir(exist_ok=True);tempfile.tempdir=str(tmp)
sys.argv=[a.script,'--source',a.source,'--out',str(out.parent/'unused.json')];m=runpy.run_path(a.script,run_name='audit_module');server=m['server'];T=m['SerialTransport'];rows=[]
def ack(handler):
 data=json.loads(handler.request.body or b'{}')
 if data.get('kind')=='chassis_drive':handler.state.transport.request(0x40,b'\x11'+bytes(16),0xc0,lambda *x:None,sub=0x11)
 original_post(handler)
def secure_record(handler):
 if handler.require_auth():original_record(handler)
def lost(t,*x,**kw):
 value=original_drain(t,*x,**kw);t.pending.pop(7,None);return value
def stop(handler):handler.state.transport.send_emergency_stop();original_connect(handler)
original_post=server.OperationHandler.post;original_record=server.RecordStopHandler.post;original_drain=T.drain_frames;original_connect=server.ConnectHandler.post
original_read=pathlib.Path.read_text
def drop_anchor(path,*args,**kwargs):
 text=original_read(path,*args,**kwargs)
 if path.name=='server.py' and path.parent.name=='bridge':text=text.replace('state.on_device_frame(cmd, seq, payload, rx_us=rx_us)','state.on_device_frame(cmd, seq, payload)')
 return text
spec=[('foreign_origin','ApiReview','test_ws_auth_and_origin_fixed_but_lease_broadcast',patch.object(server.TelemetryWebSocketHandler,'check_origin',return_value=True)),('transaction_registered','ApiReview','test_bad_epoch_token_and_no_ack',patch.object(server.OperationHandler,'post',ack)),('record_stop_secured','ApiReview','test_record_auth_missing',patch.object(server.RecordStopHandler,'post',secure_record)),('pending_deleted','TransportReview','test_short_sub_and_wrong_error_fixed',patch.object(T,'drain_frames',lost)),('transport_stop_called','ApiReview','test_demo_switch_retains_holder_and_motion',patch.object(server.ConnectHandler,'post',stop))]
if a.expect=='caught':spec.append(('receive_anchor_dropped','ApiReview','test_receipt_anchor_fixed',patch.object(pathlib.Path,'read_text',drop_anchor)))
for name,cls,method,change in spec:
 result=unittest.TestResult()
 with change:m[cls](method).run(result)
 rows.append(dict(mutation=name,tests=result.testsRun,detected=not result.wasSuccessful(),failures=[detail for _,detail in result.failures],errors=[detail for _,detail in result.errors]));print(name,'DETECTED' if not result.wasSuccessful() else 'MISSED')
out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')
print('MUTATIONS',len(rows),'DETECTED',sum(x['detected'] for x in rows))

expected=a.expect=='caught'
if any(x['detected']!=expected or x['errors'] for x in rows):sys.exit(1)
