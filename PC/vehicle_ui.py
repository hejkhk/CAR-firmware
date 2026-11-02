from tx_scheduler import ReadDeferred
"""Vehicle GUI using App's existing serial queue; never opens another COM port."""
from collections import deque
import json
import math
import queue
import struct
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText
import vehicle_protocol as vp
from arm_info import decode_diagnostics, READ_FUNCTIONS, diagnostic_deadline
from vehicle_session import VehicleSession
from device_versions import DeviceVersions
from firmware_update import FirmwareController, FirmwarePanel

class TelemetryInbox:
    """Latest-value rendering, independent bounded, off-Tk loss-accounted recording."""
    def __init__(self):
        self.lock = threading.Lock()
        self.latest = {}
        self.can_packets=deque();self.can_drops=0;self.can_loss_generation=0;self.drained_can_generation=0
        self.received = self.replaced = self.record_drops = 0
        self.record_queue = None
        self.writer = None
        self.record_error = ''

    def offer(self, connection, stamp, p):
        topic = p[0] if p and 1 <= p[0] <= 8 else 0
        reg = p[15] if len(p) > 16 and topic == 4 else 0
        # 界面只保留各类读数的最新值；下方独立记录队列仍逐帧保存，并统计溢出。
        key = (topic, reg if reg in (0x34, 0x51) else 0)
        if topic == 6:
            if len(p)<58 or p[1]!=1 or not 1<=p[4]<=6 or p[5] not in READ_FUNCTIONS+(0x6F,): return
            key=(6,p[4],p[5])
        if topic==3 and (len(p)<4 or p[1]!=1 or p[2]>4 or len(p)!=4+p[2]*24):return
        with self.lock:
            self.received += 1
            if topic==3:
                if len(self.can_packets)>=128:
                    # 溢出是原始字节流断裂：丢弃旧待组包队列并计数，消费者先清半包。
                    self.can_drops+=len(self.can_packets);self.can_packets.clear();self.can_loss_generation+=1
                self.can_packets.append((connection,stamp,bytes(p)))
            else:
                if key in self.latest:self.replaced+=1
                self.latest.pop(key,None);self.latest[key]=(connection,stamp,bytes(p))
            q = self.record_queue
            if q is not None:
                try: q.put_nowait((connection, stamp, bytes(p)))
                except queue.Full: self.record_drops += 1

    def drain(self):
        with self.lock:
            values=list(self.can_packets)+list(self.latest.values())
            self.can_packets.clear();self.latest.clear();self.drained_can_generation=self.can_loss_generation
        return sorted(values,key=lambda row:row[1])

    def start_record(self, path):
        if self.writer is not None and self.writer.is_alive():
            raise ValueError('上一份记录仍在落盘，请稍后再试')
        file = open(path, 'x', encoding='utf-8')
        q = queue.Queue(maxsize=2048)
        self.record_drops = 0
        self.record_error = ''
        stop = threading.Event()
        self.record_stop = stop
        with self.lock: self.record_queue = q
        def write():
            try:
                with file:
                    file.write(json.dumps({'schema':'F407-PC-telemetry-v1', 'timestamp':'pc_perf_counter_us',
                                           'note':'raw frames; topic4 F407 timestamp is RX, not acquisition'})+'\n')
                    while not stop.is_set() or not q.empty():
                        try: conn, stamp, raw = q.get(timeout=.1)
                        except queue.Empty: continue
                        file.write(json.dumps({'connection':conn, 'pc_rx_us':stamp, 'payload_hex':raw.hex()})+'\n')
                    file.write(json.dumps({'record_drops':self.record_drops})+'\n')
            except OSError as exc:
                self.record_error = str(exc)
                with self.lock: self.record_queue = None
        self.writer = threading.Thread(target=write, name='vehicle-recorder', daemon=False)
        self.writer.start()

    def stop_record(self):
        with self.lock: self.record_queue = None
        if self.writer: self.record_stop.set()

class VehicleUI:
    def __init__(self, app, notebook):
        self.app = app
        self.session = VehicleSession(app.send_frame, lambda seq: app.cancel_pending(seq), self.event)
        self.versions = DeviceVersions(app.send_frame, lambda seq: app.cancel_pending(seq))
        self.version_text = tk.StringVar(value=self.versions.text())
        self.inbox = TelemetryInbox()
        self.online = False
        self.poll_at = self.sync_at = self.render_at = 0
        self.arm = None
        self.arm_at = 0
        self.arm_diag_until = 0
        self.sync_good_at = 0
        self.snapshots = {}
        self.arm_record_boot = None
        self.arm_retired_boots = set()
        self.arm_record_stamp = 0
        self.result = tk.StringVar(value='连接后只查询状态，不切换模式、不使能、不运动')
        self.state = tk.StringVar(value='等待 F407 RTOS 状态；CMD40 / schema1')
        self.stage_status = tk.StringVar(value='F407 内部 Flash；两块 F103 各自 W25Q32；首次安装需烧录 Bootloader + 应用')
        self.mode = getattr(app,'run_mode',None) or tk.StringVar(value='NORMAL')
        self.unlocked = tk.BooleanVar(value=False)
        self.duration = tk.StringVar(value='10')
        self.geometry_vars = [tk.StringVar(value=v) for v in ('', '', '8', '300')]
        self.lower = [tk.StringVar() for _ in range(6)]
        self.upper = [tk.StringVar() for _ in range(6)]
        self.targets = [tk.StringVar(value='0') for _ in range(6)]
        self.actual = [tk.StringVar(value='--') for _ in range(6)]
        self.arm_duration = tk.StringVar(value='1000')
        self.home_mask = tk.StringVar(value='0x3f')
        self.vx = tk.StringVar(value='0'); self.wz = tk.StringVar(value='0')
        self.telemetry_mask = tk.StringVar(value='7'); self.telemetry_period = tk.StringVar(value='20')
        self.native_node = tk.StringVar(value='1'); self.native = tk.StringVar(value='C5 01 20 E6 5C')
        self.image_path = tk.StringVar(); self.image_target = tk.StringVar(value='0:F407')
        self.image_version = tk.StringVar(value='20261008')
        self.config_geometry = tk.BooleanVar(value=True)
        self.config_limits = tk.BooleanVar(value=False)
        self.firmware = FirmwareController(self)
        self.frame = ttk.Frame(notebook); notebook.add(self.frame, text='5. 整车 RTOS / 机械臂 / Flash')
        self.build()
        app.after(50, self.tick)

    def button(self, parent, text, action):
        b = ttk.Button(parent, text=text, command=lambda: self.action(action)); b.pack(side='left', padx=3, pady=3)
        return b

    def action(self, fn):
        try:
            if self.firmware.flow.busy and fn not in (self.stop, self.firmware.read_boot_state, self.firmware.resolve_wait):
                raise ValueError('烧录进行中，请等待结果；顶部停止按钮仍可使用。')
            fn()
        except (ValueError, RuntimeError, OSError, struct.error) as exc:
            self.result.set(str(exc)); messagebox.showwarning('整车操作', str(exc), parent=self.app)

    def row(self, parent):
        row = ttk.Frame(parent); row.pack(fill='x', padx=6, pady=3); return row

    def entry(self, parent, label, var, width=9):
        ttk.Label(parent,text=label).pack(side='left',padx=3)
        ttk.Entry(parent,textvariable=var,width=width).pack(side='left',padx=3)

    def build(self):
        top = self.row(self.frame)
        ttk.Combobox(top,textvariable=self.mode,values=vp.MODES,state='readonly',width=14).pack(side='left')
        self.button(top,'切换模式（先停机）',self.change_mode)
        self.button(top,'查询状态',lambda:self.session.request(b'\1'))
        self.button(top,'全车停止 / 释放控制',self.stop)
        self.button(top,'解除已恢复 CAN 锁',self.recover_can_lock)
        ttk.Label(self.frame,textvariable=self.state,wraplength=1050).pack(fill='x',padx=8)
        ttk.Label(self.frame,textvariable=self.result,wraplength=1050).pack(fill='x',padx=8,pady=3)
        row = self.row(self.frame)
        ttk.Checkbutton(row,text='本次运动解锁（取消即停止）',variable=self.unlocked,command=self.unlock_changed).pack(side='left')
        self.entry(row,'运行上限 s（1~120）',self.duration)
        ttk.Label(row,text='四轮调试还需原页面解锁；心跳仅显式运动期间发送；超时不自动恢复').pack(side='left')
        tabs = ttk.Notebook(self.frame); tabs.pack(fill='both',expand=True,padx=5,pady=5)
        chassis, arm, telemetry, flash = [ttk.Frame(tabs) for _ in range(4)]
        self.flash_page = flash
        for page,title in zip((chassis,arm,telemetry,flash),('底盘与 RTOS','六轴机械臂','遥测 / 记录','Flash / 维护')): tabs.add(page,text=title)
        row=self.row(chassis)
        for title,var in zip(('轮半径 m','轮距 m','减速比','最大电机 RPM'),self.geometry_vars): self.entry(row,title,var)
        row=self.row(chassis)
        self.button(row,'DEBUG 应用几何（临时）',self.apply_geometry)
        ttk.Label(row,text='轮半径和轮距按实物填写；持久保存见 Flash 页').pack(side='left')
        row=self.row(chassis); self.entry(row,'vx m/s',self.vx); self.entry(row,'wz rad/s',self.wz)
        self.button(row,'NORMAL 下发底盘速度',self.drive)
        self.button(row,'显式使能四轮',lambda:self.enable_wheels(1))
        self.button(row,'失能四轮',lambda:self.enable_wheels(0))
        self.diagnostics=ScrolledText(chassis,height=13,font=('Consolas',10)); self.diagnostics.pack(fill='both',expand=True,padx=6,pady=6)
        grid=ttk.Frame(arm);grid.pack(fill='x',padx=8,pady=5)
        for c,title in enumerate(('关节','下限 rad','上限 rad','目标 rad','反馈 q / dq (rad, rad/s)')): ttk.Label(grid,text=title).grid(row=0,column=c,padx=10)
        for i in range(6):
            ttk.Label(grid,text=f'J{i+1}').grid(row=i+1,column=0)
            for c,var in enumerate((self.lower[i],self.upper[i],self.targets[i]),1): ttk.Entry(grid,textvariable=var,width=12).grid(row=i+1,column=c,padx=4,pady=2)
            ttk.Label(grid,textvariable=self.actual[i],width=28).grid(row=i+1,column=4)
        row=self.row(arm)
        self.button(row,'DEBUG 设置临时关节限位',self.apply_limits)
        self.button(row,'读取臂状态',lambda:self.session.request(b'\x24'))
        self.entry(row,'归零 mask',self.home_mask)
        self.button(row,'DEBUG 执行回零',self.home)
        row=self.row(arm);self.entry(row,'轨迹时长 ms',self.arm_duration)
        self.button(row,'NORMAL 执行六轴目标（+200ms）',self.move_arm)
        ttk.Label(arm,text='ACK 只表示 F407 已排队；必须查看 F103-2 token / result / 反馈。103-2机械参数未确认：运动/回零锁定，角度反馈无效；电机原始数据可查看。',wraplength=950).pack(anchor='w',padx=8)
        row=self.row(arm); self.entry(row,'关节地址1~6',self.native_node,3);self.entry(row,'官方 C5 原始帧',self.native,38)
        self.button(row,'DEBUG 只读转发',self.raw_arm)
        self.button(row,'Ping关节（读版本）',self.ping_arm)
        self.button(row,'读最近原始回包',lambda:self.session.request(b'\x26'))
        self.arm_text=tk.StringVar(value='等待机械臂状态');ttk.Label(arm,textvariable=self.arm_text,wraplength=1000).pack(fill='x',padx=8)
        self.arm_diag=tk.StringVar(value='等待103-2诊断')
        ttk.Label(arm,textvariable=self.arm_diag,wraplength=1000).pack(fill='x',padx=8)
        row=self.row(arm);ttk.Label(row,text='完整数据查看关节').pack(side='left');self.arm_view=tk.StringVar(value='1')
        ttk.Combobox(row,textvariable=self.arm_view,values=('1','2','3','4','5','6'),state='readonly',width=4).pack(side='left')
        self.arm_data=ScrolledText(arm,height=12,font=('Consolas',9));self.arm_data.pack(fill='both',expand=True,padx=6,pady=5)
        row=self.row(telemetry);self.entry(row,'mask 1=IMU 2=臂 4=CAN',self.telemetry_mask,4);self.entry(row,'周期 ms',self.telemetry_period,5)
        self.button(row,'订阅',self.subscribe);self.button(row,'停止遥测',lambda:self.session.request(b'\x20\0\0\0'))
        self.button(row,'记录 JSONL',self.start_record);self.button(row,'停止记录',self.inbox.stop_record)
        ttk.Label(telemetry,text='DEBUG 的 IMU 订阅额外包含 232 字节 VQF、JY901B 寄存器/温度/四元数；同步到原有页面。\n显示最多10Hz，原始记录独立队列。臂订阅：NORMAL轮询六电机系统参数；DEBUG额外轮询21项读命令。四轮CAN仍为总线帧。').pack(anchor='w',padx=8)
        self.telemetry_text=ScrolledText(telemetry,height=15,font=('Consolas',9));self.telemetry_text.pack(fill='both',expand=True,padx=6,pady=5)
        self.flash_panel = FirmwarePanel(self, flash)
        self.maintenance_expanded = tk.BooleanVar(value=False)
        ttk.Checkbutton(flash, text='高级维护（持久配置 / 节点复位）', variable=self.maintenance_expanded,
                        command=self.toggle_maintenance).pack(anchor='w', padx=16, pady=8)
        self.maintenance_details = ttk.Frame(flash)
        details = self.maintenance_details
        row=self.row(details)
        self.button(row,'读取升级存储状态',lambda:self.session.request(b'\x30'))
        self.button(row,'读取 F407 启动状态',self.firmware.read_boot_state)
        self.button(row,'人工解除烧录等待',self.firmware.resolve_wait)
        self.button(row,'读取持久配置',lambda:self.session.request(b'\x32'))
        self.button(row,'保存勾选配置',self.save_config)
        self.button(row,'复位 IMU 103-1',lambda:self.reset_node(1))
        self.button(row,'复位机械臂 103-2',lambda:self.reset_node(2))
        row=self.row(details)
        ttk.Checkbutton(row,text='持久启用底盘几何',variable=self.config_geometry).pack(side='left')
        ttk.Checkbutton(row,text='持久启用六轴限位',variable=self.config_limits).pack(side='left')
        ttk.Label(row,text='未勾选的模块将被标记为未配置，而非保留原值').pack(side='left',padx=8)
        self.flash_text=tk.StringVar(value='Flash 状态待查询')
        ttk.Label(details,textvariable=self.flash_text,wraplength=1000).pack(fill='x',padx=8)

    def toggle_maintenance(self):
        if self.maintenance_expanded.get(): self.maintenance_details.pack(fill='x', padx=8)
        else: self.maintenance_details.pack_forget()

    def clear_legacy_motion(self):
        a=self.app
        a.motor_running=False;a.motor_run_kind=None;a.motor_run_raw=None;a.motor_tick_generation+=1

    def unlock_changed(self):
        if not self.unlocked.get(): self.action(self.stop)

    def stop(self):
        self.firmware.interrupt()
        self.clear_legacy_motion()
        self.unlocked.set(False)
        self.app.motor_armed.set(False)
        if 'drive_ui' in self.app.__dict__:self.app.drive_ui.active=False
        self.session.stop()

    def recover_can_lock(self):
        # 绑定当前新鲜纪元；不退回旧指令，不自动建立驾驶租约。
        s=self.session.ready()
        if not s['caps'] & 0x1000:raise ValueError('请更新支持纪元绑定CAN解锁的F407固件')
        if self.session.lease_until:raise ValueError('先停止当前驾驶，再确认总线恢复')
        return self.session.request(b'\4'+struct.pack('<I',s['epoch']))

    def change_mode(self):
        self.session.ready()
        if self.session.stage is not None: raise ValueError('先结束 Flash 暂存任务')
        self.stop()
        target=vp.MODES.index(self.mode.get())
        def done(p,error):
            if not error:
                self.session.status=None
                self.snapshots.clear()
                def confirmed(p,error):
                    self.session.transition = False
                    if error:self.result.set('模式确认超时；等待只读查询恢复，不自动切换或恢复运动')
                try:self.session.request(b'\1', confirmed)
                except (ValueError, RuntimeError, OSError) as exc:
                    self.session.transition=False
                    self.result.set('模式确认未提交；等待只读查询恢复：'+str(exc))
            else:
                self.session.transition = False
        self.session.transition = True
        try:
            self.session.request(bytes([2,target]),done)
        except (ValueError, RuntimeError, OSError):
            self.session.transition = False
            raise

    def movement(self, mode=None, seconds=None, source='vehicle'):
        self.session.ready(mode)
        if not self.unlocked.get(): raise ValueError('请先勾选整车页的本次运动解锁')
        self.session.start_lease(float(self.duration.get()) if seconds is None else seconds,source)

    def apply_geometry(self):
        self.session.ready(1)
        payload=b'\x10'+vp.geometry(v.get() for v in self.geometry_vars)
        self.session.request(payload)

    def apply_limits(self):
        self.session.ready(1)
        self.session.request(b'\x21'+vp.limits([v.get() for v in self.lower],[v.get() for v in self.upper]))

    def drive(self):
        s=self.session.ready(0)
        if not s['geometry_valid']: raise ValueError('底盘几何参数未配置')
        values=vp.floats((self.vx.get(),self.wz.get()),2)
        self.movement(0,source='chassis')
        self.session.request(b'\x11'+struct.pack('<II2f',s['epoch'],self.session.next_token(),*values),timeout=.22)

    def enable_wheels(self, enabled):
        if not enabled:
            # 失能统一走STOP，过期状态也可停止，且不复用STOP前的控制纪元。
            self.stop()
            return
        s=self.session.ready()
        self.movement(source='chassis')
        self.session.request(b'\x12'+struct.pack('<IB',s['epoch'],enabled),timeout=.22)

    def home(self):
        mask=int(self.home_mask.get(),0)
        if not 1 <= mask <= 63: raise ValueError('回零 mask 1~0x3f')
        if not messagebox.askyesno('机械臂回零','确认各轴回零方向、硬件限位及工作空间已检查？',parent=self.app): return
        self.movement(1,source='arm')
        self.session.request(bytes([0x23,mask]),timeout=.22)

    def move_arm(self):
        s=self.session.ready(0)
        if not self.arm or time.monotonic()-self.arm_at > .5:
            self.session.request(b'\x24');raise ValueError('请先读取新鲜机械臂状态，再点击执行')
        a=self.arm
        if not(a['online'] and a['synced'] and a['homed']==63 and a['limits'] and not a['fault']): raise ValueError('机械臂在线、同步、六轴归零和限位门禁尚未全部通过')
        if not self.app.f407_pc_sync_valid or time.monotonic()-self.sync_good_at > 2:
            raise ValueError('PC↔F407 时间同步尚未有效/已过期')
        duration=int(self.arm_duration.get(),0)
        execute=int(time.perf_counter_ns()//1000+self.app.f407_minus_pc_us)+200000
        payload=vp.arm_target(s['epoch'],self.session.next_token(),execute,duration,[v.get() for v in self.targets])
        self.movement(0,seconds=duration/1000+.7,source='arm')
        self.session.request(payload,timeout=.22)

    def ping_arm(self):
        self.session.ready(1)
        node=int(self.native_node.get(),0)
        if not 1<=node<=6:raise ValueError('关节地址1~6')
        raw=bytes([0xC5,node,0x20,(0xC5+node+0x20)&255,0x5C])
        self.session.request(bytes([0x25,node,5])+raw)

    def raw_arm(self):
        node=int(self.native_node.get(),0)
        if not 1 <= node <= 6: raise ValueError('机械臂节点 1~6')
        raw=vp.native_packet(bytes.fromhex(self.native.get()),node)
        self.session.ready(1)
        if len(raw)!=5 or raw[2] not in READ_FUNCTIONS: raise ValueError('机械参数未确定，仅允许21种只读查询')
        self.session.request(bytes([0x25,node,len(raw)])+raw)

    def subscribe(self):
        s=self.session.ready()
        mask=int(self.telemetry_mask.get(),0);period=int(self.telemetry_period.get(),0)
        if not 0 <= mask <= 7 or not (period==0 or (10 if s['mode']==1 else 20)<=period<=1000): raise ValueError('mask 0~7；周期 DEBUG 10~1000，其他20~1000；0=关闭')
        self.session.request(b'\x20'+struct.pack('<BH',mask,period))

    def save_config(self):
        self.session.ready(2)
        flags=int(self.config_geometry.get()) | (int(self.config_limits.get())<<1)
        blob=vp.config_blob([v.get() for v in self.geometry_vars],[v.get() for v in self.lower],[v.get() for v in self.upper],flags)
        if messagebox.askyesno('持久配置','确认覆盖 F407 内部 Flash 配置？未勾选的模块将被标记为未配置。',parent=self.app): self.session.request(b'\x31'+blob,timeout=10)

    def reset_node(self,node):
        self.session.ready(2)
        if messagebox.askyesno('节点复位',f'确认复位 103-{node}？BOOT0 保持低电平。',parent=self.app): self.session.request(bytes([0x50,node]))

    def open_upgrade(self):
        self.app.main_tabs.select(self.app.t_firmware)


    def stage_image(self):
        from firmware_update import read_image
        # 本地文件/目标先验证，空路径不得当成当前目录读取；版本只来自已验证尾标。
        package=read_image(self.image_path.get(),int(self.image_target.get()[0]))
        self.image_version.set(str(package['version']))
        self.session.ready(2)
        if messagebox.askyesno('候选镜像暂存','确认覆盖现有候选镜像？此操作不激活固件。',parent=self.app):
            self.session.begin_stage(package['image'],package['target'],package['version'])


    def start_record(self):
        path=filedialog.asksaveasfilename(defaultextension='.jsonl',filetypes=[('Telemetry','*.jsonl')],parent=self.app)
        if path:self.inbox.start_record(path)

    def connected(self):
        self.versions.reset(connected=True)
        self.version_text.set(self.versions.text())
        self.session.disconnect()
        self.online=True
        if "motor_ui" in self.app.__dict__:self.app.motor_ui.__dict__.setdefault("debug_cache",{}).clear();self.app.motor_ui.__dict__.pop("manual_read_until",None)
        if "drive_ui" in self.app.__dict__:self.app.drive_ui.probing=False
        self.arm_diag_until=0;self.arm_diag.set('等待新的103-2诊断')
        # 重连先清显示缓存；连接代次与下位机 boot_id 是两个不同的失效边界。
        self.inbox.drain();self.snapshots.clear()
        self.can_packet_seq=None;self.can_loss_seen=self.inbox.drained_can_generation;self.app.__dict__.get('motor_rx_streams',{}).clear()
        self.arm_record_boot=None;self.arm_retired_boots=set();self.arm_record_stamp=0
        self.arm=None;self.arm_at=0;self.sync_good_at=0
        self.poll_at=time.monotonic()+.5
        self.session.request(b'\1')

    def disconnected(self):
        self.versions.reset()
        self.version_text.set(self.versions.text())
        self.online=False
        if "motor_ui" in self.app.__dict__:self.app.motor_ui.__dict__.setdefault("debug_cache",{}).clear();self.app.motor_ui.__dict__.pop("manual_read_until",None)
        if "drive_ui" in self.app.__dict__:self.app.drive_ui.probing=False
        self.arm_diag_until=0;self.arm_diag.set('连接已断开；同步状态未知')
        self.put(self.arm_data,'连接已断开；电机数据已失效')
        self.session.disconnect();self.inbox.stop_record();self.inbox.drain()
        self.snapshots.clear();self.arm=None;self.sync_good_at=0
        self.can_packet_seq=None;self.app.__dict__.get('motor_rx_streams',{}).clear()
        self.unlocked.set(False);self.state.set('连接已断开；数据已失效')

    def legacy_motion_guard(self, repeating=False):
        """四电机共用运动门禁；重复帧只校验原租约，不续期或自动新建租约。"""
        try:
            if repeating:
                drained = self.app.drain_serial_frames()
                if drained: self.session.tick()
                else: self.session.tick(defer_response_timeouts=True)
            if self.session._check_lease(self.session.clock()):
                raise ValueError('运行上限/界面停顿/状态过期；请重新确认后启动')
            status = self.session.ready(1)
            if status['fatal'] or status['motion_flags'] & 2:
                raise ValueError('设备故障或运动锁定，禁止电机动作')
            if not self.app.motor_armed.get() or not self.unlocked.get():
                raise ValueError('四电机运动需要同时勾选两个解锁')
            firmware = self.__dict__.get('firmware')
            if firmware is not None and firmware.flow.busy:
                raise ValueError('固件操作未结束，禁止电机动作')
            if repeating:
                if self.session.lease_source != 'legacy' or not self.session.lease_until:
                    raise ValueError('本次电机运行租约已失效，不自动恢复')
            elif self.session.lease_source != 'legacy':
                seconds = float(self.duration.get())
                if not 1 <= seconds <= 120:
                    raise ValueError('本次电机运行上限须为1~120秒')
                self.movement(1, seconds=seconds, source='legacy')
            elif not self.session.lease_until:
                raise ValueError('本次电机运行租约已失效，请先停止')
        except (ValueError, RuntimeError):
            self.session.halt('四电机运动门禁撤销，不自动续跑', send_stop=True)
            raise

    def legacy_guard(self, cmd, payload):
        """IMU直连和电机只读保留；电机写入/运动不得因状态缺失绕过门禁。"""
        if cmd==0x20 and payload and payload[0] in (2,3):self.session.ready(1)
        if cmd==0x10:
            if self.session.status is None:
                mutates=bool(payload) and (payload[0] in (1,3,4,7,8) or payload[0] in (11,12) and (len(payload)<2 or payload[1]!=0))
                if mutates and 'run_mode' in self.app.__dict__ and self.app.run_mode.get()!='DEBUG':raise ValueError('WIT直连配置/校准只在DEBUG允许')
                return
            self.session.ready(1)
            if payload and payload[0] in (1,3,4,7,8,11,12):
                self.session.halt('IMU 配置/校准已释放运动控制',send_stop=True)
        if cmd!=0x30 or not payload: return
        sub=payload[0]
        read=(sub in (1,5) and len(payload)==1)
        stop=(sub==3 and len(payload)==2 and payload[1] in (1,2,3))
        fn=None
        if sub in (4,6) and len(payload)> (4 if sub==4 else 8):
            fn=payload[4 if sub==4 else 8]
            read=0x20<=fn<=0x3F or fn==0x6F
            stop=fn==0xFC or (fn==0xFA and payload[5 if sub==4 else 9]==1)
        if stop:
            self.session.halt('旧电机页停止',send_stop=True);return
        if read:return
        # Config writes still require DEBUG; commands that can move need both unlocks.
        moving=(sub==2 or (sub==3 and payload[1]==0) or
                fn is not None and (0xE0<=fn<=0xF7 or fn in (0x01,0x92,0xFA)))
        if moving:
            self.legacy_motion_guard()
        else:
            self.session.ready(1)

    def event(self, kind, value):
        firmware = self.__dict__.get('firmware')
        if firmware is not None: firmware.event(kind, value)
        if kind=='halt':
            route=self.app.__dict__.get('route_ui')
            if route is not None:route.revoked(str(value))
            self.clear_legacy_motion()
            self.result.set(str(value))
        elif kind=='stage': self.stage_status.set(value)
        elif kind=='timeout':
            # 状态超时不关闭只读恢复轮询；运动仍由ready/租约保持锁定。
            self.result.set(f'子命令 0x{value:02X} 超时；不自动重发控制')
        elif kind=='response':
            sub,p,error=value
            if error:
                self.result.set(f'0x{sub:02X}: {error}')
                if sub==1 and str(error).startswith('固件不支持 CMD40'):self.online=False
                return
            if sub not in (1,5,0x24): self.result.set(f'0x{sub:02X} 已确认'+('（仅排队，非执行完成）' if sub in (0x22,0x23,0x25) else ''))
            if sub==1:
                self.online=True
                s=self.session.status
                # receive先执行请求回调；升级准备回调可能已STOP并撤下此旧状态。
                # 只等新查询，不复活旧模式，也不把正常撤权当串口异常。
                if s is None:
                    self.state.set('旧状态已撤下，等待STOP后的新状态')
                    return
                if 'drive_ui' in self.app.__dict__:self.app.refresh_profile()
                self.state.set(f"{vp.MODES[s['mode']]} | build {s['build']} | epoch {s['epoch']} | lease {s['lease']} | fatal 0x{s['fatal']:X} | ARM 在线/同步/归零 {s['arm_online']}/{s['arm_synced']}/0x{s['arm_homed']:02X}")
                self.put(self.diagnostics,json.dumps(s,ensure_ascii=False,indent=2)+'\nstack_words 单位为32位字，不是字节')
            elif sub==0x24:
                self.arm=vp.decode_arm(p);self.arm_at=self.session.response_received_at
                self.versions.arm_status(self.arm, self.response_rx_us / 1e6)
                if self.session.lease_source=='arm' and (not self.arm['online'] or not self.arm['synced'] or self.arm['fault']):
                    self.session.halt('机械臂离线/同步丢失/故障',send_stop=True)
                self.arm_text.set(json.dumps({k:v for k,v in self.arm.items() if k not in ('q','dq')},ensure_ascii=False))
                for i in range(6):self.actual[i].set('未标定 / 无效' if self.arm['fault'] & 0x40 else f"{self.arm['q'][i]:+.5f} / {self.arm['dq'][i]:+.5f}")
            elif sub==0x27:
                diag=decode_diagnostics(p);current=time.perf_counter_ns()//1000
                self.versions.arm_diagnostic(diag, self.response_rx_us / 1e6)
                self.arm_diag_until=diagnostic_deadline(getattr(self,'response_rx_us',current),current)
                self.arm_diag.set('最近诊断快照：'+json.dumps(diag,ensure_ascii=False) if self.arm_diag_until else '诊断回复已过期；同步状态未知')
            elif sub==0x26:
                self.arm_text.set('无原始回包' if len(p)==2 else f'最近原始回包 F407接收us={struct.unpack_from("<Q",p,2)[0]}：{p[10:].hex(" ")}（缓存快照，非新事务完成）')
            elif sub==0x45:
                state,current,pending,attempts,backup,size,crc=struct.unpack_from('<7I',p,2)
                self.flash_text.set(f'F407 启动状态={state}（0已确认/5试启动）；当前版本={current}；候选版本={pending}；尝试={attempts}；备份版本={backup}；应用长度={size}；CRC={crc:08X}')
            elif sub==0x30:self.flash_text.set(json.dumps(vp.decode_flash(p),ensure_ascii=False))
            elif sub==0x32:
                if len(p)==2:self.flash_text.set('Flash 尚无有效配置')
                else:
                    cfg=vp.decode_config(p[2:])
                    self.config_geometry.set(bool(cfg['flags']&1));self.config_limits.set(bool(cfg['flags']&2))
                    for vars_,key in ((self.geometry_vars,'geometry'),(self.lower,'lower'),(self.upper,'upper')):
                        for var,x in zip(vars_,cfg[key]):var.set(f'{x:g}')
                    self.flash_text.set(f"读取配置 flags={cfg['flags']}；未激活的参数块不会被固件采用")

    @staticmethod
    def put(widget,text):
        widget.configure(state='normal');widget.delete('1.0','end');widget.insert('end',text);widget.configure(state='disabled')

    def invalidate_can_stream(self,reason):
        self.app.__dict__.get('motor_rx_streams',{}).clear();self.can_stream_losses=getattr(self,'can_stream_losses',0)+1
        self.app.motor_ui.__dict__.setdefault('debug_cache',{}).clear()
        for v in self.app.motor_ui.outputs.values():v.set('--')
        self.app.motor_ui.status_var.set(reason)
    def telemetry(self, stamp, p):
        if p and p[0]==8:
            from odometry_live import receive
            receive(self.app,stamp,p);return
        if p and p[0]==7:
            from drive_ui import render_compact
            try:render_compact(self.app,stamp,p)
            except (ValueError,struct.error) as exc:self.result.set(str(exc))
            return
        try:d=vp.decode_telemetry(p)
        except (ValueError,struct.error) as exc:
            self.result.set(str(exc));return
        if d['topic']==3:
            age=time.perf_counter_ns()//1000-stamp
            if not self.session.status or self.session.status['mode']!=1 or not 0<=age<=250000:
                self.invalidate_can_stream('CAN分片过期/模式改变，等待完整新回复');return
            previous=getattr(self,'can_packet_seq',None)
            if self.session.status['caps']&0x200:
                if previous is not None and p[3]!=(previous+1)&255:
                    self.invalidate_can_stream('CAN包序号不连续，已清除半包')
                self.can_packet_seq=p[3]
            for record in d['records']:self.app.motor_feed_protocol_bytes(bytes.fromhex(record['data']),record['can_id'])
        topic=d['topic'];key=(topic,d.get('register',0)) if topic!=6 else (6,d['node'],d['function'])
        d['pc_rx_us']=stamp
        # 接收年龄只描述 PC 收到帧后的时间；采样年龄另需有效的下位机到 PC 时钟映射。
        d['pc_display_age_ms']=(time.perf_counter_ns()//1000-stamp)/1000
        aligned = bool(d.get('sample_us')) and bool(d.get('synced', d.get('valid', False)))
        if aligned and self.app.f407_pc_sync_valid and time.monotonic()-self.sync_good_at<2:
            d['pc_sample_age_ms']=(time.perf_counter_ns()//1000-(d['sample_us']-self.app.f407_minus_pc_us))/1000
        elif 'sample_us' in d:
            d['pc_sample_age_ms']=None
        if topic==6:
            old_boot=getattr(self,'arm_record_boot',None)
            retired=getattr(self,'arm_retired_boots',set())
            # boot_id 是身份而非可排序时间；已经退役的身份及倒序接收记录不得恢复。
            if d['boot_id'] in retired or stamp < getattr(self,'arm_record_stamp',0):return
            if old_boot is not None and old_boot!=d['boot_id']:
                if len(retired)>=64:
                    self.result.set('启动代次记录已满，请重连后重新确认节点');return
                retired.add(old_boot)
                self.snapshots={k:v for k,v in self.snapshots.items() if k[0]!=6}
            self.arm_retired_boots=retired
            self.arm_record_boot=d['boot_id'];self.arm_record_stamp=stamp
        self.snapshots[key]=d
        if topic==4 and p[3]==0x90 and p[12]==0:
            context=('jy_live_main',) if p[15]==0x34 else ('jy_live_q',)
            self.app.handle_jy_response(0,p[12:],context)
        elif topic==5 and p[12:14]==b'\0\x09':
            # Rendering an unsolicited sample must not consume a polled transaction.
            pending, seq = self.app.pose_request_pending, self.app.pose_pending_seq
            try:self.app.update_pose_view(p[12:])
            finally:self.app.pose_request_pending, self.app.pose_pending_seq = pending, seq

    def tick(self):
        try:
            # 即使本50ms回调先于20ms串口poll运行，也先消费已收回复，不误删及时事务。
            drained = self.app.drain_serial_frames()
            now=time.monotonic()
            self.app.f407_check_sync_freshness(now)
            if drained: self.session.tick()
            else: self.session.tick(defer_response_timeouts=True)
            gateway_fresh = (self.online and self.session.status is not None and
                             0 <= now-self.session.status_at <= 1.5)
            # 上传/安装期间不插入额外版本查询；状态过期或断开即撤下旧版本。
            firmware = self.__dict__.get('firmware')
            paused = self.session.stage is not None or self.session.transition or bool(
                firmware is not None and firmware.flow.transferring)
            self.versions.tick(gateway_fresh, paused=paused)
            text = self.versions.text(gateway_fresh)
            if self.version_text.get() != text: self.version_text.set(text)
            if firmware is not None: firmware.tick()
            if self.arm_diag_until and time.perf_counter_ns()//1000>=self.arm_diag_until:
                self.arm_diag_until=0;self.arm_diag.set('103-2诊断已过期；同步状态未知')
            if self.session.lease_until:
                if not self.unlocked.get() or self.session.lease_source=='legacy' and not self.app.motor_armed.get():
                    self.session.halt('运动解锁已撤销',send_stop=True)
            # 允许在首个状态超时/切换确认丢包后继续低频只读查询，避免永久卡在未确认。
            if self.online and self.app.ser and self.app.ser.is_open:
                if self.session.status is None or now-self.session.status_at>1.5:
                    self.state.set('整车状态已过期；新运动已锁定，等待有效状态响应')
                if now>=self.poll_at:
                    self.poll_at=now+.5
                    if not self.session.has(1):self.session.request(b'\1')
                    # 103-2仅保留接口，不在后台反复查询未部署的六轴模块。
                if now>=self.sync_at:
                    self.sync_at=now+.5
                    if not self.app.f407_pc_sync_pending:self.app.f407_request_time_sync()
                if self.app.f407_pc_sync_pending and now-self.app.f407_pc_sync_since>.5:
                    self.app.pending.pop(self.app.f407_pc_sync_seq,None)
                    self.app.f407_pc_sync_pending=False
                    self.app.f407_pc_sync_valid=False
            if now>=self.render_at:
                self.render_at=now+.033
                batch=self.inbox.drain()
                generation=self.inbox.drained_can_generation
                if generation!=getattr(self,'can_loss_seen',0):
                    self.can_loss_seen=generation;self.invalidate_can_stream('CAN接收FIFO溢出，已清除半包')
                for token,stamp,p in batch:
                    # 连接 token 仅过滤断开前的帧，不保证同一连接内的 boot 代次顺序。
                    if token==self.app.serial_open_token:self.telemetry(stamp,p)
                if (self.snapshots or self.inbox.record_error) and self.app.main_tabs.select()==str(self.frame):
                    text=f'接收 {self.inbox.received} | 显示合并 {self.inbox.replaced} | 记录丢弃 {self.inbox.record_drops} | 记录错误 {self.inbox.record_error or "无"}\n'
                    text+='每个快照保留接收时间；停止更新后不代表数据仍新鲜。\n'
                    arm_lines=['六电机完整读数：各项独立更新；系统参数250ms、慢速参数10s后标为过期。']
                    for d in self.snapshots.values():
                        d['pc_display_age_ms']=(time.perf_counter_ns()//1000-d['pc_rx_us'])/1000
                        if 'pc_sample_age_ms' in d:
                            aligned = bool(d.get('sample_us')) and bool(d.get('synced',d.get('valid',False)))
                            d['pc_sample_age_ms'] = ((time.perf_counter_ns()//1000-(d['sample_us']-self.app.f407_minus_pc_us))/1000
                                                     if aligned and self.app.f407_pc_sync_valid and now-self.sync_good_at<2 else None)
                        if d['topic']==6 and d['node']==int(self.arm_view.get()):
                            # 各电机字段独立过期；“最近收到”不等同于电机内部刚完成采样。
                            age=d['pc_display_age_ms'];ttl=250 if d['function']==0x31 else 10000
                            freshness='过期' if age>ttl else '最近收到'
                            arm_lines.append(f"J{d['node']} {d['function_name']} | {freshness} {age:.0f}ms | {d['clock_source']} | {d['result']}\n"+json.dumps(d['fields'],ensure_ascii=False))
                        if d['topic']!=6:text+=json.dumps(d,ensure_ascii=False,indent=2)+'\n'
                    text+='机械臂电机缓存项数：'+str(sum(k[0]==6 for k in self.snapshots))+'；明细见六轴机械臂页。\n'
                    self.put(self.telemetry_text,text)
                    self.put(self.arm_data,'\n'.join(arm_lines))
        except ReadDeferred:
            pass  # 只读轮询让路，不撤销仍正常的控制租约。
        except Exception as exc:
            self.app._handle_application_failure('整车轮询', exc)
        try:
            if 'drive_ui' in self.app.__dict__: self.app.refresh_profile()
        except Exception as exc:
            self.app._handle_application_failure('模式显示', exc)
        self.app.after(20,self.tick)
