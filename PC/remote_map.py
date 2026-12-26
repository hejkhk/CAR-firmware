"""Passive, bounded view of validated F407 odometry. Never sends commands."""
from collections import deque
from itertools import groupby
import math
import tkinter as tk
from tkinter import ttk

from odometry_recording import OdomRecording, OdomSample, now_us


class RemoteTrace:
    MAX_POINTS = 6000
    PLOT_PERIOD_US = 100_000

    def __init__(self):
        self.model = OdomRecording()
        self.points = deque(maxlen=self.MAX_POINTS)
        self.last_plot_us = None
        self.trimmed = False
        self.stale = self.had_gap = False
        self.revision = 0

    def reset(self, stamp=None):
        # Local display only: no encoder/MCU reset, no journal reset or motion.
        connection = self.model.connection
        self.model = OdomRecording()
        self.model.bind_connection(connection)
        self.model.start(now_us() if stamp is None else stamp)
        self.points.clear()
        self.last_plot_us = None
        self.trimmed = False
        self.stale = self.had_gap = False
        self.revision += 1

    def bind(self, connection, stamp=None):
        if not self.model.have_data and not self.model.clear_required:
            # No baseline exists yet, so a connection change cannot bridge a gap.
            self.model.connection = connection
        else:
            self.model.bind_connection(connection)
        if connection is not None and not self.model.recording and not self.model.clear_required:
            self.model.start(now_us() if stamp is None else stamp)

    def feed(self, sample, stamp=None):
        # Production decoding already validates the envelope/time/identity.
        # A filter timestamp alone is not an origin: wait until both wheel and
        # gyro observations are valid. Valid samples of the same epoch may
        # resume display after a missing host packet, but not a device break.
        if (not self.model.have_data and not self.model.clear_required and
                isinstance(sample, OdomSample) and sample.valid is False and
                sample.continuous is True):
            return False
        accepted = self.model.feed(sample, stamp, passive_gap=True)
        if accepted:
            self.stale = False
            if self.model.gap_skipped:
                self.trimmed |= len(self.points) >= self.MAX_POINTS-1
                self.points.append(None)  # No edge across missing observations.
                self.had_gap = True
                self.last_plot_us = None
            if self.last_plot_us is None or sample.source_us-self.last_plot_us >= self.PLOT_PERIOD_US:
                self.trimmed |= len(self.points) == self.MAX_POINTS
                self.points.append((self.model.dx_m, self.model.dy_m))
                self.last_plot_us = sample.source_us
            self.revision += 1
        return accepted

    def tick(self, stamp=None):
        stamp = now_us() if stamp is None else stamp
        p = self.model.previous
        self.stale = p is not None and stamp-p.source_pc_us > self.model.MAX_AGE_US

    @property
    def pose(self):
        m = self.model
        return m.dx_m, m.dy_m, m.heading_rad


def screen_point(x, y, width, height, scale):
    """Local X forward/up, Y left; yaw positive turns counterclockwise."""
    return width/2-y*scale, height/2-x*scale


class RemoteMap:
    def __init__(self, parent):
        self.trace = RemoteTrace()
        self.frame = ttk.LabelFrame(parent, text='遥控地图 · F407 融合估计')
        self.frame.pack(fill='both', expand=True, padx=6, pady=4)
        self.status = tk.StringVar(value='连接后自动显示；等待有效融合里程计')
        self.metrics = tk.StringVar(value='累计路程 —    距起点 —\n相对航向 —    X — / Y —')
        ttk.Label(self.frame, textvariable=self.metrics, font=('Microsoft YaHei UI', 11, 'bold')).pack(anchor='w', padx=10, pady=7)
        row = ttk.Frame(self.frame); row.pack(fill='x', padx=6)
        ttk.Button(row, text='设为起点 / 清图', command=self.reset).pack(side='left', padx=3)
        ttk.Button(row, text='全览', width=5, command=lambda: self.zoom_to(1)).pack(side='left', padx=3)
        ttk.Button(row, text='＋', width=3, command=lambda: self.zoom_to(self.zoom*1.5)).pack(side='left')
        ttk.Button(row, text='－', width=3, command=lambda: self.zoom_to(self.zoom/1.5)).pack(side='left', padx=3)
        self.status_label = ttk.Label(self.frame, textvariable=self.status, wraplength=440)
        self.status_label.pack(fill='x', padx=10, pady=5)
        self.canvas = tk.Canvas(self.frame, background='#f3f7fc', highlightthickness=0, width=440, height=150)
        self.canvas.pack(fill='both', expand=True, padx=6, pady=4)
        self.note = ttk.Label(self.frame, text='红箭头=车头 · 蓝线=走过的估计轨迹 · 圆点=起点\n虚线圈半径2cm，仅作估计参考，不是实车精度验收。\n地图自动跟踪；记录按钮另存日志，清图不清日志、不停车。', wraplength=440)
        self.note.pack(fill='x', padx=10, pady=6)
        self.zoom = 1.0
        self.draw_key = None

    def reset(self):
        self.trace.reset()
        self.zoom_to(1)

    def zoom_to(self, value):
        self.zoom = max(.25, min(8., value))
        self.draw_key = None

    def observe(self, sample):
        self.trace.feed(sample)

    def refresh(self, connection, visible):
        self.trace.bind(connection)
        self.trace.tick()
        if not visible:
            return
        m = self.trace.model
        if m.have_data:
            label = '已观测路程' if self.trace.had_gap else '累计路程'
            text = (f'{label} {m.distance_m:.3f} m    距起点 {m.displacement_m:.3f} m\n'
                    f'相对航向 {math.degrees(m.heading_rad):+.1f}°    X {m.dx_m:+.3f} / Y {m.dy_m:+.3f} m')
        else:
            text = '累计路程 —    距起点 —\n相对航向 —    X — / Y —'
        if self.metrics.get() != text:
            self.metrics.set(text)
        if m.clear_required:
            state = '轨迹已冻结：'+m.status+'；点“设为起点 / 清图”建立新地图。'
        elif connection is None:
            state = '未连接；请先选择 USB 或 WiFi 并连接'
        elif not m.have_data:
            state = '等待新鲜有效融合里程计；不会按指令速度推算位置'
        elif self.trace.stale:
            state = '等待新鲜里程数据；同一设备里程段恢复后继续显示，缺口不连线'
        else:
            state = '实时跟踪 · 下位机计算 · 起点车头朝上 / 左侧为 +Y'
        if self.trace.trimmed:
            state += '；仅显示最近6000点，累计统计与起点保留'
        if self.status.get() != state:
            self.status.set(state)
        key = (self.trace.revision, m.clear_required, self.trace.stale, connection, self.zoom,
               self.canvas.winfo_width(), self.canvas.winfo_height())
        if key != self.draw_key:
            self.draw_key = key
            self.draw()

    def draw(self):
        c = self.canvas; w = max(1, c.winfo_width()); h = max(1, c.winfo_height())
        self.status_label.configure(wraplength=max(180, w-20))
        self.note.configure(wraplength=max(180, w-20))
        x, y, yaw = self.trace.pose
        points = [(0., 0.), *(p for p in self.trace.points if p is not None), (x, y)]
        span = max(.25, *(abs(v) for p in points for v in p))*1.2
        scale = max(1, min(w, h)-64)/(2*span)*self.zoom
        xy = lambda a, b: screen_point(a, b, w, h, scale)
        c.delete('all')
        # Nice metric grid: bounded by viewport, independent of trajectory length.
        desired = 65/scale
        power = 10**math.floor(math.log10(desired))
        step = next(v*power for v in (1, 2, 5, 10) if v*power >= desired)
        for axis, size in ((0, h), (1, w)):
            count = math.ceil(size/(2*scale*step))
            for i in range(-count, count+1):
                if axis == 0:
                    sy = xy(i*step, 0)[1]; c.create_line(0, sy, w, sy, fill='#dce5ef')
                else:
                    sx = xy(0, i*step)[0]; c.create_line(sx, 0, sx, h, fill='#dce5ef')
        c.create_line(w/2, 0, w/2, h, fill='#a4b4c8')
        c.create_line(0, h/2, w, h/2, fill='#a4b4c8')
        r = .02*scale
        c.create_oval(w/2-r, h/2-r, w/2+r, h/2+r, outline='#b88421', dash=(3, 3), tags='reference')
        trail = [*self.trace.points, (x, y)] if self.trace.model.have_data else []
        for has_point, group in groupby(trail, lambda p:p is not None):
            if has_point:
                coords = [v for p in group for v in xy(*p)]
                if len(coords)>2:c.create_line(*coords, fill='#2784ca', width=2, tags='trail')
        c.create_oval(w/2-4, h/2-4, w/2+4, h/2+4, fill='#15846d', outline='', tags='origin')
        c.create_text(w/2+8, h/2+10, anchor='nw', text='起点', fill='#157561')
        if self.trace.model.have_data:
            sx, sy = xy(x, y)
            # Pixel-sized arrow stays legible at every zoom; historical pose becomes gray.
            color = '#8794a5' if self.trace.model.clear_required or self.trace.stale else '#df493e'
            fx, fy = -math.sin(yaw), -math.cos(yaw)
            rx, ry = -fy, fx
            vertices = (sx+fx*20, sy+fy*20, sx-fx*12+rx*10, sy-fy*12+ry*10,
                        sx-fx*6, sy-fy*6, sx-fx*12-rx*10, sy-fy*12-ry*10)
            c.create_polygon(*vertices, fill=color, outline='white', width=2, tags='heading')
        c.create_rectangle(0, 0, w, 27, fill='#f3f7fc', outline='')
        c.create_text(9, 12, anchor='w', text=f'↑ X前 / ← Y左    每格 {step:g} m    {self.zoom:g}×', fill='#465c78')
        if self.zoom > 1:
            c.create_text(w-8, h-10, anchor='se', text='局部放大；点全览看完整轨迹', fill='#465c78')


def control_column(parent):
    """Scrollable controls beside the always-visible map, including small windows."""
    shell = ttk.Frame(parent, width=465)
    shell.pack(side='left', fill='y')
    canvas = tk.Canvas(shell, width=465, height=100, highlightthickness=0)
    bar = ttk.Scrollbar(shell, orient='vertical', command=canvas.yview)
    bar.pack(side='right', fill='y'); canvas.pack(side='left', fill='both', expand=True)
    canvas.configure(yscrollcommand=bar.set)
    inner = ttk.Frame(canvas)
    window = canvas.create_window(0, 0, window=inner, anchor='nw')
    inner.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>', lambda e: canvas.itemconfigure(window, width=e.width))
    def wheel(event):
        if str(event.widget).startswith(str(inner)+'.') or event.widget in (canvas, inner):
            canvas.yview_scroll(-int(event.delta/120), 'units')
            return 'break'
    parent.winfo_toplevel().bind('<MouseWheel>', wheel, add='+')
    return inner
