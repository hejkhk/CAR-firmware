"""Explicit local F407 route execution; bounded plotting of validated fused telemetry."""
import math
import struct
import time
import tkinter as tk
from tkinter import ttk
from collections import deque
from route_protocol import points_for,configuration,status,local_pose
from drive_ui import drive_status
from tx_scheduler import ReadDeferred

class RouteUI:
    def __init__(self,app,parent):
        self.app=app;self.frame=parent;self.generation=0;self.pending=False;self.active=False
        self.sample=None;self.last_source=0;self.identity=None;self.origin=None
        self.trace=deque(maxlen=6000);self.target=[];self.next_query=0;self.next_probe=0
        self.drive_data=None;self.drive_at=0;self.route_state=None
        self.kind=tk.StringVar(value='正方形');self.size=tk.StringVar(value='0.5')
        self.speed=tk.StringVar(value='0.10');self.seconds=tk.StringVar(value='120')
        self.message=tk.StringVar(value='进入页面自动探测；路线由F407本地执行，断线停车，不自动续跑。')
        self.outcome=tk.StringVar(value='')
        self.outcome_key=None
        self.stop_cause=None;self.run_connection=None;self.run_transport=None;self.last_odom_reject=None
        ttk.Label(parent,text='路线测试 · 下位机融合里程计闭环',font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w',padx=14,pady=5)
        row=ttk.Frame(parent);row.pack(fill='x',padx=14)
        ttk.Combobox(row,textvariable=self.kind,values=('直线','正方形','航点列表'),width=10,state='readonly').pack(side='left')
        for label,var,width in [('距离/边长 m',self.size,6),('速度 m/s',self.speed,6),('最长 s',self.seconds,5)]:
            ttk.Label(row,text=label).pack(side='left',padx=6);ttk.Entry(row,textvariable=var,width=width).pack(side='left')
        self.start_button=ttk.Button(row,text='开始执行路线',command=lambda:self.action(self.start))
        self.start_button.pack(side='left',padx=8)
        ttk.Button(row,text='停止',command=lambda:self.action(self.stop)).pack(side='left')
        ttk.Button(row,text='探测四轮',command=lambda:self.action(self.probe)).pack(side='left',padx=5)
        ttk.Button(row,text='清空图迹',command=self.clear_plot).pack(side='left')
        ttk.Label(parent,text='航点列表：每行 x,y（米），起点X向前/Y向左，最多16点；例 0.5,0。普通轮先转向再驶向航点。').pack(anchor='w',padx=14)
        self.waypoints=tk.Text(parent,height=2,width=70);self.waypoints.pack(fill='x',padx=14,pady=3)
        self.waypoints.insert('1.0','0.5,0\n0.5,0.5\n0,0.5\n0,0')
        ttk.Label(parent,textvariable=self.message,wraplength=1200).pack(anchor='w',padx=14,pady=4)
        ttk.Label(parent,textvariable=self.outcome,wraplength=1200).pack(anchor='w',padx=14)
        ttk.Label(parent,text='蓝=目标路线，绿=融合估计轨迹，箭头=估计航向；终点回到初始航向。此图不是独立真值，不能据此证明2cm精度。').pack(anchor='w',padx=14)
        self.canvas=tk.Canvas(parent,bg='#f5f8fc',height=300,highlightthickness=1)
        self.canvas.pack(fill='both',expand=True,padx=14,pady=6)
        app.main_tabs.bind('<<NotebookTabChanged>>',self.tab_changed,add='+')
        app.after(100,self.tick)
    def visible(self):return self.app.main_tabs.select()==str(self.frame)
    def tab_changed(self,event=None):
        if self.visible():self.next_probe=0
        elif self.pending or self.active:self.action(lambda:self.stop('离开路线页'))
    def action(self,fn):
        try:fn()
        except (ValueError,RuntimeError,OSError) as exc:self.message.set(str(exc))
    def revoked(self,reason):
        if self.pending or self.active:
            self._capture_stop(reason)
            self.generation+=1;self.pending=self.active=False
    def _capture_stop(self,reason,device=False):
        # 先锁存触发原因；后续通用 STOP/撤权回包只能补充信息。
        if self.stop_cause is not None:return
        cause=('F407：' if device else 'PC：')+str(reason)
        self.stop_cause=cause
        try:
            self.outcome.set('上次路线中止：'+cause)
            log=self.app.__dict__.get('traffic_log')
            if log is None:return
            session=self.app.vehicle.session;now_us=time.perf_counter_ns()//1000
            sample=self.sample;conn=self.run_connection
            if sample is not None and sample.connection!=conn:sample=None
            reject=self.last_odom_reject
            if reject is not None and reject[0]!=conn:reject=None
            rtt=self.app.__dict__.get('f407_pc_sync_rtt_us')
            log.mark_route_stop(conn,cause,dict(
                transport=self.run_transport,
                phase='active' if self.active else 'preparing' if self.pending else 'terminal',
                odom_epoch=self.identity[2] if self.identity else None,
                control_epoch=self.outcome_key[2] if self.outcome_key else None,
                pose_source_age_us=now_us-sample.source_pc_us if sample is not None else None,
                pose_rx_age_us=now_us-sample.received_pc_us if sample is not None else None,
                status_age_ms=round((session.clock()-session.status_at)*1000) if session.status is not None else None,
                sync_valid=bool(self.app.__dict__.get('f407_pc_sync_valid')),
                sync_rtt_us=rtt if rtt is not None and math.isfinite(rtt) else None,
                odom_last_reject=reject[2] if reject else None,
                odom_last_reject_age_us=now_us-reject[1] if reject else None))
        except Exception:
            # 诊断为尽力而为；锁存失败不得妨碍停车。
            pass
    def note_odom_reject(self,connection,now_us,reason):
        self.last_odom_reject=(connection,now_us,str(reason)[:200])
    def stop(self,reason='操作者请求停止'):
        if self.pending or self.active:self._capture_stop(reason)
        self.generation+=1;self.pending=self.active=False
        self.app.vehicle.stop();self.message.set('STOP已提交，等待设备确认；不自动继续路线。')
    def clear_plot(self):
        if self.active or self.pending:self.message.set('请先停止路线再清空图迹');return
        self.trace.clear();self.target=[];self.origin=None;self.draw()
    def probe(self):
        s=self.app.vehicle.session.ready(0)
        if not s['caps']&0x4000:raise ValueError('当前F407未声明本地路线能力，请更新配套固件')
        if self.active or self.pending or self.app.vehicle.session.lease_until:raise ValueError('先停止运动再探测')
        self.app.drive_ui.ping();self.next_probe=time.monotonic()+4
    def observe(self,s):
        # Called only after the production boot/epoch/source/publication/time mapping gates.
        if not s.valid or not s.continuous:
            if self.active:self.action(lambda:self.stop('融合里程数据无效或断段'))
            self.sample=None
            return
        identity=(s.connection,s.boot,s.epoch)
        if self.identity!=identity:
            if self.pending or self.active:self.action(lambda:self.stop('融合里程连接、启动标识或纪元改变'))
            self.identity=identity;self.last_source=0;self.sample=None
        if s.source_us<=self.last_source:return
        self.last_source=s.source_us;self.sample=s
        self.last_odom_reject=None
        if self.active and self.origin is not None:
            self.trace.append(local_pose(s,self.origin))
    def ready(self):
        s=self.app.vehicle.session.ready(0)
        if not s['caps']&0x4000:raise ValueError('需要支持本地路线的F407固件')
        drive=self.app.drive_ui
        if not drive.confirmed.get() or tuple(d.get() for d in drive.dirs)!=(0,0,1,1):
            raise ValueError('请先确认标定轮向0/0/1/1')
        d=self.drive_data
        if not d or time.monotonic()-self.drive_at>.8 or d['ping'] or d['mask']!=15 or d['probe_result'] or d['echo']!=0 or any(w[0]>4500 for w in d['wheels']):
            raise ValueError('等待四轮新鲜探测及NORMAL回响关闭；可点击探测四轮')
        sample=self.sample
        if not sample or sample.connection!=self.app.serial_open_token or not 0<=time.perf_counter_ns()//1000-sample.source_pc_us<=250000:
            raise ValueError('等待新鲜有效四轮/IMU融合里程计')
        if s['fatal'] or s['motion_flags'] or self.app.vehicle.session.lease_until:raise ValueError('请先停止其他控制并解除已排除故障')
        return s
    def start(self):
        if self.pending or self.active:raise ValueError('路线正在准备或执行')
        s=self.ready();kind=self.kind.get()
        pts=points_for(kind,self.waypoints.get('1.0','end') if kind=='航点列表' else self.size.get())
        seconds=float(self.seconds.get());payload=configuration(s['epoch'],pts,self.speed.get(),seconds,[d.get() for d in self.app.drive_ui.dirs])
        self.generation+=1;g=self.generation;connection=self.app.serial_open_token
        self.outcome.set('');self.outcome_key=None;self.stop_cause=None;self.run_connection=connection
        self.run_transport='WiFi' if getattr(self.app.ser,'_car_wifi',False) else 'USB'
        self.pending=True;self.prepare_until=time.monotonic()+1.0;self.target=pts;self.trace.clear();self.origin=None
        deadline=time.monotonic()+1.0;identity=self.identity;epoch=s['epoch']
        def current():
            return (g==self.generation and self.pending and connection==self.app.serial_open_token and
                    self.visible() and time.monotonic()<deadline and identity==self.identity)
        def started(p,error):
            if not current():return
            if error:self.action(lambda:self.stop('路线启动确认失败：'+str(error)));return
            self.pending=False;self.active=True
            try:
                self.app.vehicle.unlocked.set(True)
                self.app.vehicle.movement(0,seconds=seconds,source='route')
            except (ValueError,RuntimeError,OSError) as exc:
                self.action(lambda:self.stop('路线租约未建立：'+str(exc)));raise
            self.message.set('F407本地路线已启动；等待带起点身份的状态。');self.next_query=0
        def configured(p,error):
            if not current():return
            if error:self.pending=False;self.outcome.set('路线配置失败：'+str(error));return
            current_status=self.app.vehicle.session.ready(0)
            if current_status['epoch']!=epoch:self.pending=False;return
            self.outcome_key=(connection,identity[2],epoch)
            self.app.vehicle.session.request(b'\x71'+struct.pack('<I',epoch),started,timeout=.25)
        try:self.app.vehicle.session.request(payload,configured,timeout=.3)
        except Exception:self.pending=False;raise
        self.message.set('路线配置中；可随时STOP撤销，不会重发或在重连后继续。')
    def drive_response(self,p,error):
        if error:return
        self.drive_data=drive_status(p);self.drive_at=time.monotonic()
        # 探测的请求由 DriveUI 共用；离开遥控页也须消费探测完成状态。
        self.app.drive_ui.probing=self.drive_data['ping']
    def route_response(self,p,error,g,connection):
        if g!=self.generation or connection!=self.app.serial_open_token or error:return
        r=status(p);self.route_state=r
        if (r['state'] in (2,3) and (connection,r['epoch'],r['control_epoch'])==self.outcome_key):
            reasons={1:'停止/撤权',2:'融合里程来源失效',3:'达到运行时限',4:'控制授权或输出不可用'}
            reason=reasons.get(r['reason'],'未知原因')
            if r['state']==3:self._capture_stop(reason,device=True)
            result=('上次路线完成' if r['state']==2 else '上次路线中止：'+self.stop_cause)
            if r['state']==3 and self.stop_cause!='F407：'+reason:result+='；F407：'+reason
            result+=f"；航点{r['index']}/{r['count']}，估计剩余距离{r['distance']:.3f}m"
            if self.outcome.get()!=result:self.outcome.set(result)
        if not self.active:return
        if r['epoch']!=self.identity[2] or not r['control_epoch']:
            self.action(lambda:self.stop('路线状态身份变化'));return
        self.origin=r['origin']
        if r['state'] in (2,3):
            self.active=False;self.generation+=1
            self.app.vehicle.unlocked.set(False);self.app.vehicle.session.halt('本地路线已结束')
            self.message.set(('路线完成' if r['state']==2 else '路线中止，原因码'+str(r['reason']))+
                             f"；航点{r['index']}/{r['count']}，估计剩余距离{r['distance']:.3f}m（非地面真值）")
        elif r['state']!=1:self.action(lambda:self.stop('F407 未报告路线执行中'))
        else:self.message.set(f"本地执行航点{r['index']+1}/{r['count']}；估计距离误差{r['distance']:.3f}m，航向误差{math.degrees(r['heading']):+.1f}°")
    def tick(self):
        try:
            if self.pending and time.monotonic()>=self.prepare_until:
                self.stop('路线准备超时，不自动补发')
            if self.active:
                if not self.app.vehicle.session.lease_until:self.stop('路线控制租约已撤销')
                elif not self.sample:self.stop('未收到有效融合里程')
                elif time.perf_counter_ns()//1000-self.sample.source_pc_us>250000:
                    self.stop('融合里程来源超过 250ms 未更新')
            if self.visible() and self.app.ser and self.app.ser.is_open:
                now=time.monotonic();session=self.app.vehicle.session
                if not self.active and not self.pending and not session.lease_until and now>=self.next_probe:
                    self.next_probe=now+4;self.action(self.probe)
                if now>=self.next_query:
                    self.next_query=now+.3
                    if not session.has(0x15) and not self.active:session.request(b'\x15',self.drive_response)
                    if not self.pending and not session.has(0x73):
                        g=self.generation;c=self.app.serial_open_token
                        session.request(b'\x73',lambda p,e:self.route_response(p,e,g,c))
            try:self.ready();ok=not self.active and not self.pending
            except (ValueError,RuntimeError,OSError) as exc:
                ok=False
                if not self.active and not self.pending and self.visible():self.message.set(str(exc))
            self.start_button.configure(state='normal' if ok else 'disabled')
            if ok and self.visible():self.message.set('就绪：可开始新路线；不会继续上次动作')
            self.draw()
        except ReadDeferred:pass
        except (ValueError,RuntimeError,OSError) as exc:
            if self.active or self.pending:self.action(lambda:self.stop('路线查询或更新异常：'+str(exc)))
            self.message.set(str(exc))
        self.app.after(100,self.tick)
    def draw(self):
        if not self.visible():return
        c=self.canvas;w=max(c.winfo_width(),300);h=max(c.winfo_height(),200)
        pts=[(0,0),*self.target,*[(p[0],p[1]) for p in self.trace]]
        span=max(.5,max(abs(x) for x,y in pts),max(abs(y) for x,y in pts));scale=min(w,h)*.4/span
        def xy(p):return w/2-p[1]*scale,h/2-p[0]*scale
        c.delete('all');c.create_line(w/2,10,w/2,h-10,fill='#ccc');c.create_line(10,h/2,w-10,h/2,fill='#ccc')
        for data,color in [([(0,0),*self.target],'#2563eb'),(list(self.trace),'#16a34a')]:
            if len(data)>1:c.create_line(*[v for p in data for v in xy(p)],fill=color,width=2)
        pose=self.trace[-1] if self.trace else (0,0,0)
        a=xy(pose);b=(a[0]-math.sin(pose[2])*24,a[1]-math.cos(pose[2])*24)
        c.create_line(*a,*b,fill='#dc2626',width=3,arrow='last')
        c.create_text(8,8,anchor='nw',text=f'↑ 起点X前；← Y左；视域±{span:.2f}m；最多6000轨迹点')
