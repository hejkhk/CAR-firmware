"""Instrument the real Tk App on a real serial port; read-only allowlist."""
from pathlib import Path
import argparse,sys,time,json,struct,statistics,traceback,cProfile,pstats,io
p=argparse.ArgumentParser();p.add_argument('--port',default='COM8');p.add_argument('--pc',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=float,default=35);a=p.parse_args();sys.path.insert(0,str(a.pc.resolve()))
import pc_vqf_module as m
from vehicle_ui import VehicleUI
record=dict(port=a.port,pc=str(a.pc.resolve()),seconds=a.seconds,pose=[],rx=[],heartbeat=[],callbacks={},errors=[],requests=[],not_a_photon_or_absolute_accuracy_measurement=True)
m.messagebox.showerror=lambda *args,**kw:record['errors'].append(repr(args))
m.messagebox.showwarning=lambda *args,**kw:record['errors'].append(repr(args))
allowed={1:None,0x20:{1,4},0x21:{1,2,3,4},0x40:{1,0x24,0x27}}
original_send=m.App.send_frame
def send(self,cmd,payload,context=None):
 if cmd not in allowed or allowed[cmd] is not None and (not payload or payload[0] not in allowed[cmd]):raise RuntimeError('bench forbids state-changing command '+str((cmd,payload.hex())))
 record['requests'].append((time.perf_counter_ns()//1000,cmd,payload.hex()))
 return original_send(self,cmd,payload,context)
m.App.send_frame=send
orig_handle=m.App.handle
def handle(self,cmd,seq,payload,rx_pc_us=None):
 if rx_pc_us is not None:record['rx'].append(dict(cmd=cmd,queue_us=time.perf_counter_ns()//1000-rx_pc_us))
 return orig_handle(self,cmd,seq,payload,rx_pc_us)
m.App.handle=handle
orig_update=m.App.update_f407_pose_view
def update(self,p,*args,**kw):
 start=time.perf_counter_ns()//1000;orig_update(self,p,*args,**kw);end=time.perf_counter_ns()//1000
 f407=kw.get('f407_sample_time_us',args[5] if len(args)>5 else None)
 record['pose'].append(dict(pc_us=end,draw_us=end-start,age_arg_us=args[2],sample=struct.unpack_from('<I',p,8)[0],mapped_age_us=end-(f407-self.f407_minus_pc_us) if f407 and self.f407_pc_sync_valid else None))
m.App.update_f407_pose_view=update
for cls,name in [(m.App,'poll'),(m.App,'f407_tick'),(m.App,'refresh_f407_system_text'),(m.PoseCanvas,'redraw'),(VehicleUI,'tick')]:
 orig=getattr(cls,name);key=cls.__name__+'.'+name
 def wrap(orig=orig,key=key):
  def call(self,*args,**kw):
   start=time.perf_counter_ns()
   try:return orig(self,*args,**kw)
   finally:record['callbacks'].setdefault(key,[]).append((time.perf_counter_ns()-start)/1000)
  return call
 setattr(cls,name,wrap())
app=m.App();app.geometry('1768x1250');app.title('CAR latency comparison - read-only')
app.report_callback_exception=lambda *e:record['errors'].append(''.join(traceback.format_exception(*e)))
app.advanced_ui.set(True);app.set_advanced_ui();app.main_tabs.select(app.t_f407)
app.port.set(a.port);app.toggle();start=time.monotonic();last=time.perf_counter_ns()//1000
started=False
def tick():
 global last,started
 now=time.perf_counter_ns()//1000;record['heartbeat'].append(now-last);last=now
 if not started and app.ser and app.ser.is_open:app.f407_toggle();started=True
 if time.monotonic()-start<a.seconds:app.after(20,tick)
 else:
  record['final']=dict(link_text=app.f407_link_text.get(),connected=bool(app.ser and app.ser.is_open),f407_running=app.f407_running,pc_sync_valid=app.f407_pc_sync_valid,pc_sync_rtt_us=app.f407_pc_sync_rtt_us,pc_sync_rejects=app.f407_pc_sync_rtt_rejects,status=app.f407_status.get(),pps=app.f407_pps_text(),pending=len(app.pending),pending_since=len(app._pending_since),tk_errors=record['errors'],lease_until=app.vehicle.session.lease_until)
  app.vehicle.online=False;app.close_serial(_final=True)
  for timer in app.tk.call('after','info'): app.after_cancel(timer)
  app.destroy()
app.after(20,tick)
prof=cProfile.Profile();prof.enable();app.mainloop();prof.disable();s=io.StringIO();pstats.Stats(prof,stream=s).sort_stats('cumulative').print_stats(35);a.out.parent.mkdir(parents=True,exist_ok=True);a.out.with_suffix('.profile.txt').write_text(s.getvalue(),encoding='utf-8')
def stats(vals):
 vals=sorted(x for x in vals if x is not None)
 return dict(n=len(vals),min=min(vals),median=statistics.median(vals),p95=vals[min(len(vals)-1,int(.95*len(vals)))],max=max(vals)) if vals else {}
record['summary']=dict(duration_s=time.monotonic()-start,pose_frames=len(record['pose']),rx_queue_us=stats([x['queue_us'] for x in record['rx']]),pose_display_age_us=stats([x['mapped_age_us'] for x in record['pose']]),raw_age_plus_queue_us=stats([x['age_arg_us'] for x in record['pose']]),pose_gap_us=stats([b['pc_us']-x['pc_us'] for x,b in zip(record['pose'],record['pose'][1:])]),heartbeat_gap_us=stats(record['heartbeat']),callbacks={k:stats(v) for k,v in record['callbacks'].items()},final=record['final'])
record['summary']['result'] = ('PASS' if record['final']['connected'] and record['final']['pc_sync_valid'] and record['final']['f407_running'] and not record['errors'] and record['summary']['pose_frames'] > a.seconds*10 else 'FAIL')
a.out.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(record['summary'],ensure_ascii=False,indent=2))
raise SystemExit(0 if record['summary']['result']=='PASS' else 1)
