"""只统计已经验证的融合测量；不打开串口、不发运动或编码器清零命令。"""
from dataclasses import dataclass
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
    所有调用由Tk线程串行完成；本类不创建线程/定时器或永久文件。
    """
    MAX_AGE_US = 250_000

    def __init__(self, max_speed_mps=1.0, max_rate_rads=10.0):
        if not (math.isfinite(max_speed_mps) and 0 < max_speed_mps <= 10 and
                math.isfinite(max_rate_rads) and 0 < max_rate_rads <= 10):
            raise ValueError('记录速度/角速度边界无效')
        self.max_speed = max_speed_mps
        self.max_rate = max_rate_rads
        self.connection = None
        self.recording = False
        self.clear_required = False
        self.clear(0)

    def clear(self, stamp=None):
        """只清PC这一份统计；若正在记录，下一有效样本重新建基准。"""
        self.boundary_pc_us = now_us() if stamp is None else stamp
        self.distance_m = self.dx_m = self.dy_m = self.heading_rad = self.duration_s = 0.0
        self.origin_yaw = None
        self.source_identity = None
        self.last_source_us = self.last_source_pc_us = None
        self.previous = None
        self.have_data = False
        self.clear_required = False
        self.status = '已清零，等待有效里程数据' if self.recording else '未记录；点击开始记录'

    def start(self, stamp=None):
        if self.clear_required:
            self.status = '里程来源已重置，请先清零再开始记录'
            return False
        if self.recording:
            return False
        self.boundary_pc_us = now_us() if stamp is None else stamp
        self.previous = None
        self.recording = True
        self.status = '记录中：等待新的有效融合里程数据'
        return True

    def stop(self, reason='记录已停止，统计已保留；再次开始可续记'):
        self.recording = False
        self.previous = None
        self.status = reason

    def bind_connection(self, connection):
        if connection != self.connection:
            if self.recording:
                self.stop('连接已变化，记录停止；重新开始不会计入断线期间的路程')
            self.connection = connection

    def tick(self, stamp=None):
        stamp = now_us() if stamp is None else stamp
        if self.recording and self.previous is not None and stamp-self.previous.source_pc_us > self.MAX_AGE_US:
            self.stop('融合里程数据已过期，记录停止；恢复后请重新开始')

    def feed(self, s, stamp=None):
        """接入点，不负责解码未知协议；缺源/旧队列不会生成距离。"""
        stamp = now_us() if stamp is None else stamp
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
            self.stop('融合数据格式/数值异常，记录停止；统计已保留')
            return False
        if not s.valid or not s.continuous:
            self.stop('融合里程数据无效/断段，记录停止；统计已保留')
            return False
        identity = (s.boot, s.epoch)
        if self.source_identity is not None and identity != self.source_identity:
            self.stop('设备重启或里程起点变化，记录停止；请清零后重新开始')
            self.clear_required = True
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
            if (dt > self.MAX_AGE_US/1e6 or pc_dt > self.MAX_AGE_US/1e6 or
                    abs(dt-pc_dt) > max(.005, dt*.05) or path < 0 or
                    path > self.max_speed*dt+.02 or chord > self.max_speed*dt+.02 or
                    chord > path+.02 or abs(angle(s.yaw_rad-p.yaw_rad)) > self.max_rate*dt+.05):
                self.stop('融合数据跳变/采样间隔过长，记录停止；不跨断段补算路程')
                return False
            c, sn = math.cos(self.origin_yaw), math.sin(self.origin_yaw)
            self.dx_m += c*dx+sn*dy
            self.dy_m += -sn*dx+c*dy
            self.distance_m += path
            self.duration_s += dt
        if self.origin_yaw is None:
            self.origin_yaw = s.yaw_rad
        self.heading_rad = angle(s.yaw_rad-self.origin_yaw)
        self.previous = s
        self.source_identity = identity
        self.last_source_us, self.last_source_pc_us = s.source_us, s.source_pc_us
        self.have_data = True
        self.status = '记录中：仅统计有效融合数据；停止记录不会停车'
        return True

    @property
    def displacement_m(self):
        return math.hypot(self.dx_m, self.dy_m)


class OdomRecordingPanel:
    """小车移动页三按钮，无第二串口、无运动授权、无编码器清零。"""
    def __init__(self, app, parent, auto_pack=True):
        import tkinter as tk
        from tkinter import ttk
        self.app = app
        self.start_pending=False; self.start_generation=0; self.pending_connection=None
        self.model = OdomRecording()
        self.frame = ttk.LabelFrame(parent, text='行驶记录 · EKF融合里程计')
        if auto_pack: self.frame.pack(fill='x', padx=18, pady=4)
        row = ttk.Frame(self.frame); row.pack(fill='x', padx=6, pady=2)
        self.start_button = ttk.Button(row, text='开始记录', width=9, command=self.start)
        self.stop_button = ttk.Button(row, text='停止记录', width=9, command=self.stop)
        self.clear_button = ttk.Button(row, text='清零', width=9, command=self.clear)
        for button in (self.start_button, self.stop_button, self.clear_button):
            button.pack(side='left', padx=3)
        self.status = tk.StringVar(master=self.frame)
        self.values = tk.StringVar(master=self.frame)
        ttk.Label(self.frame, textvariable=self.status, wraplength=380, width=49).pack(anchor='w', padx=9)
        ttk.Label(self.frame, textvariable=self.values).pack(anchor='w', padx=9, pady=1)
        ttk.Label(self.frame, text='记录停止不停车 · 清零只清PC统计').pack(anchor='w', padx=9, pady=1)
        self.refresh()

    def connection(self):
        ser = getattr(self.app, 'ser', None)
        return getattr(self.app, 'serial_open_token', None) if ser is not None and ser.is_open else None

    def start(self):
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
        if self.start_pending and self.pending_connection!=self.connection():
            self.start_generation+=1;self.start_pending=False
            self.model.status='连接已变化，已取消本次记录准备'
        self.model.bind_connection(self.connection())
        self.model.tick()
        m = self.model
        text = (f'累计 {m.distance_m:.3f} m   净位移 {m.displacement_m:.3f} m   有效 {m.duration_s:.1f} s\n'
                f'X {m.dx_m:+.3f} m   Y {m.dy_m:+.3f} m   航向 {math.degrees(m.heading_rad):+.1f}°')
        if self.values.get() != text: self.values.set(text)
        if self.status.get() != m.status: self.status.set(m.status)
        start_state = 'disabled' if m.recording or m.clear_required or self.start_pending else 'normal'
        stop_state = 'normal' if m.recording or self.start_pending else 'disabled'
        if str(self.start_button['state']) != start_state: self.start_button.configure(state=start_state)
        if str(self.stop_button['state']) != stop_state: self.stop_button.configure(state=stop_state)
