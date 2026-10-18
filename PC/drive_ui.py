"""普通轮四轮差速驾驶；不打开第二个串口，不猜实际电机安装方向。"""
import math
import struct
import time
import tkinter as tk
from tkinter import ttk

WHEELS = ('左前 / ID1', '左后 / ID2', '右后 / ID3', '右前 / ID4')
# 普通轮的斜向是弧线，不是麦轮横移；输出顺序与实物ID顺序一致。
MIX = {'N': (1, 1), 'NE': (1, .4), 'E': (1, -1), 'SE': (-1, -.4),
       'S': (-1, -1), 'SW': (-.4, -1), 'W': (-1, 1), 'NW': (.4, 1)}

def wheel_rpm(direction, speed, forward_dirs, diameter=.065, ratio=1):
    speed=float(speed)
    if direction not in MIX or not math.isfinite(speed) or not 0 < speed <= .5:
        raise ValueError('速度应为0~0.5m/s，方向须为八向按钮')
    if len(forward_dirs)!=4 or any(x not in (0,1) for x in forward_dirs):raise ValueError('四轮方向须为0或1')
    if diameter!=.065 or ratio!=1:raise ValueError('当前轮径固定65mm，减速比1')
    rpm=speed*60/(math.pi*diameter)*ratio
    l,r=MIX[direction]
    return tuple(v*rpm*(1 if d==0 else -1) for v,d in zip((l,l,r,r),forward_dirs))

def drive_status(p):
    if len(p)!=40 or p[:3]!=b'\0\x15\1' or p[3]>2 or p[4]>2 or p[5]>1 or p[6]>15 or p[7]>7:
        raise ValueError('驾驶状态格式错误')
    return dict(mode=p[3],echo=p[4],ping=bool(p[5]),mask=p[6],probe_result=p[7],
                wheels=[(struct.unpack_from('<I',p,8+i*8)[0],p[12+i*8],p[13+i*8]) for i in range(4)])

def compact_pose(p):
    if len(p)!=80 or p[:2]!=b'\7\1' or p[3]>2 or any(x>1 for x in (p[2],p[5],p[6],p[7])):
        raise ValueError('精简姿态长度/标记错误')
    values=struct.unpack_from('<8f',p,32)
    if not all(math.isfinite(v) for v in values):raise ValueError('精简姿态含非有限数')
    if p[2] and not .5 <= sum(v*v for v in values[:4]) <= 1.5:raise ValueError('四元数无效')
    return dict(valid=bool(p[2] and p[5] and p[6] and p[7]),mode=p[3],
                age=struct.unpack_from('<I',p,8)[0],sample=struct.unpack_from('<Q',p,16)[0],
                boot=struct.unpack_from('<Q',p,72)[0],q=values[:4],euler=values[4:])

class DriveUI:
    def __init__(self,app,parent):
        self.app=app;self.vehicle=app.vehicle;self.frame=parent
        self.speed=tk.StringVar(value='0.10');self.confirmed=tk.BooleanVar(value=False)
        self.dirs=[tk.IntVar(value=d) for d in (0,0,1,1)]
        self.labels=[tk.StringVar(value='尚未探测') for _ in WHEELS]
        self.feedback=tk.StringVar(value='普通轮差速；按住运动，松开/失焦/离页停止。先架空确认四轮方向。')
        self.policy=tk.StringVar(value='等待设备模式和回响策略')
        self.active=False;self.probing=False;self.next_status=0;self.enter_pending=False;self.debug_next=0
        ttk.Label(parent,text='小车移动 · 普通轮差速',font=('Microsoft YaHei UI',18,'bold')).pack(anchor='w',padx=18,pady=10)
        row=ttk.Frame(parent);row.pack(fill='x',padx=18)
        ttk.Label(row,text='速度 m/s（≤0.5）').pack(side='left');ttk.Entry(row,textvariable=self.speed,width=8).pack(side='left',padx=6)
        ttk.Label(row,text='轮径65mm · 减速比1 · 斜向=弧线，左右=原地转向').pack(side='left',padx=12)
        for i,name in enumerate(WHEELS):
            row=ttk.Frame(parent);row.pack(fill='x',padx=18,pady=2)
            ttk.Label(row,text=name,width=15).pack(side='left')
            ttk.Label(row,text='向车头滚动时 DIR').pack(side='left')
            box=ttk.Combobox(row,textvariable=self.dirs[i],values=(0,1),state='readonly',width=3)
            box.pack(side='left',padx=8);box.bind('<<ComboboxSelected>>',lambda e:self.invalidate_direction())
            ttk.Label(row,textvariable=self.labels[i]).pack(side='left',padx=10)
        ttk.Checkbutton(parent,text='已架空验证四轮方向（当前默认方向只是待验证值）',variable=self.confirmed,
                        command=self.confirm_changed).pack(anchor='w',padx=18,pady=6)
        row=ttk.Frame(parent);row.pack(fill='x',padx=18)
        ttk.Checkbutton(row,text='允许本次驾驶（取消即停止）',variable=self.vehicle.unlocked,
                        command=self.vehicle.unlock_changed).pack(side='left')
        ttk.Label(row,text='本次运行上限 s').pack(side='left',padx=12)
        ttk.Entry(row,textvariable=self.vehicle.duration,width=6).pack(side='left')
        pad=ttk.Frame(parent);pad.pack(pady=8)
        self.direction_buttons={}
        cells=[('NW','↖ 左前弧'),('N','↑ 前进'),('NE','↗ 右前弧'),('W','← 原地左转'),(None,'■ 停止'),('E','→ 原地右转'),('SW','↙ 左后弧'),('S','↓ 后退'),('SE','↘ 右后弧')]
        for i,(key,label) in enumerate(cells):
            b=ttk.Button(pad,text=label,width=17);b.grid(row=i//3,column=i%3,padx=4,pady=4,ipady=12)
            if key:
                self.direction_buttons[key]=b
                b.bind('<ButtonPress-1>',lambda e,k=key:self.action(lambda:self.press(k)))
                b.bind('<ButtonRelease-1>',lambda e:self.action(self.release))
            else:b.configure(command=lambda:self.action(self.stop))
        row=ttk.Frame(parent);row.pack(fill='x',padx=18,pady=5)
        for text,fn in [('探测四个电机',self.ping),('使能四轮',lambda:self.enable(1)),('失能四轮',lambda:self.enable(0)),('清除电机状态',self.clear),('解除已恢复总线锁',lambda:self.vehicle.session.request(b'\4'))]:
            ttk.Button(row,text=text,command=lambda f=fn:self.action(f)).pack(side='left',padx=3)
        ttk.Label(parent,textvariable=self.policy,wraplength=1000).pack(anchor='w',padx=18,pady=5)
        ttk.Label(parent,textvariable=self.feedback,wraplength=1000).pack(anchor='w',padx=18,pady=5)
        app.main_tabs.bind('<<NotebookTabChanged>>',self.tab_changed,add='+')
        app.bind('<FocusOut>',self.focus_out,add='+');app.bind('<Unmap>',lambda e:self.action(self.release) if e.widget==app and self.active else None,add='+')
        app.bind('<Escape>',lambda e:self.action(self.stop),add='+')
        # DEBUG全模块只读缓存页，不藏在“展开高级调试”开关里。
        app.t_debug=ttk.Frame(app.main_tabs);app.main_tabs.add(app.t_debug,text='DEBUG 实时数据');app.main_tabs.hide(app.t_debug)
        ttk.Label(app.t_debug,text='完整调试数据：各项独立时间戳；未回报不补造，串口接收时刻不是电机采样时刻。').pack(anchor='w',padx=12,pady=8)
        self.debug_text=tk.Text(app.t_debug,wrap='none',state='disabled')
        bar=ttk.Scrollbar(app.t_debug,command=self.debug_text.yview);bar.pack(side='right',fill='y')
        self.debug_text.configure(yscrollcommand=bar.set);self.debug_text.pack(fill='both',expand=True,padx=12)
        app.after(100,self.tick)

    def action(self,fn):
        try:fn()
        except (ValueError,RuntimeError,OSError) as exc:self.feedback.set(str(exc))
    def ready(self):
        s=self.vehicle.session.ready()
        if not s['caps']&0x100:raise ValueError('F407不支持新驾驶接口，请先更新固件')
        if s['mode']==2 or self.vehicle.firmware.flow.busy:raise ValueError('维护/升级中，禁止驾驶')
        return s
    def confirm_changed(self):
        if not self.confirmed.get():self.action(self.stop)
    def invalidate_direction(self):
        self.confirmed.set(False);self.action(self.stop)
    def press(self,key):
        try:
            s=self.ready()
            if self.probing:raise ValueError('正在探测四轮，等待回响关闭后再驾驶')
            if not self.confirmed.get():raise ValueError('尚未架空确认四轮方向，未发送运动')
            if not self.vehicle.unlocked.get():raise ValueError('先勾选允许本次驾驶')
            rpm=wheel_rpm(key,self.speed.get(),[v.get() for v in self.dirs])
            self.vehicle.movement(s['mode'],source='drive')
            self.vehicle.session.request(b'\x13'+struct.pack('<II4f',s['epoch'],self.vehicle.session.next_token(),*rpm),
                                         lambda p,e:self.failed(e),timeout=.22)
            self.active=True;self.feedback.set('目标已提交；按住运行，松开停止。ACK不是车轮已执行确认。')
        except (ValueError,RuntimeError,OSError) as exc:
            self.submission_failed(exc);raise
    def submission_failed(self,error):
        # 失败前可能已建立/延长授权；先撤销再尝试STOP，绝不保留孤立心跳。
        session=self.vehicle.session
        had_control=bool(self.active or session.lease_until or any(session.has(s) for s in (5,0x11,0x12,0x13,0x22,0x23,0x25)))
        self.active=False;self.vehicle.unlocked.set(False)
        try:
            if had_control:session.stop()
            else:session.halt('未授予运动授权；提交被门禁拒绝')
        except (ValueError,RuntimeError,OSError):pass
        self.feedback.set(f'提交失败，本次授权已撤销：{error}')
    def failed(self,error):
        if error:self.active=False;self.feedback.set(str(error))
    def release(self):
        if self.active:
            self.active=False;self.vehicle.session.stop();self.feedback.set('已松开：停止请求已提交')
    def stop(self):
        self.active=False;self.vehicle.stop();self.feedback.set('已提交停止请求，等待设备反馈；不会自动恢复驾驶')
    def enable(self,on):
        try:
            s=self.ready()
            if on and self.probing:raise ValueError('正在探测，等待完成后再使能')
            if on and not self.confirmed.get():raise ValueError('先架空确认四轮方向')
            if on:
                if not self.vehicle.unlocked.get():raise ValueError('先勾选允许本次驾驶')
                self.vehicle.movement(s['mode'],source='drive')
            else:
                self.active=False;self.vehicle.session.halt('四轮失能',send_stop=True)
            self.vehicle.session.request(b'\x12'+struct.pack('<IB',s['epoch'],on),timeout=.22)
        except (ValueError,RuntimeError,OSError) as exc:
            self.submission_failed(exc);raise
    def clear(self):
        s=self.ready()
        if self.vehicle.session.lease_until:raise ValueError('先停止，再清除电机状态')
        self.vehicle.session.request(b'\x16'+struct.pack('<I',s['epoch']))
    def ping(self):
        self.ready()
        if self.vehicle.session.lease_until:raise ValueError('驾驶期间不打开回响；先停止再探测')
        if self.probing:raise ValueError('探测尚未完成')
        def done(p,e):
            if e:self.probing=False
            self.feedback.set(str(e) if e else '探测已开始；完成后NORMAL自动关闭回响')
        self.vehicle.session.request(b'\x14',done)
        self.probing=True
        self.next_status=0
    def tab_changed(self,event=None):
        selected=self.app.main_tabs.select()==str(self.frame)
        if selected:self.enter_pending=True
        elif self.active:self.action(self.stop)
    def focus_out(self,event=None):
        self.app.after_idle(lambda:self.action(self.release) if self.active and self.app.focus_displayof() is None else None)
    def status_response(self,p,error):
        if error:self.feedback.set(str(error));return
        try:data=drive_status(p)
        except ValueError as exc:self.feedback.set(str(exc));return
        self.probing=data['ping']
        if data['probe_result']:self.feedback.set('四轮探测终止：'+{6:'CAN入队超时/错误',7:'CAN未就绪'}.get(data['probe_result'],str(data['probe_result']))+'；未自动重试')
        self.policy.set(('NORMAL：回响关闭策略已入CAN队列' if data['echo']==0 else 'DEBUG：回响开启策略已入CAN队列' if data['echo']==1 else '正在应用回响策略')+
                        ('；探测中' if data['ping'] else '；不是驱动器回读确认'))
        for var,(age,major,minor) in zip(self.labels,data['wheels']):
            var.set('未响应 / 待探测' if age==0xffffffff else f"{'在线（最近探测）' if age<=5000 else '上次在线'} FW{major}.{minor}，{age/1000:.1f}s前")
    def render_debug(self):
        import json
        now=time.monotonic()
        if now<self.debug_next or self.app.main_tabs.select()!=str(self.app.t_debug):return
        self.debug_next=now+.25
        s=self.vehicle.session.ready(1)
        lines=['F407 / FreeRTOS（stack_words单位32位字）',json.dumps(s,ensure_ascii=False,indent=2)]
        for key,d in sorted(self.vehicle.snapshots.items()):
            lines.append(f'模块缓存 {key}；PC接收后年龄 {(time.perf_counter_ns()//1000-d["pc_rx_us"])/1000:.1f}ms\n'+json.dumps(d,ensure_ascii=False,indent=2))
        lines.append('四电机完整只读巡检 0x20~0x32；系统快照约40ms/轮、完整参数约760ms/轮（无背压目标值），不等于同时采样；无回包项保持未知。')
        lines.append(f'CAN FIFO丢弃 {self.vehicle.inbox.can_drops}包；重组中断 {getattr(self.vehicle,"can_stream_losses",0)}次')
        cache=self.app.motor_ui.__dict__.get('debug_cache',{})
        for addr in range(1,5):
            lines.append(f'电机ID{addr}')
            for fn in range(0x20,0x33):
                row=cache.get((addr,fn))
                lines.append(f'  0x{fn:02X}: '+(f'{row[1].hex(" ")}；PC解析后 {now-row[0]:.2f}s' if row else '尚未回报'))
        text='\n'.join(lines);self.debug_text.configure(state='normal')
        self.debug_text.delete('1.0','end');self.debug_text.insert('end',text);self.debug_text.configure(state='disabled')
    def tick(self):
        try:
            self.render_debug()
            if self.active and (not self.vehicle.session.lease_until or not self.vehicle.unlocked.get()):self.release()
            visible=self.app.main_tabs.select()==str(self.frame)
            if visible:
                self.ready()
                if self.enter_pending:
                    self.enter_pending=False;self.ping()
                if time.monotonic()>=self.next_status and not self.vehicle.session.has(0x15):
                    self.next_status=time.monotonic()+1;self.vehicle.session.request(b'\x15',self.status_response)
        except (ValueError,RuntimeError,OSError) as exc:
            if self.active:self.action(self.stop)
            self.feedback.set(str(exc))
        self.app.after(100,self.tick)

def render_compact(app,stamp,p):
    d=compact_pose(p);now=time.perf_counter_ns()//1000
    if not 0<=now-stamp<=250000:
        app.f407_sample_pc_us=None;return
    token=getattr(app,'serial_open_token',None)
    if getattr(app,'compact_connection',object())!=token:
        app.compact_connection=token;app.compact_retired=set();app.compact_pose_boot=0;app.compact_last_sample=0;app.compact_last_rx=0
    if stamp<=app.compact_last_rx or d['boot'] in app.compact_retired:return
    if d['boot'] and d['boot']!=app.compact_pose_boot:
        if app.compact_pose_boot:
            if len(app.compact_retired)>=16:app.f407_sample_pc_us=None;return
            app.compact_retired.add(app.compact_pose_boot)
        app.compact_pose_boot=d['boot'];app.compact_last_sample=0
    if d['valid'] and (not d['boot'] or not d['sample'] or d['age']>250000):
        app.f407_sample_pc_us=None;return
    if d['valid'] and d['sample']<app.compact_last_sample:return
    if d['valid']:app.compact_last_sample=d['sample']
    app.compact_last_rx=stamp;app.compact_pose_at=time.monotonic()
    if not app.f407_running:return
    app.f407_status.set('NORMAL 精简姿态 · 有效' if d['valid'] else 'NORMAL 精简姿态 · 无效/已过期')
    if not d['valid']:
        app.f407_sample_pc_us=None;return
    for key,value in zip(('roll','pitch','yaw','yaw_cont'),d['euler']):
        deg=math.degrees(value);app.f407_vars[key].set(f'{deg%360 if key=="yaw" else deg:+.2f}')
    app.f407_vars['direction'].set(app.heading_name(math.degrees(d['euler'][2])%360))
    app.f407_canvas.set_pose(d['q'],math.degrees(d['euler'][2])%360)
    app.f407_link_text.set(f"源采样年龄 {d['age']/1000:.2f}ms · PC排队 {(now-stamp)/1000:.2f}ms · NORMAL无加速度/角速度数据")
    app.f407_sample_pc_us=d['sample']-app.f407_minus_pc_us if app.f407_pc_sync_valid else None
