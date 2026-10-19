"""Official-protocol motor panel for pc_vqf_module.

Implements every command listed by 正点原子步进电机驱动器控制协议 V1.2.
Like the original F103 project, every command uses extended CAN ID 0x1000;
the selected motor is the protocol address carried inside the C5 frame.
The driver's independently configurable reply CAN ID is detected on receive.
"""
import math
import struct
import time
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText

ERROR_NAMES = {
    0x01: "成功", 0xE1: "数据长度不足", 0xE2: "帧头错误",
    0xE3: "帧尾错误", 0xE4: "校验错误", 0xE5: "不支持的功能",
    0xE6: "数据无效",
}
RUN_STATES = {0: "停止", 1: "运行完成", 2: "运行中", 3: "过载", 4: "堵转", 5: "欠压"}
MODE_NAMES = {
    0: "通信位置", 1: "通信速度", 2: "通信力矩", 3: "脉冲",
    4: "PWM位置", 5: "PWM速度", 6: "PWM力矩", 7: "回零",
    8: "开环速度", 9: "开环绝对位置", 10: "开环相对位置",
    11: "IO启停",
}
RESPONSE_DATA_LENGTHS = {
    0x01:2,0x02:1,0x03:1,0x04:1,0x20:3,0x21:5,0x22:9,0x23:3,
    0x24:5,0x25:17,0x26:13,0x27:13,0x28:5,0x29:3,0x2A:5,
    0x2B:5,0x2C:2,0x2D:2,0x2E:3,0x2F:2,0x30:2,0x31:41,0x32:45,
    0x60:2,0x61:2,0x62:2,0x63:13,0x64:3,0x65:3,0x66:3,0x67:5,
    0x68:3,0x69:2,0x6A:2,0x6B:3,0x6C:5,0x6D:2,0x6E:2,0x6F:2,
    0x70:2,0x71:2,0x72:2,0x73:13,0x90:5,0x91:9,0x92:2,0x93:1,
    0x94:18,0x95:5,0x96:2,0x97:2,0x98:5,0x99:2,
    0xE0:1,0xE1:1,0xE2:1,0xE3:1,0xE4:1,0xF0:1,0xF1:1,0xF2:1,
    0xF3:1,0xF4:1,0xF5:1,0xF6:1,0xF7:1,0xF8:1,0xF9:1,0xFA:2,
    0xFB:1,0xFC:1,
}
FUNCTION_NAMES = {
    0x01:"校准编码器",0x02:"复位重启",0x03:"恢复出厂",0x04:"保存参数",
    0x20:"版本",0x21:"电机磁链",0x22:"相电阻/相电感",0x23:"相电流",
    0x24:"总线电压",0x25:"电流环PID",0x26:"速度环PID",0x27:"位置环PID",
    0x28:"累计脉冲",0x29:"实时转速",0x2A:"实际位置",0x2B:"位置误差",
    0x2C:"运行状态",0x2D:"堵转标志",0x2E:"堵转电流",0x2F:"使能标志",
    0x30:"到位标志",0x31:"系统参数",0x32:"驱动参数",0x60:"从机地址",
    0x61:"分组地址",0x62:"工作模式",0x63:"位置环PID",0x64:"最大力矩",
    0x65:"细分",0x66:"目标电流",0x67:"串口波特率",0x68:"CAN波特率",
    0x69:"协议类型",0x6A:"堵转保护",0x6B:"堵转电流",0x6C:"回传CAN ID",
    0x6D:"DIR极性",0x6E:"EN电平",0x6F:"指令回传",0x70:"按键锁定",
    0x71:"自动息屏",0x72:"IO启动电平",0x73:"速度环PID",0x90:"左限位原点",
    0x91:"回零参数",0x92:"触发回零",0x93:"强制中断回零",0x94:"读取回零参数",
    0x95:"回零超时",0x96:"回零状态",0x97:"上电自动回零",0x98:"右限位原点",
    0x99:"左右限位",0xE0:"开环速度",0xE1:"开环绝对位置",0xE2:"开环相对位置",
    0xE3:"开环脉冲",0xE4:"IO启停",0xF0:"力矩",0xF1:"速度",
    0xF2:"绝对位置",0xF3:"相对位置",0xF4:"脉冲",0xF5:"PWM位置",
    0xF6:"PWM力矩",0xF7:"PWM速度",0xF8:"清除当前位置",0xF9:"清除堵转",
    0xFA:"电机使能",0xFB:"清除状态",0xFC:"立即停止",
}


def _be_u16(v): return struct.pack(">H", v)
def _be_i16(v): return struct.pack(">h", v)
def _be_u32(v): return struct.pack(">I", v)
def _be_i32(v): return struct.pack(">i", v)
def _be_f32(v): return struct.pack(">f", v)
def _u16(b, o=0): return struct.unpack_from(">H", b, o)[0]
def _i16(b, o=0): return struct.unpack_from(">h", b, o)[0]
def _u32(b, o=0): return struct.unpack_from(">I", b, o)[0]
def _i32(b, o=0): return struct.unpack_from(">i", b, o)[0]
def _f32(b, o=0): return struct.unpack_from(">f", b, o)[0]


class MotorOfficialUI:
    def __init__(self, app, parent):
        self.app = app
        self.parent = parent
        self.status_var = tk.StringVar(value="先选择电机并读取状态；需要转动时，按下方第 2 步进入调试并解锁")
        self.armed_var = tk.BooleanVar(value=False)
        self.slot_var = tk.StringVar(value="电机1")
        self.slot_can = [tk.StringVar(value="--") for _ in range(4)]
        self.slot_addr = [tk.StringVar(value=str(i)) for i in range(1, 5)]
        self.slot_online = [tk.StringVar(value="未Ping") for _ in range(4)]
        self.ping_generation = [0, 0, 0, 0]
        self.group_addr = tk.StringVar(value="1")
        self.values = {}
        self.outputs = {}
        self._build()
        app.motor_status = self.status_var
        app.motor_armed = self.armed_var
        app.motor_log = self.log
        app.motor_address = self.slot_addr[0]
        app.motor_ui = self

    def _scroll_page(self, parent):
        canvas = tk.Canvas(parent, highlightthickness=0)
        bar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        body = ttk.Frame(canvas)
        win = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        return body

    def _build(self):
        select = ttk.LabelFrame(self.parent, text="选择底盘电机（不是机械臂关节；下列为上次 Ping 结果）")
        select.pack(fill="x", padx=8, pady=(8, 4))
        ttk.Label(select, text="控制对象").grid(row=0, column=0, padx=5, pady=5)
        cb = ttk.Combobox(select, textvariable=self.slot_var,
                          values=("电机1", "电机2", "电机3", "电机4"), width=8, state="readonly")
        cb.grid(row=0, column=1, padx=4)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._slot_changed())
        ttk.Button(select, text="Ping选中电机", command=self.ping).grid(row=0, column=2, padx=5)
        ttk.Button(select, text="读取网关状态", command=self.app.motor_request_status).grid(row=0, column=3, padx=5)
        for i in range(4):
            ttk.Label(select, text=f"M{i+1}：").grid(row=1+i//2, column=(i%2)*2, sticky="e", pady=3)
            ttk.Label(select, textvariable=self.slot_online[i]).grid(row=1+i//2, column=(i%2)*2+1, sticky="w", padx=5)
        self.address_panel = ttk.LabelFrame(self.parent, text="高级：协议地址 / 回传 CAN ID")
        for i in range(4):
            row = ttk.Frame(self.address_panel); row.pack(side="left", padx=8, pady=5)
            ttk.Label(row, text=f"M{i+1} 地址").pack(side="left")
            ttk.Entry(row, textvariable=self.slot_addr[i], width=5).pack(side="left", padx=4)
            ttk.Label(row, textvariable=self.slot_can[i], width=9).pack(side="left")
        ttk.Label(self.parent, textvariable=self.status_var, wraplength=950).pack(fill="x", padx=12, pady=4)
        nb = self.tabs = ttk.Notebook(self.parent)
        nb.pack(fill="both", expand=True, padx=8, pady=4)
        sys_tab, motion_tab = ttk.Frame(nb), ttk.Frame(nb)
        self.basic_tab = ttk.Frame(nb)
        nb.add(self.basic_tab, text="常用操作")
        nb.add(sys_tab, text="高级：设备参数")
        nb.add(motion_tab, text="高级：完整运动指令")
        self.advanced_tabs = (sys_tab, motion_tab)
        self._build_system(self._scroll_page(sys_tab))
        self._build_motion(self._scroll_page(motion_tab))
        self._build_basic(self._scroll_page(self.basic_tab))
        nb.select(self.basic_tab)

        lf = self.raw_panel = ttk.LabelFrame(self.parent, text="高级：日志 / 官方协议原始帧")
        lf.pack(fill="both", padx=8, pady=(4, 8))
        rawbar = ttk.Frame(lf); rawbar.pack(fill="x")
        self.raw_var = tk.StringVar(value="C5 01 20 E6 5C")
        ttk.Entry(rawbar, textvariable=self.raw_var, font=("Consolas", 9)).pack(side="left", fill="x", expand=True, padx=4, pady=3)
        ttk.Button(rawbar, text="用0x1000发送", command=self.send_raw_text).pack(side="left", padx=4)
        ttk.Button(rawbar, text="清空日志", command=self.clear_log).pack(side="left", padx=4)
        self.log = ScrolledText(lf, height=7, font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=4, pady=3)
        self.log.configure(state="disabled")

    def _build_basic(self, parent):
        read = self._section(parent, "1. 读取选中电机（不需要运动解锁）")
        for i, (title, code) in enumerate((("读取版本", 0x20), ("读取系统状态", 0x31),
                                           ("读取转速", 0x29), ("读取位置", 0x2A))):
            ttk.Button(read, text=title, command=lambda c=code: self.guard(lambda: self.send(c))).grid(row=0, column=i, padx=6, pady=7)
        for i, (title, key) in enumerate((("转速", "rpm"), ("位置（脉冲）", "actual_pos"),
                                          ("电压", "voltage"), ("使能", "enabled"))):
            ttk.Label(read, text=title).grid(row=1, column=i, pady=3)
            ttk.Label(read, textvariable=self.outputs[key], relief="sunken", width=18).grid(row=2, column=i, padx=6, pady=5)
        ttk.Label(read, text="DEBUG后台更新只读状态；编辑参数仅显式读取时导入一次近期值。Ping 会打开电机指令回传。",
                  wraplength=850).grid(row=3, column=0, columnspan=4, sticky="w", padx=8, pady=5)
        self.lease_panel = self._section(parent, "2. 需要转动时才操作（先架空车轮）")
        ttk.Button(self.lease_panel, text="进入电机调试（先停止）", command=self.enter_debug).grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=6)
        ttk.Checkbutton(self.lease_panel, text="确认车轮架空，解锁四电机", variable=self.armed_var).grid(row=1, column=0, columnspan=2, sticky="w", padx=8)
        move = self._section(parent, "3. 单电机常用控制（显式点击才执行）")
        for i, (title, key) in enumerate((("方向", "direction"), ("速度 RPM", "move_rpm"), ("加减速度", "accel"))):
            ttk.Label(move, text=title).grid(row=0, column=i, padx=8, pady=4)
            if key == "direction":
                ttk.Combobox(move, textvariable=self.values[key], values=("0:正转", "1:反转"), state="readonly", width=12).grid(row=1, column=i, padx=8)
            else:
                ttk.Entry(move, textvariable=self.values[key], width=12).grid(row=1, column=i, padx=8)
        for i, (title, code, data) in enumerate((("使能选中电机", 0xFA, b"\x00"), ("失能选中电机", 0xFA, b"\x01"), ("停止选中电机", 0xFC, b""))):
            ttk.Button(move, text=title, command=lambda c=code, d=data: self.guard(lambda: self.send(c, d))).grid(row=2, column=i, padx=8, pady=10)
        ttk.Button(move, text="按设定速度运行", command=lambda: self.guard(self.basic_speed)).grid(row=3, column=0, columnspan=2, padx=8, pady=6, sticky="w")
        ttk.Label(move, text="保持原 DEBUG / 双解锁 / 运行时限 / 应答门禁；不自动使能或重试。",
                  wraplength=850).grid(row=4, column=0, columnspan=4, sticky="w", padx=8, pady=6)

    def attach_vehicle_controls(self, vehicle):
        self.mode_text = tk.StringVar(value="等待设备状态")
        ttk.Label(self.lease_panel, textvariable=self.mode_text).grid(row=0, column=2, columnspan=2, sticky="w", padx=5)
        # 同一变量映射到常用页，避免用户来回切页解锁；不创建第二套租约状态。
        ttk.Checkbutton(self.lease_panel, text="允许本次控制（取消即停止）", variable=vehicle.unlocked,
                        command=vehicle.unlock_changed).grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=5)
        ttk.Label(self.lease_panel, text="运行上限 s（1~120）").grid(row=1, column=2, padx=5)
        ttk.Entry(self.lease_panel, textvariable=vehicle.duration, width=8).grid(row=1, column=3, padx=5)

    def enter_debug(self):
        def change():
            self.app.vehicle.mode.set("DEBUG")
            self.app.vehicle.change_mode()
        self.app.vehicle.action(change)

    def basic_speed(self):
        self.send(0xF1, bytes([self.dirv(), self.accv()])+_be_f32(self.fv("move_rpm", 0.1, 6000)), motion=True, repeat=True)

    def set_advanced(self, expanded):
        if not expanded:
            self.tabs.select(self.basic_tab)
        for page in self.advanced_tabs:
            if expanded:
                self.tabs.add(page)
            else:
                self.tabs.hide(page)
        if expanded:
            self.address_panel.pack(fill="x", padx=8, pady=4, before=self.tabs)
            self.raw_panel.pack(fill="x", padx=8, pady=(4, 8))
        else:
            self.address_panel.pack_forget()
            self.raw_panel.pack_forget()

    def _slot_changed(self):
        self.app.motor_address = self.slot_addr[self.slot_index()]
        for value in self.outputs.values():
            value.set("--")
        if "slave" in self.values:
            self.values["slave"].set(self.slot_addr[self.slot_index()].get())
        self.status_var.set(f"当前：{self.slot_var.get()} / 命令CAN 0x1000 / 地址 {self.address()}")

    def slot_index(self): return int(self.slot_var.get()[-1]) - 1
    def slot_can_id(self):
        return 0x1000
    def address(self):
        v = int(self.slot_addr[self.slot_index()].get(), 0)
        if not 0 <= v <= 254: raise ValueError("协议地址必须在0~254")
        return v

    def _section(self, parent, title, cols=4):
        f = ttk.LabelFrame(parent, text=title); f.pack(fill="x", padx=8, pady=5)
        for i in range(cols): f.columnconfigure(i, weight=1)
        return f

    def _var(self, name, default="0"):
        v = tk.StringVar(value=str(default)); self.values[name] = v; return v

    def _out(self, name, default="--"):
        v = tk.StringVar(value=default); self.outputs[name] = v; return v

    def _field(self, parent, row, col, label, key, default="0", width=12, values=None):
        ttk.Label(parent, text=label).grid(row=row, column=col*2, sticky="e", padx=(6,2), pady=3)
        v = self._var(key, default)
        if values is None:
            w = ttk.Entry(parent, textvariable=v, width=width)
        else:
            w = ttk.Combobox(parent, textvariable=v, values=values, width=width, state="readonly")
        w.grid(row=row, column=col*2+1, sticky="w", padx=(0,6), pady=3)
        return v

    def _output(self, parent, row, col, label, key):
        ttk.Label(parent, text=label).grid(row=row, column=col*2, sticky="e", padx=(6,2), pady=3)
        ttk.Label(parent, textvariable=self._out(key), width=18, relief="sunken").grid(row=row, column=col*2+1, sticky="w", padx=(0,6), pady=3)

    def _build_system(self, p):
        quick = self._section(p, "协议类型、地址与设备操作", 8)
        self._field(quick,0,0,"协议","protocol","自定义",12,("自定义","Modbus"))
        self._field(quick,0,1,"从机地址","slave","1")
        self._field(quick,0,2,"分组地址","group","1")
        self._field(quick,0,3,"回传CAN ID","return_can","0x1001")
        actions = [
            ("设置协议",lambda:self.send(0x69,bytes([0 if self.vs("protocol")=="自定义" else 1]))),
            ("设置从机地址",lambda:self.send(0x60,bytes([self.iv("slave",0,254)]))),
            ("设置分组地址",lambda:self.send(0x61,bytes([self.iv("group",0,254)]))),
            ("设置回传CAN ID",lambda:self.send(0x6C,_be_u32(self.intv("return_can",0,0x1FFFFFFF)))),
            ("校准编码器",lambda:self.send(0x01)),("保存设备参数",lambda:self.send(0x04)),
            ("打开指令回传",lambda:self.send(0x6F,b"\x00")),("关闭指令回传",lambda:self.send(0x6F,b"\x01")),
            ("恢复出厂设置",lambda:self.send(0x03)),("复位重启设备",lambda:self.send(0x02)),
        ]
        for i,(t,cmd) in enumerate(actions): ttk.Button(quick,text=t,command=lambda c=cmd:self.guard(c)).grid(row=1+i//5,column=(i%5)*2,columnspan=2,padx=4,pady=4,sticky="ew")

        sys = self._section(p,"系统参数",8)
        keys = [("总线电压","voltage"),("相电流","phase_current"),("电机磁链","flux"),("相电阻","resistance"),
                ("相电感","inductance"),("实时转速","rpm"),("目标位置","target_pos"),("实际位置","actual_pos"),
                ("位置误差","position_error"),("累计脉冲","pulse_count"),("使能标志","enabled"),("到位标志","arrived"),
                ("堵转标志","stalled"),("运行状态","run_state"),("固件版本","fw_version"),("硬件版本","hw_version")]
        for i,(label,key) in enumerate(keys): self._output(sys,1+i//4,i%4,label,key)
        reads=[("读取系统参数",0x31),("版本",0x20),("磁链",0x21),("相阻/相感",0x22),("相电流",0x23),("总线电压",0x24),
               ("电流PID",0x25),("速度PID",0x26),("位置PID",0x27),("累计脉冲",0x28),("实时转速",0x29),("实际位置",0x2A),
               ("位置误差",0x2B),("运行状态",0x2C),("堵转",0x2D),("堵转电流",0x2E),("使能",0x2F),("到位",0x30)]
        for i,(t,c) in enumerate(reads): ttk.Button(sys,text=t,command=lambda code=c:self.guard(lambda:self.send(code))).grid(row=5+i//9,column=(i%9),padx=2,pady=3,sticky="ew")

        drv = self._section(p,"驱动参数（每项可独立写入；“读取驱动参数”一次刷新全部）",8)
        modes=tuple(f"{k}:{v}" for k,v in MODE_NAMES.items())
        self._field(drv,0,0,"工作模式","mode",modes[1],18,modes)
        self._field(drv,0,1,"串口波特率","uart_baud","115200")
        self._field(drv,0,2,"CAN波特率(k)","can_baud","500",10,("125","250","500","1000"))
        self._field(drv,0,3,"细分","microstep","16")
        self._field(drv,1,0,"DIR极性","dir_polarity","0",10,("0","1"))
        self._field(drv,1,1,"EN脚电平","en_level","2",10,("0","1","2"))
        self._field(drv,1,2,"位置最大力矩","max_torque","3000")
        self._field(drv,1,3,"目标电流","target_current","0")
        for r,prefix in ((2,"pos"),(3,"speed")):
            self._field(drv,r,0,f"{prefix} P",f"{prefix}_p","0")
            self._field(drv,r,1,f"{prefix} I",f"{prefix}_i","0")
            self._field(drv,r,2,f"{prefix} D",f"{prefix}_d","0")
        self._field(drv,4,0,"堵转保护","stall_protect","0",10,("0","1"))
        self._field(drv,4,1,"堵转电流","stall_current","1000")
        self._field(drv,4,2,"按键锁定","key_lock","0",10,("0","1"))
        self._field(drv,4,3,"自动息屏","screen_off","0",10,("0","1"))
        self._field(drv,5,0,"IO启动电平","io_level","0",10,("0","1"))
        sets=[
            ("设置工作模式",0x62,lambda:bytes([int(self.vs("mode").split(":",1)[0])])),
            ("设置串口波特率",0x67,lambda:_be_u32(self.iv("uart_baud",1,4000000))),
            ("设置CAN波特率",0x68,lambda:_be_u16(self.iv("can_baud",125,1000))),
            ("设置细分",0x65,lambda:_be_u16(self.iv("microstep",1,256))),
            ("设置DIR极性",0x6D,lambda:bytes([self.iv("dir_polarity",0,1)])),
            ("设置EN电平",0x6E,lambda:bytes([self.iv("en_level",0,2)])),
            ("设置最大力矩",0x64,lambda:_be_u16(self.iv("max_torque",0,3000))),
            ("设置目标电流",0x66,lambda:_be_i16(self.iv("target_current",-3000,3000))),
            ("设置位置PID",0x63,lambda:struct.pack(">III",self.iv("pos_p",0,0xFFFFFFFF),self.iv("pos_i",0,0xFFFFFFFF),self.iv("pos_d",0,0xFFFFFFFF))),
            ("设置速度PID",0x73,lambda:struct.pack(">III",self.iv("speed_p",0,0xFFFFFFFF),self.iv("speed_i",0,0xFFFFFFFF),self.iv("speed_d",0,0xFFFFFFFF))),
            ("设置堵转保护",0x6A,lambda:bytes([self.iv("stall_protect",0,1)])),
            ("设置堵转电流",0x6B,lambda:_be_u16(self.iv("stall_current",0,3000))),
            ("设置按键锁定",0x70,lambda:bytes([self.iv("key_lock",0,1)])),
            ("设置自动息屏",0x71,lambda:bytes([self.iv("screen_off",0,1)])),
            ("设置IO电平",0x72,lambda:bytes([self.iv("io_level",0,1)])),
        ]
        ttk.Button(drv,text="读取驱动参数",command=lambda:self.guard(lambda:self.send(0x32))).grid(row=6,column=0,columnspan=2,padx=3,pady=4,sticky="ew")
        for i,(t,c,pf) in enumerate(sets): ttk.Button(drv,text=t,command=lambda code=c,f=pf:self.guard(lambda:self.send(code,f()))).grid(row=6+i//8,column=2+i%8,padx=2,pady=3,sticky="ew")
        ttk.Button(drv,text="设置全部驱动参数",command=lambda:self.guard(lambda:self.run_sequence([(c,pf) for _,c,pf in sets]))).grid(row=8,column=0,columnspan=2,padx=3,pady=4,sticky="ew")

    def _build_motion(self,p):
        common=self._section(p,"电机状态控制",8)
        buttons=[("使能电机",0xFA,b"\x00"),("失能电机",0xFA,b"\x01"),("立即停止（刹车）",0xFC,b""),
                 ("清除电机状态",0xFB,b""),("清除当前位置",0xF8,b""),("清除堵转",0xF9,b""),("保存参数",0x04,b"")]
        for i,(t,c,d) in enumerate(buttons): ttk.Button(common,text=t,command=lambda code=c,data=d:self.guard(lambda:self.send(code,data))).grid(row=0,column=i,padx=4,pady=6,sticky="ew")

        basic=self._section(p,"力矩 / 速度 / IO启停 / 位置 / 脉冲",8)
        dirs=("0:正转","1:反转")
        self._field(basic,0,0,"旋转方向","direction",dirs[0],10,dirs)
        self._field(basic,0,1,"加减速度","accel","100")
        self._field(basic,0,2,"速度RPM","move_rpm","100")
        self._field(basic,0,3,"电流mA","torque_current","500")
        self._field(basic,1,0,"绝对位置","abs_pos","409600")
        self._field(basic,1,1,"相对位置","rel_pos","409600")
        motion=[("力矩模式",lambda:self.send(0xF0,bytes([self.dirv()])+_be_u16(self.iv("torque_current",0,3000)),motion=True)),
                ("速度模式",lambda:self.send(0xF1,bytes([self.dirv(),self.accv()])+_be_f32(self.fv("move_rpm",0.1,6000)),motion=True,repeat=True)),
                ("IO启停模式",lambda:self.send(0xE4,bytes([self.dirv(),self.accv()])+_be_f32(self.fv("move_rpm",0.1,6000)),motion=True,repeat=True)),
                ("绝对位置",lambda:self.send(0xF2,bytes([self.dirv(),self.accv()])+_be_u16(self.iv("move_rpm",0,6000))+_be_u32(self.iv("abs_pos",0,0xFFFFFFFF)),motion=True)),
                ("相对位置",lambda:self.send(0xF3,bytes([self.dirv(),self.accv()])+_be_u16(self.iv("move_rpm",0,6000))+_be_u32(self.iv("rel_pos",0,0xFFFFFFFF)),motion=True)),
                ("脉冲模式",lambda:self.send(0xF4,motion=True))]
        for i,(t,c) in enumerate(motion): ttk.Button(basic,text=t,command=lambda fn=c:self.guard(fn)).grid(row=2,column=i,padx=4,pady=5,sticky="ew")

        home=self._section(p,"回零模式",8)
        self._field(home,0,0,"回零方法","home_method","0",12,("0","1","2","3"))
        self._field(home,0,1,"旋转方向","home_dir","0",10,("0","1"))
        self._field(home,0,2,"回零速度","home_speed","100")
        self._field(home,0,3,"限位电流","home_current","500")
        self._field(home,1,0,"左限位原点","left_origin","0")
        self._field(home,1,1,"右限位原点","right_origin","0")
        self._field(home,1,2,"超时时间ms","home_timeout","10000")
        self._field(home,1,3,"上电自动回零","power_home","0",10,("0","1"))
        self._field(home,2,0,"左右限位","limit_enable","1",10,("0","1"))
        self._field(home,2,1,"触发模式","home_trigger","0",10,("0","1","2"))
        self._output(home,2,2,"回零状态","home_status")
        homes=[("设置回零参数",lambda:self.send(0x91,bytes([self.iv("home_method",0,3),self.iv("home_dir",0,1)])+_be_i32(self.iv("home_speed",0,6000))+_be_i16(self.iv("home_current",0,3000)))),
               ("设置左原点",lambda:self.send(0x90,_be_i32(self.intv("left_origin",-2147483648,2147483647)))),
               ("设置右原点",lambda:self.send(0x98,_be_i32(self.intv("right_origin",-2147483648,2147483647)))),
               ("设置超时",lambda:self.send(0x95,_be_u32(self.iv("home_timeout",0,0xFFFFFFFF)))),
               ("上电自动回零",lambda:self.send(0x97,bytes([self.iv("power_home",0,1)]))),
               ("设置限位开关",lambda:self.send(0x99,bytes([self.iv("limit_enable",0,1)]))),
               ("触发回零",lambda:self.send(0x92,bytes([self.iv("home_trigger",0,2)]),motion=True)),
               ("读取回零参数",lambda:self.send(0x94)),("读取回零状态",lambda:self.send(0x96)),
               ("强制中断",lambda:self.send(0x93))]
        for i,(t,c) in enumerate(homes): ttk.Button(home,text=t,command=lambda fn=c:self.guard(fn)).grid(row=3+i//8,column=i%8,padx=3,pady=4,sticky="ew")

        pwm=self._section(p,"脉宽位置 / 速度 / 力矩模式",8)
        self._field(pwm,0,0,"脉宽MAX(us)","pwm_max","2500")
        self._field(pwm,0,1,"脉宽MIN(us)","pwm_min","500")
        self._field(pwm,0,2,"位置MAX","pwm_pos_max","51200")
        self._field(pwm,0,3,"位置MIN","pwm_pos_min","0")
        self._field(pwm,1,0,"速度MAX","pwm_speed_max","3000")
        self._field(pwm,1,1,"速度MIN","pwm_speed_min","0")
        self._field(pwm,1,2,"电流MAX","pwm_current_max","3000")
        self._field(pwm,1,3,"电流MIN","pwm_current_min","0")
        def pwmdata(a,b): return _be_u16(self.iv("pwm_max",1,50000))+_be_u16(self.iv("pwm_min",1,50000))+_be_i32(self.intv(a,-2147483648,2147483647))+_be_i32(self.intv(b,-2147483648,2147483647))
        for i,(t,c,a,b) in enumerate((("脉宽位置模式",0xF5,"pwm_pos_max","pwm_pos_min"),("脉宽速度模式",0xF7,"pwm_speed_max","pwm_speed_min"),("脉宽力矩模式",0xF6,"pwm_current_max","pwm_current_min"))):
            ttk.Button(pwm,text=t,command=lambda code=c,x=a,y=b:self.guard(lambda:self.send(code,pwmdata(x,y),motion=True))).grid(row=2,column=i,padx=5,pady=5,sticky="ew")

        op=self._section(p,"开环速度 / 开环绝对位置 / 开环相对位置 / 开环脉冲",8)
        self._field(op,0,0,"旋转方向","open_dir","0",10,("0","1"))
        self._field(op,0,1,"加减速度","open_accel","100")
        self._field(op,0,2,"速度RPM","open_rpm","100")
        self._field(op,0,3,"位置","open_pos","409600")
        def od(): return self.iv("open_dir",0,1)
        def oa(): return self.iv("open_accel",0,200)
        opens=[("开环速度",lambda:self.send(0xE0,bytes([od(),oa()])+_be_f32(self.fv("open_rpm",0.1,400)),motion=True,repeat=True)),
               ("开环绝对位置",lambda:self.send(0xE1,bytes([od(),oa()])+_be_u16(self.iv("open_rpm",0,400))+_be_u32(self.iv("open_pos",0,0xFFFFFFFF)),motion=True)),
               ("开环相对位置",lambda:self.send(0xE2,bytes([od(),oa()])+_be_u16(self.iv("open_rpm",0,400))+_be_u32(self.iv("open_pos",0,0xFFFFFFFF)),motion=True)),
               ("开环脉冲",lambda:self.send(0xE3,motion=True))]
        for i,(t,c) in enumerate(opens): ttk.Button(op,text=t,command=lambda fn=c:self.guard(fn)).grid(row=1,column=i,padx=5,pady=5,sticky="ew")

    def vs(self,k): return self.values[k].get().strip()
    def intv(self,k,lo,hi):
        v=int(self.vs(k),0)
        if not lo<=v<=hi: raise ValueError(f"{k}必须在{lo}~{hi}")
        return v
    def iv(self,k,lo,hi): return self.intv(k,lo,hi)
    def fv(self,k,lo,hi):
        v=float(self.vs(k))
        if not math.isfinite(v) or not lo<=v<=hi: raise ValueError(f"{k}必须在{lo}~{hi}且为有限数")
        return v
    def dirv(self): return int(self.vs("direction").split(":",1)[0])
    def accv(self): return self.iv("accel",0,200)

    def guard(self, fn):
        try: fn()
        except Exception as e: messagebox.showerror("电机命令参数错误", str(e))

    def append(self,text):
        self.app.motor_append_log(text)
    def clear_log(self):
        pending=self.app.__dict__.get('_motor_log_pending')
        if pending is not None:pending.clear()
        self.app.__dict__.pop('_motor_log_dropped',None)
        self.log.configure(state="normal"); self.log.delete("1.0","end"); self.log.configure(state="disabled")

    def send(self, code, params=b"", motion=False, repeat=False):
        can_id=self.slot_can_id(); address=self.address()
        raw=self.app.motor_build_command(address,code,params)
        if motion and not self.armed_var.get(): raise ValueError("请先勾选运动控制解锁")
        if motion or repeat:
            self.app.vehicle.legacy_motion_guard()
        self.app.motor_send_raw(raw,repeat_continuous=repeat,can_id=can_id)
        if code in (0x26,0x27,0x2E,0x32):
            self.__dict__.setdefault('manual_read_until',{})[(address,code)]=time.monotonic()+.5
        self.append(f"TX {self.slot_var.get()} CAN=0x{can_id:X}(固定命令ID) addr={address} cmd=0x{code:02X} {FUNCTION_NAMES.get(code,'')} [{raw.hex(' ').upper()}]")

    def run_sequence(self, tasks, index=0):
        if index >= len(tasks):
            self.status_var.set("全部驱动参数已依次下发；可读取驱动参数复核")
            return
        code, make_params = tasks[index]
        self.send(code, make_params())
        self.app.after(60, lambda: self.run_sequence(tasks, index + 1))

    def ping(self):
        try:
            index = self.slot_index()
            address = int(self.slot_addr[index].get(), 0)
            if not 0 <= address <= 254:
                raise ValueError("协议地址必须在0~254")
            self.ping_generation[index] += 1
            generation = self.ping_generation[index]
            self.slot_online[index].set("Ping：正在开启回传…")
            echo = self.app.motor_build_command(address, 0x6F, b"\x00")
            self.app.motor_send_raw(echo, can_id=0x1000)
            self.append(f"PING步骤1 TX CAN=0x1000 addr={address} 打开指令回传")
            self.app.after(120, lambda: self._ping_read_version(index, address, generation))
            self.app.after(1200, lambda: self._ping_timeout(index, generation))
        except Exception as e: messagebox.showerror("Ping失败",str(e))

    def _ping_read_version(self, index, address, generation):
        if self.ping_generation[index] != generation:
            return
        raw = self.app.motor_build_command(address, 0x20)
        self.app.motor_send_raw(raw, can_id=0x1000)
        self.slot_online[index].set("Ping：等待版本回复…")
        self.append(f"PING步骤2 TX CAN=0x1000 addr={address} 读取版本")
        for delay in (300, 600, 900):
            self.app.after(delay, lambda: self.app.motor_request_rx(silent=True))

    def _ping_timeout(self, index, generation):
        if self.ping_generation[index] != generation:
            return
        if not self.slot_online[index].get().startswith("在线"):
            self.slot_online[index].set("Ping超时：检查地址/回传/接线")
            self.status_var.set("Ping无回复：命令已按原工程用CAN 0x1000发送；请读取F407网关状态查看TX/RX计数")

    def send_raw_text(self):
        try:
            raw=bytes.fromhex(self.raw_var.get().replace(","," ").replace("0x",""))
            self.app.motor_send_raw(raw,can_id=0x1000)
        except Exception as e: messagebox.showerror("原始帧错误",str(e))

    def on_protocol_frame(self, frame, can_id):
        if len(frame)<5: return
        addr,code,data=frame[1],frame[2],frame[3:-2]
        if 1<=addr<=4 and 0x20<=code<=0x32:
            cache=self.__dict__.setdefault('debug_cache',{})
            cache[(addr,code)]=(time.monotonic(),bytes(data))
        name=FUNCTION_NAMES.get(code,"未知功能")
        result=ERROR_NAMES.get(data[0],f"0x{data[0]:02X}") if data else "无状态字节"
        self.append(f"RX CAN=0x{can_id:X} addr={addr} cmd=0x{code:02X} {name} result={result} [{frame.hex(' ').upper()}]")
        for i in range(4):
            if addr==int(self.slot_addr[i].get(),0):
                self.slot_can[i].set(f"0x{can_id:X}")
        if code==0x20 and data and data[0]==1:
            for i in range(4):
                if addr==int(self.slot_addr[i].get(),0):
                    self.slot_online[i].set(f"在线 FW{data[1]}.{data[2]} / RX 0x{can_id:X}")
                    self.ping_generation[i] += 1
        if not data or data[0]!=1:
            if data:
                self.status_var.set(f'电机{addr}拒绝0x{code:02X}：{result}；不是执行成功')
                if code in tuple(range(0xE0,0xF8))+(0xFA,):
                    self.app.vehicle.session.halt(f'电机{addr}拒绝运动/使能：{result}',send_stop=True)
            return
        # 其他电机的后台回复仍更新各自 Ping 状态，但不能污染当前选中电机的读数/参数。
        if addr != self.address(): return
        # 周期全量巡检不能覆盖用户正在编辑的参数；显式读取才导入一次近期读数。
        vehicle=getattr(self.app,'vehicle',None)
        s=vehicle.session.status if vehicle is not None else None
        if s and s['caps']&0x100 and code in (0x26,0x27,0x2E,0x32):
            until=self.__dict__.setdefault('manual_read_until',{}).pop((addr,code),0)
            if time.monotonic()>until:return
        try: self._decode(code,data)
        except (IndexError,struct.error,ValueError) as e: self.append(f"解码失败 cmd=0x{code:02X}: {e}")

    def _setout(self,k,v):
        if k in self.outputs: self.outputs[k].set(str(v))

    def _decode(self,c,d):
        if c==0x20: self._setout("fw_version",d[1]); self._setout("hw_version",d[2])
        elif c==0x21: self._setout("flux",f"{_f32(d,1):.6g} mWb")
        elif c==0x22: self._setout("resistance",f"{_f32(d,1):.6g} Ω"); self._setout("inductance",f"{_f32(d,5):.6g} mH")
        elif c==0x23: self._setout("phase_current",f"{_i16(d,1)} mA")
        elif c==0x24: self._setout("voltage",f"{_f32(d,1):.3f} V")
        elif c==0x25: self.append("电流PID="+"/".join(f"{_f32(d,1+i*4):.6g}" for i in range(4)))
        elif c in (0x26,0x27):
            pre="speed" if c==0x26 else "pos"
            for k,o in (("p",1),("i",5),("d",9)): self.values[f"{pre}_{k}"].set(str(_u32(d,o)))
        elif c==0x28: self._setout("pulse_count",_u32(d,1))
        elif c==0x29: self._setout("rpm",f"{_i16(d,1)} RPM")
        elif c==0x2A: self._setout("actual_pos",_i32(d,1))
        elif c==0x2B: self._setout("position_error",_i32(d,1))
        elif c==0x2C: self._setout("run_state",RUN_STATES.get(d[1],d[1]))
        elif c==0x2D: self._setout("stalled","堵转" if d[1] else "未堵转")
        elif c==0x2E: self.values["stall_current"].set(str(_u16(d,1)))
        elif c==0x2F: self._setout("enabled","使能" if d[1]==0 else "失能")
        elif c==0x30: self._setout("arrived","已到位" if d[1] else "未到位")
        elif c==0x31:
            self._setout("voltage",f"{_f32(d,1):.3f} V"); self._setout("phase_current",f"{_i16(d,5)} mA")
            self._setout("flux",f"{_f32(d,7):.6g} mWb"); self._setout("resistance",f"{_f32(d,11):.6g} Ω")
            self._setout("inductance",f"{_f32(d,15):.6g} mH"); self._setout("rpm",f"{_i16(d,19)} RPM")
            self._setout("target_pos",_i32(d,21)); self._setout("actual_pos",_i32(d,25)); self._setout("position_error",_i32(d,29)); self._setout("pulse_count",_u32(d,33))
            self._setout("enabled","使能" if d[37]==0 else "失能"); self._setout("arrived","已到位" if d[38] else "未到位"); self._setout("stalled","堵转" if d[39] else "未堵转")
        elif c==0x32:
            self.values["mode"].set(f"{d[1]}:{MODE_NAMES.get(d[1],'未知')}"); self.values["uart_baud"].set(str(_u32(d,3))); self.values["can_baud"].set(str(_u16(d,7)))
            self.values["dir_polarity"].set(str(d[9])); self.values["en_level"].set(str(d[10])); self.values["microstep"].set(str(_u16(d,11))); self.values["max_torque"].set(str(_i16(d,13)))
            for pre,base in (("pos",15),("speed",31)):
                for k,o in (("p",0),("i",4),("d",8)): self.values[f"{pre}_{k}"].set(str(_u32(d,base+o)))
            self.values["stall_current"].set(str(_i16(d,27))); self.values["stall_protect"].set(str(d[29])); self.values["key_lock"].set(str(d[30])); self.values["screen_off"].set(str(d[43])); self.values["io_level"].set(str(d[44]))
        elif c==0x60: self.slot_addr[self.slot_index()].set(str(d[1])); self.values["slave"].set(str(d[1]))
        elif c==0x61: self.values["group"].set(str(d[1]))
        elif c==0x62: self.values["mode"].set(f"{d[1]}:{MODE_NAMES.get(d[1],'未知')}")
        elif c==0x63:
            self.values["pos_p"].set(str(_u32(d,1))); self.values["pos_i"].set(str(_u32(d,5))); self.values["pos_d"].set(str(_u32(d,9)))
        elif c==0x64: self.values["max_torque"].set(str(_u16(d,1)))
        elif c==0x65: self.values["microstep"].set(str(_u16(d,1)))
        elif c==0x66: self.values["target_current"].set(str(_i16(d,1)))
        elif c==0x67: self.values["uart_baud"].set(str(_u32(d,1)))
        elif c==0x68: self.values["can_baud"].set(str(_u16(d,1)))
        elif c==0x69: self.values["protocol"].set("自定义" if d[1]==0 else "Modbus")
        elif c==0x6A: self.values["stall_protect"].set(str(d[1]))
        elif c==0x6B: self.values["stall_current"].set(str(_u16(d,1)))
        elif c==0x6C:
            new_id=_u32(d,1); self.slot_can[self.slot_index()].set(f"0x{new_id:X}"); self.values["return_can"].set(f"0x{new_id:X}")
        elif c==0x6D: self.values["dir_polarity"].set(str(d[1]))
        elif c==0x6E: self.values["en_level"].set(str(d[1]))
        elif c==0x70: self.values["key_lock"].set(str(d[1]))
        elif c==0x71: self.values["screen_off"].set(str(d[1]))
        elif c==0x72: self.values["io_level"].set(str(d[1]))
        elif c==0x73:
            self.values["speed_p"].set(str(_u32(d,1))); self.values["speed_i"].set(str(_u32(d,5))); self.values["speed_d"].set(str(_u32(d,9)))
        elif c==0xFA: self._setout("enabled","使能" if d[1]==0 else "失能")
        elif c==0x94:
            self.values["power_home"].set(str(d[1])); self._setout("home_status",str(d[2])); self.values["home_current"].set(str(_i16(d,3))); self.values["left_origin"].set(str(_i32(d,5))); self.values["home_timeout"].set(str(_u32(d,9))); self.values["right_origin"].set(str(_i32(d,13))); self.values["limit_enable"].set(str(d[17]))
        elif c==0x96: self._setout("home_status",d[1])

    @staticmethod
    def response_total_length(code):
        n=RESPONSE_DATA_LENGTHS.get(code)
        return None if n is None else n+5
