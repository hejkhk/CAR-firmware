"""日常入口只组织现有界面，不绕过设备握手、事务或运动门禁。"""
import time
import tkinter as tk
from tkinter import ttk


def overview(app, now):
    """只读状态摘要：串口握手、设备活性和对时有效性分别判断。"""
    if app.serial_opening:
        return ('正在连接', '正在等待协议握手', '尚未确认', '请等待连接结果')
    if not app.ser or not app.ser.is_open:
        return ('未连接', '未确认', '未同步', '选择串口并连接；F407 使用板载 USB 数据接口，不是 ST-Link')
    session = app.vehicle.session
    fresh = session.status is not None and 0 <= now-session.status_at <= 1.5
    if not fresh:
        return ('协议握手已通过', '未确认 / 状态已过期', '未确认',
                '串口已打开不代表 F407 正常；请检查设备状态。直连 F103 请展开高级调试')
    s = session.status
    mode = ('正常运行', '电机调试', '固件维护')[s['mode']]
    last = app.f407_pc_sync_last_good_at
    synced = app.f407_pc_sync_valid and last > 0 and 0 <= now-last < 3.0
    sync = 'PC ↔ F407 已同步' if synced else 'PC ↔ F407 未同步 / 已过期'
    # PC 报文对时有效，不能替两块 F103 的 PPS 或采样时间背书。
    sync += '；节点 PPS / 全链路状态见姿态页'
    if s['fatal'] or s['motion_flags'] & 2:
        hint = '设备故障或运动锁定：先查看高级调试中的诊断，不要反复启动'
    elif session.lease_until:
        hint = '本次控制正在运行；需要结束时点击顶部“全车停止 / 撤销解锁”'
    else:
        hint = '先查看姿态或读取电机状态；运动须显式进入调试并解锁，不会连接即启动'
    return ('协议握手已通过', 'F407 状态新鲜 · '+mode, sync, hint)


class SimpleHome:
    def __init__(self, app, parent):
        self.app = app
        self.values = [tk.StringVar() for _ in range(4)]
        ttk.Label(parent, text='CAR 设备控制台', font=('Microsoft YaHei UI', 20, 'bold')).pack(anchor='w', padx=24, pady=(20, 6))
        ttk.Label(parent, text='① 连接设备    →    ② 确认状态    →    ③ 查看数据 / 操作电机',
                  font=('Microsoft YaHei UI', 11)).pack(anchor='w', padx=24, pady=(0, 14))
        for title, var in zip(('连接', '设备', '时间同步', '下一步'), self.values):
            card = ttk.LabelFrame(parent, text=title)
            card.pack(fill='x', padx=24, pady=5)
            ttk.Label(card, textvariable=var, wraplength=850, justify='left').pack(anchor='w', padx=12, pady=10)
        versions = ttk.LabelFrame(parent, text='当前设备固件（连接后自动读取）')
        versions.pack(fill='x', padx=24, pady=5)
        ttk.Label(versions, textvariable=app.vehicle.version_text, justify='left', wraplength=850).pack(anchor='w', padx=12, pady=8)
        actions = ttk.Frame(parent); actions.pack(fill='x', padx=24, pady=12)
        self.pose_button = ttk.Button(actions, text='查看 F407 姿态', command=self.show_pose)
        self.pose_button.pack(side='left', padx=(0, 12))
        ttk.Button(actions, text='四电机常用操作', command=lambda: app.main_tabs.select(app.t_motor)).pack(side='left', padx=12)
        ttk.Button(actions, text='固件（读取 / 烧录）', command=app.vehicle.open_upgrade).pack(side='left', padx=12)
        ttk.Button(actions, text='机械臂 / 详细诊断', command=self.show_vehicle).pack(side='left', padx=12)
        ttk.Label(parent, text='没有 COM 口：检查 F407 板载 USB 数据线；ST-Link 只负责下载。\n'
                  '103-2 未到货时不影响先验证 F407 与 103-1；机械臂运动仍保持锁定。\n'
                  '顶部停止按钮是软件请求，是否真正停机需要设备反馈确认。',
                  wraplength=850, justify='left').pack(anchor='w', padx=24, pady=8)
        self.refresh()

    def show_pose(self):
        self.app.main_tabs.select(self.app.t_f407)
        # 只启动缓存读取和诊断，不启动节点算法、不归零、不更改设备模式。
        if not self.app.f407_running:
            self.app.f407_toggle()

    def show_vehicle(self):
        self.app.advanced_ui.set(True)
        self.app.set_advanced_ui()
        self.app.main_tabs.select(self.app.vehicle.frame)

    def refresh(self):
        for var, text in zip(self.values, overview(self.app, time.monotonic())):
            var.set(text)
        self.app.motor_ui.mode_text.set(self.values[1].get())
        connected = bool(self.app.ser and self.app.ser.is_open)
        self.pose_button.configure(state='normal' if connected else 'disabled')
        self.app.after(250, self.refresh)
