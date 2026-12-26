"""有界串口原始字节日志；独立于协议解析和控制队列，不操作真实串口。"""
from collections import deque
from datetime import datetime
import json
import queue
import threading
import time
from tkinter import ttk, filedialog
import tkinter as tk


class TrafficBuffer:
    BLOCK = 256
    LIMIT = 512  # 每个方向最多保存128KiB原始字节；不是无限记录器。
    PENDING = 1024
    ROUTE_PRE_NS = 2_000_000_000
    ROUTE_POST_NS = 4_000_000_000

    def __init__(self):
        self.lock = threading.Lock()
        self.enabled = True
        self.history = {'TX': deque(maxlen=self.LIMIT), 'RX': deque(maxlen=self.LIMIT)}
        self.pending = deque(maxlen=self.PENDING)
        self.dropped = {'TX': 0, 'RX': 0}
        self.display_drops = 0
        self.next_id = 0
        self.generation = 0
        self.route_stop = None
        self.route_context = ()
        self.route_post = {'TX': [], 'RX': []}

    def set_enabled(self, enabled):
        with self.lock:
            self.enabled = bool(enabled)

    def record(self, direction, connection, data, status='bytes', detail=''):
        # I/O线程只复制和入有界缓存；不调用Tk、不格式化HEX、不等待磁盘。
        with self.lock:
            if not self.enabled or not data:
                return
            wall = time.time_ns()
            mono = time.perf_counter_ns()
            for offset in range(0, len(data), self.BLOCK):
                self.next_id += 1
                row = dict(id=self.next_id, direction=direction, connection=connection,
                           wall_ns=wall, pc_monotonic_ns=mono, status=status,
                           offset=offset, chunk_length=len(data), detail=str(detail)[:200],
                           data=bytes(data[offset:offset+self.BLOCK]))
                history = self.history[direction]
                if len(history) == self.LIMIT:
                    self.dropped[direction] += 1
                if len(self.pending) == self.PENDING:
                    self.display_drops += 1
                history.append(row)
                self.pending.append(row)
                incident = self.route_stop
                if (incident is not None and incident['connection']==connection and
                        incident['pc_monotonic_ns'] <= mono <= incident['capture_until_ns'] and
                        len(self.route_post[direction])<self.LIMIT):
                    self.route_post[direction].append(row)

    def mark_route_stop(self, connection, reason, context):
        """保留最近一次路线停车前后窗口；只存内存引用，不等待磁盘或串口。"""
        with self.lock:
            if not self.enabled or connection is None:
                return
            now = time.perf_counter_ns()
            self.route_stop = dict(connection=connection, reason=str(reason)[:240],
                                   pc_monotonic_ns=now, wall_ns=time.time_ns(),
                                   capture_until_ns=now+self.ROUTE_POST_NS, context=dict(context))
            self.route_context = tuple(row for history in self.history.values() for row in history
                                       if row['connection']==connection and row['pc_monotonic_ns']>=now-self.ROUTE_PRE_NS)
            self.route_post = {'TX': [], 'RX': []}

    def written(self, connection, data, count):
        # 仅把write明确返回的字节数称为已写入；入队不等于发送，驱动接收不等于设备ACK。
        if isinstance(count, int) and 0 < count <= len(data):
            self.record('TX', connection, data[:count], 'written')

    def clear(self):
        with self.lock:
            for rows in self.history.values():
                rows.clear()
            self.pending.clear()
            self.dropped = {'TX': 0, 'RX': 0}
            self.display_drops = 0
            self.generation += 1
            self.route_stop = None
            self.route_context = ()
            self.route_post = {'TX': [], 'RX': []}

    def drain(self, limit=32):
        with self.lock:
            rows = [self.pending.popleft() for _ in range(min(limit, len(self.pending)))]
            stats = dict(dropped=dict(self.dropped), display_drops=self.display_drops,
                         pending=len(self.pending), generation=self.generation)
            return rows, stats

    def drain_latest(self, limit=32):
        # 原始历史仍逐块保留；显示只取最新一批，不能排队数秒后还画旧数据。
        # 双方向预留份额，RX洪峰不吞掉稀疏的TX记录；合并丢弃另行计数。
        with self.lock:
            pending=list(self.pending)
            limit=max(0,int(limit));quota=limit//2
            selected=[]
            for direction in ('TX','RX'):
                selected.extend([r for r in pending if r['direction']==direction][-quota:] if quota else [])
            ids={r['id'] for r in selected}
            extra=[r for r in pending if r['id'] not in ids]
            remaining=limit-len(selected)
            if remaining:selected.extend(extra[-remaining:])
            self.display_drops+=len(pending)-len(selected)
            self.pending.clear()
            stats=dict(dropped=dict(self.dropped),display_drops=self.display_drops,
                       pending=0,generation=self.generation)
            return sorted(selected,key=lambda r:r['id']),stats

    def snapshot(self):
        with self.lock:
            rolling = [*self.history['TX'], *self.history['RX']]
            incident = self.route_stop.copy() if self.route_stop is not None else None
            if incident is not None:
                pinned = [*self.route_context, *self.route_post['TX'], *self.route_post['RX']]
                incident.update(pre_rows=len(self.route_context), post_rows=len(pinned)-len(self.route_context),
                                first_row=min((r['id'] for r in pinned),default=None),
                                last_row=max((r['id'] for r in pinned),default=None))
                rolling = {r['id']:r for r in (*rolling,*pinned)}.values()
            rows = sorted(rolling, key=lambda r: r['id'])
            return dict(schema='CAR-raw-serial-v1', enabled=self.enabled,
                        dropped=dict(self.dropped), display_drops=self.display_drops,
                        route_stop=incident,
                        note='RX=read块；TX written=驱动接受，非ACK。停车现场与滚动历史可能不连续；id 缺口不是线缆丢包证据。',
                        rows=rows)


def export_snapshot(path, snapshot):
    """仅在后台线程写有界快照；写失败保留错误，不改变通信/升级状态。"""
    metadata = {k: v for k, v in snapshot.items() if k != 'rows'}
    with open(path, 'w', encoding='utf-8', newline='\n') as output:
        output.write(json.dumps(metadata, ensure_ascii=False)+'\n')
        for row in snapshot['rows']:
            row = dict(row)
            row['hex'] = row.pop('data').hex(' ').upper()
            output.write(json.dumps(row, ensure_ascii=False)+'\n')


def format_row(row):
    stamp = datetime.fromtimestamp(row['wall_ns']/1e9).strftime('%H:%M:%S.%f')[:-3]
    kind = {'written': '已写入', 'write_error': '发送异常/尝试帧', 'bytes': '读取块'}[row['status']]
    detail = (' '+row['detail'].replace('\n', ' ').replace('\r', ' ')) if row['detail'] else ''
    return (f"[{stamp}] C{row['connection']} #{row['id']} {kind} "
            f"{row['offset']}+{len(row['data'])}/{row['chunk_length']}B "
            f"{row['data'].hex(' ').upper()}{detail}\n")


class TrafficPanel(ttk.LabelFrame):
    def __init__(self, parent, buffer):
        super().__init__(parent, text='原始收发日志（PC ↔ 当前串口设备）')
        self.buffer = buffer
        self.enabled = tk.BooleanVar(value=True)
        self.export_results = queue.Queue(maxsize=1)
        self.export_busy = False
        tools = ttk.Frame(self)
        tools.pack(fill='x', padx=5)
        ttk.Checkbutton(tools, text='记录收发', variable=self.enabled,
                        command=lambda: buffer.set_enabled(self.enabled.get())).pack(side='left')
        ttk.Button(tools, text='清空', command=self.clear).pack(side='left', padx=4)
        self.export_button = ttk.Button(tools, text='导出日志', command=self.export)
        self.export_button.pack(side='left')
        self.status = tk.StringVar(value='每方向保留512条；接收按实际读取块显示，可能分片/连帧')
        ttk.Label(tools, textvariable=self.status).pack(side='left', padx=8)
        panes = ttk.Frame(self)
        panes.pack(fill='both', expand=True)
        self.boxes = {}
        for column, (direction, label) in enumerate((('TX', '发送 TX'), ('RX', '接收 RX'))):
            pane = ttk.Frame(panes)
            pane.grid(row=0, column=column, sticky='nsew', padx=4, pady=0)
            panes.columnconfigure(column, weight=1, uniform='traffic')
            ttk.Label(pane, text=label).pack(side='left', anchor='n', padx=(0, 4))
            body = ttk.Frame(pane)
            body.pack(fill='both', expand=True)
            # 不使用有最小高度的垂直滚动条，避免小窗口把驾驶控件挤出；滚轮可查看历史。
            box = tk.Text(body, height=1, width=32, wrap='none', font=('Consolas', 9), state='disabled')
            box.pack(fill='both', expand=True)
            scroll = ttk.Scrollbar(body, orient='horizontal', command=box.xview)
            scroll.pack(fill='x')
            box.configure(xscrollcommand=scroll.set)
            self.boxes[direction] = box
        panes.rowconfigure(0, weight=1)
        self._lines = 1
        self.winfo_toplevel().bind('<Configure>', self.resize, add='+')
        self.winfo_toplevel().after(100, self.refresh)

    def resize(self, event):
        # 小窗口保留驾驶/停止控件，大窗口增加可见行数；不改变缓存容量。
        if event.widget is not self.winfo_toplevel():
            return
        lines = 4 if event.height >= 820 else 1
        if lines != self._lines:
            self._lines = lines
            for box in self.boxes.values():
                box.configure(height=lines)

    def clear(self):
        self.buffer.clear()
        for box in self.boxes.values():
            box.configure(state='normal')
            box.delete('1.0', 'end')
            box.configure(state='disabled')
        self.status.set('已清空；记录开关保持不变')

    def refresh(self):
        rows, stats = self.buffer.drain_latest()
        for direction, box in self.boxes.items():
            text = ''.join(format_row(row) for row in rows if row['direction'] == direction)
            if not text:
                continue
            follow = box.yview()[1] >= .999
            box.configure(state='normal')
            box.insert('end', text)
            lines = int(box.index('end-1c').split('.')[0])-1
            if lines > 200:
                box.delete('1.0', f'{lines-200+1}.0')
            if follow:
                box.see('end')
            box.configure(state='disabled')
        try:
            message = self.export_results.get_nowait()
        except queue.Empty:
            message = None
        if message is not None:
            self.export_busy = False
            self.export_button.configure(state='normal')
            self.status.set(message)
        elif not self.export_busy and rows:
            self.status.set(f"保留淘汰 TX/RX={stats['dropped']['TX']}/{stats['dropped']['RX']}；"
                            f"显示队列丢弃={stats['display_drops']}；待显示={stats['pending']}")
        self.winfo_toplevel().after(100, self.refresh)

    def export(self):
        if self.export_busy:
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.jsonl',
                                          filetypes=[('原始收发日志', '*.jsonl')])
        if not path:
            return
        snapshot = self.buffer.snapshot()
        self.export_busy = True
        self.export_button.configure(state='disabled')
        self.status.set('正在导出当前保留快照；通信不暂停')
        def work():
            try:
                export_snapshot(path, snapshot)
                message = f"已导出 {len(snapshot['rows'])} 条：{path}"
            except Exception as error:
                message = f'日志导出失败：{error}'
            self.export_results.put_nowait(message)
        threading.Thread(target=work, name='raw-log-export', daemon=False).start()
