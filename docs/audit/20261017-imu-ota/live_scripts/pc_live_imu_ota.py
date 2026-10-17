"""真实PC生产串口线程/事务/一次确认升级链路；仅文件选择与已获授权确认由夹具提供。"""
import sys,time,json,traceback
from pathlib import Path
from unittest.mock import patch
R=Path.cwd();O=R/'validation_runs/imu_ota_20261017';sys.path.insert(0,str(R/'PC'))
import pc_vqf_module as m
import firmware_update as fw
from serial.tools import list_ports
base_serial=m.serial.Serial;tx=[];rx=[];events=[];dialogs=[];exceptions=[]
class TracedSerial(base_serial):
 def write(self,data):
  row={'at':time.perf_counter(),'frame_cmd':data[2] if len(data)>2 else None,'seq':data[3] if len(data)>3 else None,'payload_length':len(data)-8,'payload_head':data[6:14].hex(),'write_timeout':self.write_timeout};tx.append(row)
  t=time.perf_counter()
  try:result=super().write(data);row['written']=result;return result
  except Exception as e:row['error']=repr(e);raise
  finally:row['elapsed_ms']=(time.perf_counter()-t)*1000
old_handle=m.App.handle
def handle(self,cmd,seq,p,rx_pc_us=None):
 if cmd in (0xc0,0xa1):rx.append(dict(at=time.perf_counter(),cmd=cmd,seq=seq,payload=p.hex(),rx_pc_us=rx_pc_us))
 return old_handle(self,cmd,seq,p,rx_pc_us)
def dialog(*args,**kwargs):dialogs.append(dict(args=[str(x) for x in args]));return None
app=None;result='NOT_STARTED';start=time.perf_counter();before=None;after=None
try:
 with patch.object(m.serial,'Serial',TracedSerial),patch.object(m.App,'handle',handle),patch.object(m.messagebox,'showerror',dialog),patch.object(m.messagebox,'showwarning',dialog),patch.object(fw.filedialog,'askopenfilename',return_value=str(R/'固件/OTA/F103_IMU_OTA.bin')),patch.object(fw.messagebox,'askyesno',return_value=True):
  app=m.App();app.withdraw();app.report_callback_exception=lambda *args:exceptions.append(''.join(traceback.format_exception(*args)))
  app.port.set('COM8');app.toggle()
  while time.perf_counter()-start<8:
   app.update();time.sleep(.002)
   if app.vehicle.session.status is not None and app.vehicle.versions.info is not None:break
  if app.vehicle.session.status is None or app.vehicle.session.status['build']!=20261017:raise RuntimeError('new firmware not running')
  before=dict(app.vehicle.versions.info);controller=app.vehicle.firmware
  controller.burn();next_connect=0;last=None
  while time.perf_counter()-start<100:
   app.update();time.sleep(.002)
   flow=controller.flow;state=(flow.phase,controller.progress.get(),app.lbl_conn.cget('text'))
   if state!=last:
    events.append(dict(at=time.perf_counter(),phase=state[0],progress=state[1],connection=state[2]));last=state
   if flow.phase=='error':raise RuntimeError(controller.progress.get())
   if flow.phase=='complete':
    after=dict(app.vehicle.versions.info);result='PC_REAL_OTA_COMPLETE';break
   if exceptions:raise RuntimeError(exceptions[-1])
   now=time.perf_counter()
   if flow.awaiting_install and not app.serial_opening and (app.ser is None or not app.ser.is_open) and now>=next_connect:
    next_connect=now+2
    if any(p.device=='COM8' for p in list_ports.comports()):events.append(dict(at=now,action='test operator reconnect via production toggle'));app.port.set('COM8');app.toggle()
  if result!='PC_REAL_OTA_COMPLETE':raise TimeoutError('OTA did not complete within 100 seconds')
  if app.vehicle.session.lease_until or app.motor_running or app.motor_armed.get():raise RuntimeError('motion unexpectedly enabled')
except Exception as e:result='FAILED_'+repr(e);traceback.print_exc()
finally:
 d=dict(result=result,duration_s=time.perf_counter()-start,before=before,after=after,boot_status=app.vehicle.firmware.boot_status if app else None,dialogs=dialogs,callback_errors=exceptions,events=events,tx=tx,rx=rx,hardware='F407 USB COM8 -> USART3 -> F103-1 USART1; PC0 wired to F103 RESET by user; F103 ST-Link attached but no SWD programming; real production PC serial threads, Tk dispatch hidden, file choice/one authorized confirmation supplied by fixture')
 p=O/'PC_REAL_IMU_OTA.json';p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
 if app:
  try:
   app.close_serial(_final=True)
   for timer in app.tk.call('after','info'):app.after_cancel(timer)
   app.destroy()
  except Exception as e:print('CLEANUP',repr(e))
 print(json.dumps({k:v for k,v in d.items() if k not in ('tx','rx','events')},ensure_ascii=False,indent=2),flush=True)
 if result!='PC_REAL_OTA_COMPLETE' or dialogs:sys.exit(1)
