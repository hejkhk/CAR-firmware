"""只统计已经验证的融合测量；不打开串口、不发运动或编码器清零命令。"""
from dataclasses import dataclass, asdict
from collections import deque
import math
import time


def now_us():
    return time.perf_counter_ns() // 1000


def angle(a):
    return math.atan2(math.sin(a), math.cos(a))


@dataclass(frozen=True)
class OdomSample:
    # 由生产协议解码/对时层提供；source_pc_us是真实源时刻的映射，不是UI当前时间。
    connection: int
    boot: int
    epoch: int
    source_us: int
    source_pc_us: int
    received_pc_us: int
    x_m: float
    y_m: float
    yaw_rad: float
    path_m: float
    valid: bool = True
    continuous: bool = True


class OdomRecording:
    """开始/继续、停止和本地清零。暂停期间的位移不计入记录。

    坐标旋转到本次记录初始车头；累计位移只相加记录段内的位移，段间不连线。
    相对航向是当前相对首次记录的朝向，不是累计转圈计数。
    模型由Tk线程串行调用；可选event_sink异步写分段日志，模型不执行磁盘I/O。
    """
    MAX_AGE_US = 250_000

    def __init__(self, max_speed_mps=1.0, max_rate_rads=10.0):
        if not (math.isfinite(max_speed_mps) and 0 < max_speed_mps <= 10 and
                math.isfinite(max_rate_rads) and 0 < max_rate_rads <= 10):
            raise ValueError('记录速度/角速度边界无效')
        self.max_speed = max_speed_mps
        self.max_rate = max_rate_rads
        self.event_sink = None
        self.events = deque(maxlen=256)
        self.segment_id = 1
        self.break_logged = False
        self.segment_base_distance = self.segment_base_duration = 0.0
        self.connection = None
        self.recording = False
        self.clear_required = False
        self.clear(0)

    def clear(self, stamp=None):
        """只清PC这一份统计；若正在记录，下一有效样本重新建基准。"""
        self.rearm_required = bool(getattr(self, 'rearm_required', False) or
                                   self.clear_required and not getattr(self, 'transport_break', False))
        self.transport_break = self.gap_skipped = False
        if getattr(self, 'have_data', False):
            self.emit_event('CLEAR', distance_m=self.distance_m, duration_s=self.duration_s)
            self.segment_id += 1
        self.break_logged = False
        self.segment_base_distance = self.segment_base_duration = 0.0
        self.boundary_pc_us = now_us() if stamp is None else stamp
        self.distance_m = self.dx_m = self.dy_m = self.heading_rad = self.duration_s = 0.0
        self.origin_yaw = None
        self.source_identity = None
        self.last_source_us = self.last_source_pc_us = None
        self.previous = None
        self.have_data = False
        self.clear_required = False
        self.status = '已清零，等待有效里程数据' if self.recording else '未记录；点击开始记录'

    def emit_event(self, kind, **fields):
        event = dict(event=kind, segment=self.segment_id, pc_us=now_us(), **fields)
        self.events.append(event)
        if self.event_sink is not None:
            self.event_sink(event)

    def break_segment(self, reason, *, transport_only=False):
        # BREAK只封存已知量；缺测期间的位移/转角不填零，也不连线。
        if not self.break_logged:
            self.emit_event('BREAK', reason=reason, identity=self.source_identity,
                            distance_m=self.distance_m-self.segment_base_distance,
                            duration_s=self.duration_s-self.segment_base_duration,
                            total_distance_m=self.distance_m, x_m=self.dx_m, y_m=self.dy_m)
            self.break_logged = True
        # 异常封段只写BREAK，不再混写表示用户主动暂停的PAUSE。
        self.transport_break = transport_only and (not self.clear_required or self.transport_break)
        self.recording = False
        self.previous = None
        self.status = reason
        self.clear_required = True

    def begin_segment(self, sample, stamp):
        # 先以同一生产校验器验证锚点，坏样本不得先清掉旧段坐标。
        probe = OdomRecording(self.max_speed, self.max_rate)
        probe.bind_connection(self.connection); probe.start(sample.source_pc_us)
        if not probe.feed(sample, stamp):
            return False
        self.break_segment('显式新建记录段；跨段位移未知')
        self.segment_id += 1
        self.segment_base_distance = self.distance_m
        self.segment_base_duration = self.duration_s
        self.dx_m = self.dy_m = self.heading_rad = 0.0
        self.origin_yaw = None
        self.source_identity = None
        self.last_source_us = self.last_source_pc_us = None
        self.previous = None
        self.have_data = False
        self.clear_required = self.break_logged = self.transport_break = False
        self.rearm_required = False
        self.recording = False
        self.start(sample.source_pc_us)
        return self.feed(sample, stamp)

    def start(self, stamp=None):
        if self.clear_required:
            self.status = '记录已断段，请新建记录段，或清零后重新开始'
            return False
        if self.recording:
            return False
        self.boundary_pc_us = now_us() if stamp is None else stamp
        self.previous = None
        self.recording = True
        self.status = '记录中：等待新的有效融合里程数据'
        self.emit_event('RECORD_START', boundary_pc_us=self.boundary_pc_us)
        return True

    def stop(self, reason='记录已停止，统计已保留；再次开始可续记'):
        if self.recording:
            self.emit_event('PAUSE', reason=reason)
        self.recording = False
        self.previous = None
        self.status = reason

    def bind_connection(self, connection):
        if connection != self.connection:
            if self.recording or self.have_data:
                self.break_segment('连接已变化；旧段封存，请新建记录段，或清零后重新开始')
            self.connection = connection

    def tick(self, stamp=None):
        stamp = now_us() if stamp is None else stamp
        if self.recording and self.previous is not None and stamp-self.previous.source_pc_us > self.MAX_AGE_US:
            self.break_segment('上位机未收到新鲜里程数据；旧段封存，请新建记录段或清零',
                               transport_only=True)

    def feed(self, s, stamp=None, *, passive_gap=False):
        """接入点，不负责解码未知协议；缺源/旧队列不会生成距离。"""
        stamp = now_us() if stamp is None else stamp
        self.gap_skipped = False
        if not self.recording or not isinstance(s, OdomSample):
            return False
        integers = (s.connection, s.boot, s.epoch, s.source_us, s.source_pc_us, s.received_pc_us)
        if (any(type(v) is not int or not 0 <= v < 2**64 for v in integers) or
                not s.boot or not s.source_us or s.connection != self.connection):
            return False
        # 前后端时钟域必须明确：源映射早于点击开始/清零的包，即使晚到也不能入账。
        if (s.source_pc_us < self.boundary_pc_us or
                not 0 <= stamp-s.received_pc_us <= self.MAX_AGE_US or
                not 0 <= stamp-s.source_pc_us <= self.MAX_AGE_US or
                s.source_pc_us > s.received_pc_us):
            return False
        values = (s.x_m, s.y_m, s.yaw_rad, s.path_m)
        if (any(type(v) not in (int, float) or not math.isfinite(v) for v in values) or
                abs(s.yaw_rad) > math.pi+1e-5 or s.path_m < 0 or
                type(s.valid) is not bool or type(s.continuous) is not bool):
            self.break_segment('融合数据格式/数值异常；旧段封存，统计已保留')
            return False
        if not s.valid or not s.continuous:
            self.break_segment('融合里程数据无效/断段，记录停止；统计已保留')
            return False
        identity = (s.boot, s.epoch)
        if self.source_identity is not None and identity != self.source_identity:
            self.break_segment('设备重启或里程起点变化；请新建记录段，或清零后重新开始')
            return False
        if self.last_source_us is not None and (s.source_us <= self.last_source_us or
                                               s.source_pc_us <= self.last_source_pc_us):
            return False
        if self.previous is not None:
            p = self.previous
            dt = (s.source_us-p.source_us)/1e6
            pc_dt = (s.source_pc_us-p.source_pc_us)/1e6
            dx, dy, path = s.x_m-p.x_m, s.y_m-p.y_m, s.path_m-p.path_m
            chord = math.hypot(dx, dy)
            transport_gap = (dt > self.MAX_AGE_US/1e6 or pc_dt > self.MAX_AGE_US/1e6 or
                             abs(dt-pc_dt) > max(.005, dt*.05))
            if (path < 0 or
                    path > self.max_speed*dt+.02 or chord > self.max_speed*dt+.02 or
                    chord > path+.02 or abs(angle(s.yaw_rad-p.yaw_rad)) > self.max_rate*dt+.05):
                self.break_segment('融合数据跳变/采样间隔过长；旧段封存，不跨断段补算路程')
                return False
            if transport_gap and not passive_gap:
                self.break_segment('上位机里程接收间隔或时钟映射变化；旧段封存，不跨缺口统计',
                                   transport_only=True)
                return False
            c, sn = math.cos(self.origin_yaw), math.sin(self.origin_yaw)
            self.dx_m += c*dx+sn*dy
            self.dy_m += -sn*dx+c*dy
            if transport_gap:
                self.gap_skipped = True
            else:
                self.distance_m += path
                self.duration_s += dt
        if self.origin_yaw is None:
            self.origin_yaw = s.yaw_rad
            self.emit_event('SEGMENT', boot=s.boot, epoch=s.epoch, connection=s.connection,
                            source_us=s.source_us, origin_x=s.x_m, origin_y=s.y_m,
                            origin_yaw=s.yaw_rad, cross_segment_displacement=None)
        self.heading_rad = angle(s.yaw_rad-self.origin_yaw)
        self.previous = s
        self.source_identity = identity
        self.last_source_us, self.last_source_pc_us = s.source_us, s.source_pc_us
        self.have_data = True
        self.emit_event('SAMPLE', **asdict(s))
        self.status = '记录中：仅统计有效融合数据；停止记录不会停车'
        return True

    @property
    def displacement_m(self):
        return math.hypot(self.dx_m, self.dy_m)


class OdomRecordingPanel:
    """记录与显式新段入口，无第二串口、无运动授权、无编码器清零。"""
    def __init__(self, app, parent, auto_pack=True):
        import tkinter as tk
        from tkinter import ttk
        self.app = app
        self.start_pending=False; self.start_generation=0; self.pending_connection=None
        self.model = OdomRecording()
        from odometry_journal import OdomJournal
        self.journal = OdomJournal()
        self.journal_error_handled = False
        self.model.event_sink = self.journal.emit
        self.frame = ttk.LabelFrame(parent, text='行驶记录 · EKF融合里程计')
        if auto_pack: self.frame.pack(fill='x', padx=18, pady=4)
        row = ttk.Frame(self.frame); row.pack(fill='x', padx=6, pady=0)
        self.start_button = ttk.Button(row, text='开始记录', width=9, command=self.start)
        self.stop_button = ttk.Button(row, text='停止记录', width=9, command=self.stop)
        self.clear_button = ttk.Button(row, text='清零', width=9, command=self.clear)
        for button in (self.start_button, self.stop_button, self.clear_button):
            button.pack(side='left', padx=3)
        more = ttk.Frame(self.frame); more.pack(fill='x', padx=6, pady=0)
        self.segment_button = ttk.Button(more, text='新建记录段（保留旧段）', command=self.new_segment)
        self.segment_button.pack(side='left', padx=3)
        ttk.Button(more, text='日志位置', command=self.show_journal).pack(side='left', padx=3)
        ttk.Button(more, text='新开日志', command=self.new_journal).pack(side='left', padx=3)
        self.frame.bind('<Destroy>', self.close_journal, add='+')
        self.status = tk.StringVar(master=self.frame)
        self.values = tk.StringVar(master=self.frame)
        ttk.Label(self.frame, textvariable=self.status, wraplength=380, width=49).pack(anchor='w', padx=9)
        ttk.Label(self.frame, textvariable=self.values).pack(anchor='w', padx=9, pady=1)
        ttk.Label(self.frame, text='记录停止不停车 · 坐标为本段局部坐标').pack(anchor='w', padx=9, pady=1)
        self.refresh()

    def new_segment(self):
        if self.journal.error or self.journal.closed.is_set():
            self.model.status = '日志已停止，请先新开日志，再新建记录段'; self.refresh(); return
        self.model.bind_connection(self.connection())
        from odometry_live import start
        start(self, resegment=True); self.refresh()

    def show_journal(self):
        from tkinter import messagebox
        messagebox.showinfo('分段日志', str(self.journal.path)+'\n'+
                            (self.journal.error or 'JSONL：SEGMENT / SAMPLE / BREAK；新段之间不连线。'), parent=self.frame)

    def new_journal(self):
        from odometry_journal import OdomJournal
        old = self.journal
        # 先撤销在途记录准备并封存旧段；绝不清掉统计或重放运动指令。
        self.start_generation += 1; self.start_pending = False; self.segment_wait = None
        self.model.break_segment('更换日志；旧段保留，跨文件期间位移未知')
        old.close(wait=False)
        # 慢磁盘线程未退出前不反复创建线程；用户可在排空后再次点击。
        if old.worker is not None and old.worker.is_alive():
            self.model.status = '旧日志正在结束写入，请稍后再点新开日志；记录保持停止'
            self.refresh(); return
        self.journal = OdomJournal()
        self.journal_error_handled = False
        self.model.event_sink = self.journal.emit
        self.model.emit_event('JOURNAL_OPEN', previous_file=str(old.path), previous_error=old.error,
                              total_distance_m=self.model.distance_m, duration_s=self.model.duration_s,
                              cross_segment_displacement=None)
        self.model.status = '已请求新开日志；请点新建记录段恢复，旧统计保留'
        self.refresh()

    def close_journal(self, event):
        if event.widget == self.frame:
            self.start_generation += 1; self.start_pending = False
            self.journal.close(wait=False)

    def connection(self):
        ser = getattr(self.app, 'ser', None)
        return getattr(self.app, 'serial_open_token', None) if ser is not None and ser.is_open else None

    def start(self):
        if self.journal.error or self.journal.closed.is_set():
            self.model.status = '日志已停止，请先新开日志，再新建记录段'; self.refresh(); return
        self.model.bind_connection(self.connection())
        from odometry_live import start
        start(self); self.refresh()

    def stop(self):
        self.start_generation+=1;self.start_pending=False
        self.model.stop(); self.refresh()

    def clear(self):
        self.start_generation+=1;self.start_pending=False
        self.model.clear(); self.refresh()

    def invalidate_configuration(self):
        # 改轮向使当前采集符号失效；保留统计，取消在途准备，必须清零后重建。
        needs_clear=self.start_pending or self.model.recording or self.model.have_data
        self.start_generation+=1;self.start_pending=False
        self.model.stop('轮向设置已变化，记录停止；请确认轮向并清零后重新开始')
        self.model.clear_required=bool(needs_clear)
        self.refresh()

    def feed(self, sample):
        # 生产解码器通过cap/schema/身份/对时验证后调用，不接指令速度伪造的样本。
        self.model.bind_connection(self.connection())
        accepted = self.model.feed(sample)
        self.refresh()
        return accepted

    def refresh(self):
        from odometry_live import check_segment_wait
        check_segment_wait(self)
        if self.journal.error and not self.journal_error_handled:
            self.journal_error_handled = True
            self.start_generation+=1; self.start_pending=False; self.segment_wait=None
            self.model.break_segment(self.journal.error)
        if self.start_pending and self.pending_connection!=self.connection():
            self.start_generation+=1;self.start_pending=False
            self.model.status='连接已变化，已取消本次记录准备'
        self.model.bind_connection(self.connection())
        self.model.tick()
        m = self.model
        text = (f'累计 {m.distance_m:.3f} m   净位移 {m.displacement_m:.3f} m   有效 {m.duration_s:.1f} s\n'
                f'第{m.segment_id}段 X {m.dx_m:+.3f} m   Y {m.dy_m:+.3f} m   航向 {math.degrees(m.heading_rad):+.1f}°')
        if self.values.get() != text: self.values.set(text)
        if self.status.get() != m.status: self.status.set(m.status)
        log_stopped = bool(self.journal.error) or self.journal.closed.is_set()
        start_state = 'disabled' if m.recording or m.clear_required or self.start_pending or log_stopped else 'normal'
        stop_state = 'normal' if m.recording or self.start_pending else 'disabled'
        if str(self.start_button['state']) != start_state: self.start_button.configure(state=start_state)
        if str(self.stop_button['state']) != stop_state: self.stop_button.configure(state=stop_state)
        segment_state = 'disabled' if self.start_pending or log_stopped else 'normal'
        if str(self.segment_button['state']) != segment_state: self.segment_button.configure(state=segment_state)
