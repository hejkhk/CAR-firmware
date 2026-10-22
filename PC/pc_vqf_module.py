import json
from collections import deque
import math
import os
import queue
import statistics
import struct
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText

import serial
from serial.tools import list_ports

from jy_calibration import AccelCalibrationDialog, MagCalibrationWindow
from vehicle_ui import VehicleUI
from device_versions import f407_protocol_compatible
from simple_ui import SimpleHome
from raw_traffic import TrafficBuffer, TrafficPanel
from tx_scheduler import TxQueue, TxExpired, priority as tx_priority
from vehicle_protocol import response_matches as vehicle_response_matches

from motor_official_ui import FUNCTION_NAMES as MOTOR_FUNCTION_NAMES, RESPONSE_DATA_LENGTHS as MOTOR_RESPONSE_DATA_LENGTHS

# ============================================================
# STM32F407 USB Gateway - Python 上位机 + VQF姿态 + 四电机CAN控制
#
# 1. ECHO
# 2. 通用 I2C
# 3. CAN
# 4. JY901B / JY90x I2C 专用调试与配置
# ============================================================

HEAD = b"\xAA\x55"

CMD_ECHO = 0x01
CMD_I2C = 0x02
CMD_CAN = 0x03
CMD_JY901B = 0x10
CMD_F407_DEBUG = 0x20
CMD_SYSTEM_INFO = 0x21
CMD_MOTOR = 0x30

RSP_ECHO = 0x81
RSP_I2C = 0x82
RSP_CAN = 0x83
RSP_JY901B = 0x90
RSP_F407_DEBUG = 0xA0
RSP_SYSTEM_INFO = 0xA1
RSP_MOTOR = 0xB0
RSP_ERROR = 0xFF

F407_SUB_GET = 0x01
F407_SUB_SET_MODE = 0x02
F407_SUB_CONTROL = 0x03
F407_SUB_TIME_SYNC = 0x04
SYSTEM_SUB_PROTOCOL_INFO = 0x01
SYSTEM_SUB_DIAGNOSTICS = 0x02
SYSTEM_SUB_PPS = 0x04
SYSTEM_SUB_UART_RECOVERY = 0x03
MOTOR_SUB_STATUS = 0x01
MOTOR_SUB_CHASSIS_SPEED = 0x02
MOTOR_SUB_CONTROL = 0x03
MOTOR_SUB_RAW_COMMAND = 0x04
MOTOR_SUB_RX_POP = 0x05
MOTOR_SUB_RAW_CAN_ID = 0x06

PC_F407_SYNC_MAX_RTT_US = 10_000
PC_F407_SYNC_MAX_OFFSET_STEP_US = 2_000.0
PC_F407_SYNC_REBASE_COUNT = 3
PC_F407_SYNC_MAX_AGE_S = 3.0
PC_F407_SYNC_WINDOW_S = 5.0
PC_SYNC_MAX_DISPATCH_US = 250_000
F407_REQUIRED_CAPABILITIES = 0x0000007F
F103_REQUIRED_CAPABILITIES = 0x00000027
F103_VQF_PAYLOAD_LENGTH = 232
F407_P3_PAYLOAD_LENGTH = 256
F407_PROTOCOL_INFO_LENGTH = 64
F407_DIAGNOSTICS_LENGTH = 128
F407_UART_RECOVERY_LENGTH = 96
F407_CAP_UART_RECOVERY_DIAG = 0x00000080
F407_CAP_MOTOR_GATEWAY = 0x00000100
MOTOR_PC_WATCHDOG_MS = 350
# P3 reads are independent from 1 Hz time-sync/diagnostic traffic.  At 20 ms
# the PC follows the F407's 50 Hz cache without the old periodic 50-150 ms gap.
F407_POSE_POLL_MS = 20
SERIAL_UI_POLL_MS = 5
SERIAL_READ_TIMEOUT_S = 0.02

STATUS = {
    0: "OK",
    1: "请求格式错误",
    2: "I2C写失败",
    3: "I2C读失败",
    4: "CAN发送失败",
    5: "CAN等待回复超时",
    6: "JY901B动作执行失败",
    7: "不支持的命令/功能",
    8: "设备忙",
    9: "下游F103响应超时",
    10: "F407尚无姿态缓存",
    11: "F407姿态缓存已陈旧",
    12: "F103离线",
    13: "F103与F407时间同步无效",
    14: "F103协议/姿态结构不兼容",
    15: "F407 CAN电机网关未就绪",
}

# 通用 I2C OP
I2C_OP_WRITE = 0
I2C_OP_READ = 1
I2C_OP_WRITE_READ = 2
I2C_OP_MEM_READ8 = 3
I2C_OP_MEM_WRITE8 = 4

# JY901B 子命令
JY_SUB_SCAN = 0x01
JY_SUB_READ_REGS = 0x02
JY_SUB_WRITE_REG = 0x03
JY_SUB_ACTION = 0x04
JY_SUB_PING = 0x05
JY_SUB_MAG_PARAMS = 0x06          # 读取公开磁场校准参数：HX/Y/ZOFFSET + MAGRANGX/Y/Z
JY_SUB_GYRO_AUTO_CFG = 0x07      # 读取/设置 GYROCALITHR + GYROCALTIME
JY_SUB_VQF_CONTROL = 0x08        # STM32端VQF启动/停止/复位
JY_SUB_VQF_GET = 0x09            # 读取STM32端VQF姿态
JY_SUB_VQF_TUNING = 0x0B         # 陀螺比例参数
JY_SUB_VQF_MOTION = 0x0A         # 向STM32端提供轮速运动提示
JY_SUB_MAG_CAL_MATRIX = 0x0C     # F103保存磁场offset和3x3软铁矩阵
JY_SUB_PROTOCOL_INFO = 0x0E      # F103协议、固件、能力和启动纪元
JY_SUB_UART_RECOVERY = 0x0F      # F103 UART DMA恢复诊断

# JY901B 写标志
JY_WRITE_UNLOCK = 0x01
JY_WRITE_SAVE = 0x02

# JY901B 快捷动作（与 gateway.c 保持一致）
JY_ACT_UNLOCK = 0
JY_ACT_SAVE = 1
JY_ACT_REBOOT = 2
JY_ACT_FACTORY_RESET = 3
JY_ACT_ACC_CALI_START = 4
JY_ACT_ACC_CALI_STOP = 5
JY_ACT_HEIGHT_ZERO = 6
JY_ACT_YAW_ZERO = 7
JY_ACT_MAG_SPHERE_START = 8
JY_ACT_MAG_DUAL_START = 9
JY_ACT_MAG_STOP = 10
JY_ACT_ANGLE_REFERENCE = 11
JY_ACT_NORMAL_MODE = 12

JY_ACTION_NAMES = {
    JY_ACT_UNLOCK: "解锁 KEY=0xB588",
    JY_ACT_SAVE: "保存参数",
    JY_ACT_REBOOT: "重启传感器",
    JY_ACT_FACTORY_RESET: "恢复出厂设置",
    JY_ACT_ACC_CALI_START: "开始自动加速度校准",
    JY_ACT_ACC_CALI_STOP: "结束加速度校准并保存",
    JY_ACT_HEIGHT_ZERO: "高度清零",
    JY_ACT_YAW_ZERO: "航向角/Yaw 置零",
    JY_ACT_MAG_SPHERE_START: "开始磁场校准（球型拟合）",
    JY_ACT_MAG_DUAL_START: "开始磁场校准（双平面）",
    JY_ACT_MAG_STOP: "结束磁场校准并保存",
    JY_ACT_ANGLE_REFERENCE: "设置角度参考",
    JY_ACT_NORMAL_MODE: "恢复正常工作模式并保存",
}

# 文档明确给出的枚举
RRATE_MAP = {
    "0.2 Hz": 0x01,
    "0.5 Hz": 0x02,
    "1 Hz": 0x03,
    "2 Hz": 0x04,
    "5 Hz": 0x05,
    "10 Hz": 0x06,
    "20 Hz": 0x07,
    "50 Hz": 0x08,
    "100 Hz": 0x09,
    "200 Hz": 0x0B,
    "单次回传": 0x0C,
}

BAUD_MAP = {
    "4800": 0x01,
    "9600": 0x02,
    "19200": 0x03,
    "38400": 0x04,
    "57600": 0x05,
    "115200": 0x06,
    "230400": 0x07,
}

BANDWIDTH_MAP = {
    "256 Hz": 0x00,
    "188 Hz": 0x01,
    "98 Hz": 0x02,
    "42 Hz": 0x03,
    "20 Hz": 0x04,
    "10 Hz": 0x05,
    "5 Hz": 0x06,
}

ORIENT_MAP = {
    "水平安装": 0x00,
    "垂直安装（Y轴箭头朝上）": 0x01,
}

AXIS6_MAP = {
    "9轴算法（磁场绝对航向）": 0x00,
    "6轴算法（积分相对航向）": 0x01,
}

D_MODE_MAP = {
    "模拟输入": 0x00,
    "数字输入": 0x01,
    "输出数字高电平": 0x02,
    "输出数字低电平": 0x03,
}

D1_MODE_MAP = dict(D_MODE_MAP)
D1_MODE_MAP["设置相对姿态"] = 0x05

# 快捷参数详细说明：全部依据用户提供的《IIC协议》。
# 对协议没有说明清楚的字段，不自行猜测单位或枚举。
PARAM_HELP = {
    "输出速率 RRATE": (
        "控制 JY901B 自身串口自动回传的频率（0.2~200Hz/单次回传）。"
        "当前工具通过 I2C 主动读取，所以它不会改变“实时数据”页的 I2C 读取周期。"
    ),
    "串口波特率 BAUD": (
        "设置 JY901B 自己的 UART/串口波特率，不影响 PC↔F103 的 460800 调试串口，也不影响 I2C 时钟。"
    ),
    "带宽 BANDWIDTH": (
        "传感器内部滤波带宽。带宽越高，动作变化跟得更快，但通常也会让高频噪声更容易保留下来；"
        "协议可选 256/188/98/42/20/10/5Hz。"
    ),
    "安装方向 ORIENT": (
        "告诉姿态算法模块是水平安装还是垂直安装。垂直安装时，协议特别要求坐标轴 Y 轴箭头朝上。"
    ),
    "算法 AXIS6": (
        "0=9轴算法：利用磁场解算绝对航向角；1=6轴算法：不依赖磁场，Yaw 由陀螺积分得到，属于相对航向，"
        "长期会有积分漂移。"
    ),
    "D0MODE": "配置 D0 引脚为模拟输入、数字输入、数字高电平输出或数字低电平输出。",
    "D1MODE": "配置 D1 引脚模式；除普通 I/O 模式外，协议还定义 0x05 为“设置相对姿态”。",
    "D2MODE": "配置 D2 引脚为模拟输入、数字输入、数字高电平输出或数字低电平输出。",
    "D3MODE": "配置 D3 引脚为模拟输入、数字输入、数字高电平输出或数字低电平输出。",
    "FILTK": (
        "K 值动态滤波，范围 1~10000，默认 30。值越小越相信角速度数据，抗震更强但实时性变弱；"
        "值越大越相信加速度数据，实时性增强但抗震性下降。协议不建议随意修改，效果不理想时恢复 30。"
    ),
    "ACCFILT": (
        "加速度滤波参数，范围 1~10000，默认 500。值越小抗震性能更强、实时性降低；"
        "值越大实时性更强、抗震性能降低。协议举例：强振动环境可尝试约 100。"
    ),
    "GYROCALTIME": (
        "陀螺仪自动校准时间，单位按协议示例为 ms。它与 GYROCALITHR 配合："
        "当角速度变化小于静止阈值并持续指定时间后，传感器判定静止，并自动把小于 0.05°/s 的角速度归零。"
    ),
    "GYROCALITHR": (
        "陀螺仪自动校准的“静止判定阈值”。协议没有给出该寄存器的物理单位/换算公式，"
        "所以本工具按原始 16 位值读取和写入。需要与 GYROCALTIME 配合使用。"
    ),
    "WZTIME": (
        "角速度连续静止时间寄存器。公开协议只给出了名称，没有给出单位和具体算法含义，因此按原始 16 位值处理。"
    ),
    "WZSTATIC": (
        "角速度积分阈值寄存器。公开协议只给出了名称，没有给出单位和具体换算，因此按原始 16 位值处理。"
    ),
}

# JY901B / JY-901 IIC 协议文档中的寄存器表。
# 对协议只列出名字但没有给枚举/单位的项，不自行猜值，保留“原始16位寄存器”读写。
JY_REGS = [
    (0x00, "SAVE", "R/W", "保存/重启/恢复出厂；推荐使用快捷按钮"),
    (0x01, "CALSW", "R/W", "校准模式；推荐使用快捷校准按钮"),
    (0x02, "RSW", "R/W", "串口自动输出内容位掩码；I2C本身是一问一答"),
    (0x03, "RRATE", "R/W", "串口输出速率；I2C主动读取周期由上位机决定"),
    (0x04, "BAUD", "R/W", "传感器串口波特率，不影响本工具的USB/I2C链路"),
    (0x05, "AXOFFSET", "R/W", "加速度X零偏（原始16位）"),
    (0x06, "AYOFFSET", "R/W", "加速度Y零偏（原始16位）"),
    (0x07, "AZOFFSET", "R/W", "加速度Z零偏（原始16位）"),
    (0x08, "GXOFFSET", "R/W", "角速度X零偏（原始16位）"),
    (0x09, "GYOFFSET", "R/W", "角速度Y零偏（原始16位）"),
    (0x0A, "GZOFFSET", "R/W", "角速度Z零偏（原始16位）"),
    (0x0B, "HXOFFSET", "R/W", "磁场X零偏（原始16位）"),
    (0x0C, "HYOFFSET", "R/W", "磁场Y零偏（原始16位）"),
    (0x0D, "HZOFFSET", "R/W", "磁场Z零偏（原始16位）"),
    (0x0E, "D0MODE", "R/W", "D0端口模式"),
    (0x0F, "D1MODE", "R/W", "D1端口模式；0x05为设置相对姿态"),
    (0x10, "D2MODE", "R/W", "D2端口模式"),
    (0x11, "D3MODE", "R/W", "D3端口模式"),
    (0x1A, "IICADDR", "R/W", "I2C/Modbus设备地址，文档范围0x01~0x7F，默认0x50"),
    (0x1B, "LEDOFF", "R/W", "关闭LED灯；文档未给值含义，使用原始16位值"),
    (0x1C, "MAGRANGX", "R/W", "磁场X校准范围（原始16位）"),
    (0x1D, "MAGRANGY", "R/W", "磁场Y校准范围（原始16位）"),
    (0x1E, "MAGRANGZ", "R/W", "磁场Z校准范围（原始16位）"),
    (0x1F, "BANDWIDTH", "R/W", "带宽"),
    (0x20, "GYRORANGE", "R/W", "陀螺仪量程；本PDF未给枚举含义，使用原始16位值"),
    (0x21, "ACCRANGE", "R/W", "加速度量程；本PDF未给枚举含义，使用原始16位值"),
    (0x22, "SLEEP", "R/W", "休眠；本PDF未给值含义，使用原始16位值"),
    (0x23, "ORIENT", "R/W", "安装方向"),
    (0x24, "AXIS6", "R/W", "9轴/6轴算法选择"),
    (0x25, "FILTK", "R/W", "K值动态滤波，文档范围1~10000，默认30"),
    (0x26, "GPSBAUD", "R/W", "GPS波特率；本PDF未给枚举含义，使用原始16位值"),
    (0x27, "READADDR", "R/W", "读取寄存器地址（原始16位）"),
    (0x2A, "ACCFILT", "R/W", "加速度滤波，文档范围1~10000，默认500"),
    (0x2D, "POWONSEND", "R/W", "指令启动；本PDF未给值含义，使用原始16位值"),
    (0x2E, "VERSION", "R", "版本号"),
    (0x30, "YYMM", "R/W", "片上时间：低8位年，高8位月"),
    (0x31, "DDHH", "R/W", "片上时间：低8位日，高8位时"),
    (0x32, "MMSS", "R/W", "片上时间：低8位分，高8位秒"),
    (0x33, "MS", "R/W", "片上时间：毫秒"),
    (0x34, "AX", "R", "加速度X，raw/32768*16g"),
    (0x35, "AY", "R", "加速度Y，raw/32768*16g"),
    (0x36, "AZ", "R", "加速度Z，raw/32768*16g"),
    (0x37, "GX", "R", "角速度X，raw/32768*2000°/s"),
    (0x38, "GY", "R", "角速度Y，raw/32768*2000°/s"),
    (0x39, "GZ", "R", "角速度Z，raw/32768*2000°/s"),
    (0x3A, "HX", "R", "磁场X，单位LSB"),
    (0x3B, "HY", "R", "磁场Y，单位LSB"),
    (0x3C, "HZ", "R", "磁场Z，单位LSB"),
    (0x3D, "Roll", "R", "滚转角，raw/32768*180°"),
    (0x3E, "Pitch", "R", "俯仰角，raw/32768*180°"),
    (0x3F, "Yaw", "R", "航向角，raw/32768*180°"),
    (0x40, "TEMP", "R", "温度，raw/100℃"),
    (0x41, "D0Status", "R", "D0引脚状态"),
    (0x42, "D1Status", "R", "D1引脚状态"),
    (0x43, "D2Status", "R", "D2引脚状态"),
    (0x44, "D3Status", "R", "D3引脚状态"),
    (0x45, "PressureL", "R", "气压低16位"),
    (0x46, "PressureH", "R", "气压高16位；组合后单位Pa"),
    (0x47, "HeightL", "R", "高度低16位"),
    (0x48, "HeightH", "R", "高度高16位；组合后单位cm"),
    (0x51, "q0", "R", "四元数q0，raw/32768"),
    (0x52, "q1", "R", "四元数q1，raw/32768"),
    (0x53, "q2", "R", "四元数q2，raw/32768"),
    (0x54, "q3", "R", "四元数q3，raw/32768"),
    (0x59, "DELAYT", "R/W", "报警信号延时（原始16位）"),
    (0x5A, "XMIN", "R/W", "X轴角度报警最小值（原始16位）"),
    (0x5B, "XMAX", "R/W", "X轴角度报警最大值（原始16位）"),
    (0x5D, "ALARMPIN", "R/W", "报警引脚映射（原始16位）"),
    (0x5E, "YMIN", "R/W", "Y轴角度报警最小值（原始16位）"),
    (0x5F, "YMAX", "R/W", "Y轴角度报警最大值（原始16位）"),
    (0x61, "GYROCALITHR", "R/W", "陀螺仪静止阈值；与GYROCALTIME配合"),
    (0x62, "ALARMLEVEL", "R/W", "角度报警电平；本PDF未给枚举，使用原始值"),
    (0x63, "GYROCALTIME", "R/W", "陀螺仪自动校准时间，示例500ms=0x01F4"),
    (0x68, "TRIGTIME", "R/W", "报警连续触发时间（原始16位）"),
    (0x69, "KEY", "R/W", "写操作解锁：0xB588"),
    (0x6A, "WERROR", "R", "陀螺仪变化值"),
    (0x6E, "WZTIME", "R/W", "角速度连续静止时间（原始16位）"),
    (0x6F, "WZSTATIC", "R/W", "角速度积分阈值（原始16位）"),
    (0x79, "XREFROLL", "R", "横滚角零位参考值"),
    (0x7A, "YREFPITCH", "R", "俯仰角零位参考值"),
    (0x7F, "NUMBERID1", "R", "设备编号1-2"),
    (0x80, "NUMBERID2", "R", "设备编号3-4"),
    (0x81, "NUMBERID3", "R", "设备编号5-6"),
    (0x82, "NUMBERID4", "R", "设备编号7-8"),
    (0x83, "NUMBERID5", "R", "设备编号9-10"),
    (0x84, "NUMBERID6", "R", "设备编号11-12"),
    # PDF 还列出以下两项，但明确“仅支持JY901L”，因此JY901B模式禁止写入。
    (0x8F, "D0MS", "JY901L ONLY", "仅JY901L：D0报警输出时间1~32000ms"),
    (0x90, "ROUSE", "JY901L ONLY", "仅JY901L：震动唤醒阈值0~255"),
]

REG_BY_ADDR = {r[0]: r for r in JY_REGS}


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            crc = (((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)) & 0xFFFF
    return crc


def build_frame(cmd: int, seq: int, payload: bytes) -> bytes:
    if len(payload) > 256:
        raise ValueError("PAYLOAD 最大 256 字节")
    body = bytes([cmd & 0xFF, seq & 0xFF]) + struct.pack("<H", len(payload)) + payload
    return HEAD + body + struct.pack("<H", crc16_ccitt(body))


def parse_hex(text: str) -> bytes:
    s = text.strip().replace(",", " ").replace("\n", " ")
    if not s:
        return b""
    toks = s.split()
    if len(toks) == 1:
        t = toks[0].replace("0x", "").replace("0X", "").replace("_", "")
        if len(t) % 2:
            raise ValueError("连续HEX字符串长度必须为偶数")
        return bytes.fromhex(t)
    vals = []
    for t in toks:
        if t.lower().startswith("0x"):
            t = t[2:]
        v = int(t, 16)
        if not 0 <= v <= 255:
            raise ValueError(f"{t} 超出1字节范围")
        vals.append(v)
    return bytes(vals)


def hx(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def s16(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


def s32(v: int) -> int:
    return v - 0x100000000 if v & 0x80000000 else v


def word_from_le(data: bytes, offset: int = 0) -> int:
    return data[offset] | (data[offset + 1] << 8)


class FrameParser:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data: bytes):
        self.buf.extend(data)
        out = []
        while True:
            idx = self.buf.find(HEAD)
            if idx < 0:
                self.buf[:] = b"\xAA" if self.buf[-1:] == b"\xAA" else b""
                break
            if idx:
                del self.buf[:idx]
            if len(self.buf) < 8:
                break
            cmd, seq = self.buf[2], self.buf[3]
            ln = struct.unpack_from("<H", self.buf, 4)[0]
            if ln > 256:
                del self.buf[0]
                continue
            total = 8 + ln
            if len(self.buf) < total:
                break
            frame = bytes(self.buf[:total])
            payload = frame[6:6 + ln]
            recv = struct.unpack_from("<H", frame, 6 + ln)[0]
            calc = crc16_ccitt(frame[2:6 + ln])
            if recv == calc:
                del self.buf[:total]
                out.append((cmd, seq, payload))
            else:
                # 坏长度/CRC可能包住后面的好帧；失败只滑动一字节重新找帧头。
                del self.buf[0]
        return out


class PoseCanvas(tk.Canvas):
    """A small dependency-free 3D vehicle/cube view driven by a quaternion."""

    _VERTICES = (
        (-1.15, -0.70, -0.35), (1.15, -0.70, -0.35),
        (1.15, 0.70, -0.35), (-1.15, 0.70, -0.35),
        (-1.15, -0.70, 0.35), (1.15, -0.70, 0.35),
        (1.15, 0.70, 0.35), (-1.15, 0.70, 0.35),
    )
    _FACES = (
        ((0, 1, 2, 3), "#355c9a"),
        ((4, 7, 6, 5), "#79a8f2"),
        ((0, 4, 5, 1), "#527fc4"),
        ((1, 5, 6, 2), "#ff9f43"),  # front (+X)
        ((2, 6, 7, 3), "#426fb3"),
        ((3, 7, 4, 0), "#638fd0"),
    )

    def __init__(self, master, **kwargs):
        kwargs.setdefault("highlightthickness", 1)
        kwargs.setdefault("highlightbackground", "#b8c0cc")
        kwargs.setdefault("background", "#f4f7fb")
        super().__init__(master, **kwargs)
        self.quat = (1.0, 0.0, 0.0, 0.0)
        self.yaw_deg = 0.0
        self.bind("<Configure>", lambda _event: self.redraw())

    @staticmethod
    def _rotate(q, v):
        w, x, y, z = q
        vx, vy, vz = v
        tx = 2.0 * (y * vz - z * vy)
        ty = 2.0 * (z * vx - x * vz)
        tz = 2.0 * (x * vy - y * vx)
        return (
            vx + w * tx + (y * tz - z * ty),
            vy + w * ty + (z * tx - x * tz),
            vz + w * tz + (x * ty - y * tx),
        )

    @staticmethod
    def _project(v, cx, cy, scale):
        # Fixed isometric camera: screen-right and screen-up unit vectors.
        sx = 0.83205 * v[0] + 0.55470 * v[1]
        sy = -0.30237 * v[0] + 0.45356 * v[1] + 0.83957 * v[2]
        depth = -0.46569 * v[0] + 0.69854 * v[1] - 0.54308 * v[2]
        return cx + scale * sx, cy - scale * sy, depth

    def set_pose(self, quat_wxyz, yaw_deg):
        norm = math.sqrt(sum(x * x for x in quat_wxyz))
        if norm > 1e-9:
            self.quat = tuple(x / norm for x in quat_wxyz)
        self.yaw_deg = yaw_deg % 360.0
        self.redraw()

    def redraw(self):
        self.delete("all")
        width = max(self.winfo_width(), 300)
        height = max(self.winfo_height(), 260)
        cx = width * 0.50
        cy = height * 0.52
        scale = min(width, height) * 0.20

        # Fixed earth-frame compass on the ground plane.
        radius = min(width, height) * 0.36
        self.create_oval(cx - radius, cy - radius * 0.46,
                         cx + radius, cy + radius * 0.46,
                         outline="#b3bcc9", width=2)
        for label, angle in (("N 0°", 90), ("E 90°", 0),
                             ("S 180°", 270), ("W 270°", 180)):
            a = math.radians(angle)
            x = cx + math.cos(a) * radius * 1.10
            y = cy - math.sin(a) * radius * 0.56
            self.create_text(x, y, text=label, fill="#445066",
                             font=("Microsoft YaHei UI", 10, "bold"))

        # Heading arrow remains readable even when the body is highly tilted.
        heading = math.radians(self.yaw_deg)
        hx = cx + math.sin(heading) * radius * 0.82
        hy = cy - math.cos(heading) * radius * 0.42
        self.create_line(cx, cy, hx, hy, fill="#e5534b", width=3,
                         arrow=tk.LAST, arrowshape=(12, 14, 5))

        points3 = [self._rotate(self.quat, v) for v in self._VERTICES]
        projected = [self._project(v, cx, cy, scale) for v in points3]

        faces = []
        for indices, color in self._FACES:
            depth = sum(projected[i][2] for i in indices) / len(indices)
            faces.append((depth, indices, color))
        for _depth, indices, color in sorted(faces, reverse=True):
            coords = []
            for i in indices:
                coords.extend(projected[i][:2])
            self.create_polygon(coords, fill=color, outline="#24364f", width=2)

        # Vehicle front marker (+X body axis).
        front3 = self._rotate(self.quat, (1.65, 0.0, 0.0))
        fx, fy, _ = self._project(front3, cx, cy, scale)
        self.create_line(cx, cy, fx, fy, fill="#d94841", width=4,
                         arrow=tk.LAST, arrowshape=(12, 15, 6))
        self.create_text(fx, fy - 14, text="车头 +X", fill="#b52f2a",
                         font=("Microsoft YaHei UI", 10, "bold"))

        # Body axes make roll/pitch direction unambiguous.
        for vec, color, label in (((1.45, 0, 0), "#d94841", "X"),
                                  ((0, 1.45, 0), "#2f9e44", "Y"),
                                  ((0, 0, 1.25), "#3267d6", "Z")):
            end3 = self._rotate(self.quat, vec)
            ex, ey, _ = self._project(end3, cx, cy, scale)
            self.create_line(cx, cy, ex, ey, fill=color, width=2,
                             arrow=tk.LAST)
            self.create_text(ex + 8, ey - 8, text=label, fill=color,
                             font=("Consolas", 10, "bold"))


class App(tk.Tk):
    # 提供给校准子窗口使用的动作常量
    JY_ACT_ACC_CALI_START = JY_ACT_ACC_CALI_START
    JY_ACT_ACC_CALI_STOP = JY_ACT_ACC_CALI_STOP
    JY_ACT_MAG_SPHERE_START = JY_ACT_MAG_SPHERE_START
    JY_ACT_MAG_DUAL_START = JY_ACT_MAG_DUAL_START
    JY_ACT_MAG_STOP = JY_ACT_MAG_STOP
    def __init__(self):
        super().__init__()
        self.title("CAR 控制台 · 设备与电机")
        self.geometry("1180x860")
        self.minsize(1050, 760)

        self.ser = None
        self.traffic_log = TrafficBuffer()
        self.serial_opening = False
        self.serial_open_token = 0
        self.serial_open_deadline = 0.0
        self.serial_open_results = queue.Queue()
        self.serial_tx_queue = None
        self.serial_tx_results = queue.Queue()
        self.serial_rx_frames = queue.Queue(maxsize=512)
        self.serial_rx_results = queue.Queue()
        self.seq = 0
        self.parser = FrameParser()
        self.pending = {}
        self._pending_since = {}

        self.jy_live_running = False
        self.pose_running = False
        self.pose_request_pending = False
        self.pose_pending_seq = None
        self.pose_pending_since = 0.0
        self.pose_tick_generation = 0
        self.pose_last_yaw_cont = None
        self.pose_cal_start_yaw = None
        self.vqf_settings_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "vqf_settings.json"
        )
        self.vqf_gyro_scale = self._load_vqf_settings()
        self.jy_version_loaded = False
        self.jy_reg_last_values = {}
        self.acc_cal_dialog = None
        self.mag_cal_window = None
        self.pose_diag_running = False
        self.pose_diag_points = []
        self.pose_diag_started = 0.0
        self.pose_last_perf = None
        self.f407_running = False
        self.f407_request_pending = False
        self.f407_pending_seq = None
        self.f407_pending_since = 0.0
        self.f407_tick_generation = 0
        self.f407_pc_sync_pending = False
        self.f407_pc_sync_seq = None
        self.f407_pc_sync_since = 0.0
        self.f407_pc_sync_next = 0.0
        self.f407_pc_sync_warmup = 0
        self.f407_pc_sync_samples = []
        self.f407_pc_sync_last_good_at = 0.0
        self.f407_pc_sync_rebase_samples = []
        self.f407_pc_sync_valid = False
        self.f407_pc_sync_rtt_rejects = 0
        self.f407_pc_sync_offset_rejects = 0
        self.f407_minus_pc_us = 0.0
        self.f407_pc_sync_rtt_us = 0.0
        self.f407_sample_pc_us = None
        self.f407_last_sync_clock_us = None
        self.f407_boot_id = None
        self.f407_protocol_received = False
        self.f407_protocol_compatible = False
        self.f103_protocol_compatible = False
        self.f407_system_pending = False
        self.f407_system_seq = None
        self.f407_system_since = 0.0
        self.f407_diag_next = 0.0
        self.f407_recovery_diag_next = 0.0
        self.f407_info_next = 0.0
        self.f407_diag_summary = "诊断：等待版本与健康数据"
        self.f407_pps_supported = False
        self.f407_pps_next = 0.0
        self.f407_pps_received_at = 0.0
        self.f407_pps_summary = "PPS：等待能力协商"
        self.f407_recovery_diag_supported = False
        self.f407_recovery_diag_summary = "UART恢复：等待能力协商"
        self.f407_protocol_summary = "协议/固件：等待查询　启动纪元：--"
        self.f103_boot_id = None
        self.f407_capabilities = 0
        self.motor_running = False
        self.motor_tick_generation = 0
        self.motor_status_pending = False
        self.motor_status_seq = None
        self.motor_rx_pending = False
        self.motor_rx_seq = None
        self.motor_last_status_request = 0.0
        self.motor_last_rx_request = 0.0
        self.motor_rx_streams = {}
        self.motor_gateway_ready = False
        self.motor_run_kind = None
        self.motor_run_raw = None
        self.motor_run_can_id = None

        self._ui()
        self.refresh_ports()
        self.after(SERIAL_UI_POLL_MS, self.poll)
        self.protocol("WM_DELETE_WINDOW", self.close_app)

    # ========================================================
    # 总界面
    # ========================================================
    def _ui(self):
        top = ttk.LabelFrame(self, text="连接设备（F407 板载 USB / F103 USB-TTL）")
        top.pack(fill="x", padx=10, pady=8)

        ttk.Label(top, text="COM：").pack(side="left", padx=(8, 2), pady=8)
        self.port = tk.StringVar()
        self.cb_port = ttk.Combobox(top, textvariable=self.port, width=18, state="readonly")
        self.cb_port.pack(side="left")
        ttk.Button(top, text="刷新", command=self.refresh_ports).pack(side="left", padx=5)

        ttk.Label(
            top,
            text="选择串口 → 连接；程序自动完成协议握手"
        ).pack(side="left", padx=16)

        self.btn_conn = ttk.Button(top, text="连接", command=self.toggle)
        self.btn_conn.pack(side="right", padx=10)
        self.lbl_conn = ttk.Label(top, text="未连接")
        self.lbl_conn.pack(side="right")

        tools = ttk.Frame(self)
        tools.pack(fill="x", padx=12, pady=(0, 3))
        self.advanced_ui = tk.BooleanVar(value=False)
        ttk.Checkbutton(tools, text="展开高级调试", variable=self.advanced_ui,
                        command=self.set_advanced_ui).pack(side="left")
        self.run_mode=tk.StringVar(value='NORMAL')
        self.mode_selector=ttk.Combobox(tools,textvariable=self.run_mode,values=('NORMAL','DEBUG'),state='readonly',width=9)
        self.mode_selector.pack(side='left',padx=8)
        self.mode_selector.bind('<<ComboboxSelected>>',self.select_run_mode)
        self.mode_actual=tk.StringVar(value='未确认模式')
        ttk.Label(tools,textvariable=self.mode_actual).pack(side='left',padx=4)
        self.show_logs = tk.BooleanVar(value=False)
        ttk.Checkbutton(tools, text="显示通信日志", variable=self.show_logs,
                        command=self.set_log_visible).pack(side="left", padx=15)
        self.stop_notice = tk.StringVar(value="停止按钮始终可用；软件请求不等于已确认停机")
        # 先为停止按钮保留右侧空间；长错误提示换行，不能把停止按钮挤出窗口。
        self.stop_button = tk.Button(tools, text="全车停止 / 撤销解锁", bg="#b42318", fg="white",
                                     command=self.stop_from_toolbar)
        self.stop_button.pack(side="right")
        ttk.Label(tools, textvariable=self.stop_notice, wraplength=380).pack(side="left", padx=8)
        nb = self.main_tabs = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=5)

        self.t_echo = ttk.Frame(nb)
        self.t_i2c = ttk.Frame(nb)
        self.t_can = ttk.Frame(nb)
        self.t_jy = ttk.Frame(nb)
        self.t_pose = ttk.Frame(nb)
        self.t_f407 = ttk.Frame(nb)
        self.t_motor = ttk.Frame(nb)

        self.t_home = ttk.Frame(nb)
        nb.add(self.t_home, text="首页 / 设备状态")
        nb.add(self.t_f407, text="姿态 / 时间同步")
        nb.add(self.t_motor, text="四电机常用操作")
        nb.add(self.t_jy, text="高级：陀螺仪配置 / 校准")
        nb.add(self.t_pose, text="高级：WIT/F103 串口直连")

        self._jy_ui()
        self._pose_ui()
        self._f407_ui()
        self._motor_ui()
        self.vehicle = VehicleUI(self, nb)
        nb.hide(self.vehicle.frame)  # 保留协议服务，不把六轴/重复升级页面暴露给用户。
        from firmware_update import FirmwarePanel
        self.t_firmware = ttk.Frame(nb)
        nb.insert(3, self.t_firmware, text="固件")
        self.firmware_panel = FirmwarePanel(self.vehicle, self.t_firmware)
        self.motor_ui.attach_vehicle_controls(self.vehicle)
        from drive_ui import DriveUI
        self.t_drive=ttk.Frame(nb);nb.insert(2,self.t_drive,text='小车移动')
        self.drive_ui=DriveUI(self,self.t_drive)
        self.advanced_pages = (self.t_pose,)
        self.set_advanced_ui()
        self.home = SimpleHome(self, self.t_home)
        nb.select(self.t_home)

        # 底部独立TX/RX栏始终可见；优先分配底栏空间，主页面使用剩余空间。
        self.traffic_panel = TrafficPanel(self, self.traffic_log)
        self.traffic_panel.pack(side="bottom", fill="x", before=nb, padx=10, pady=(0, 4))
        lf = self.communication_log = ttk.LabelFrame(self, text="通信日志（排查问题时展开）")
        lf.pack(fill="both", expand=False, padx=10, pady=(5, 10))
        self.logbox = ScrolledText(lf, height=5, font=("Consolas", 9))
        self.logbox.pack(fill="both", expand=True, padx=6, pady=6)
        self.logbox.configure(state="disabled")
        ttk.Button(lf, text="清空日志", command=self.clear_log).pack(anchor="e", padx=6, pady=(0, 6))
        self.set_log_visible()

    def select_run_mode(self,event=None):
        if self.vehicle.firmware.flow.busy:
            self.stop_notice.set('升级期间不可切换模式');self.refresh_profile();return
        if self.vehicle.session.status is None:
            self.mode_actual.set('本机直连选择；F407模式未确认')
            self.set_advanced_ui();return
        self.vehicle.mode.set(self.run_mode.get())
        self.vehicle.action(self.vehicle.change_mode)
        self.refresh_profile()

    def set_advanced_ui(self):
        self.refresh_profile(force=True)

    def refresh_profile(self,force=False):
        if 'vehicle' not in self.__dict__:return
        s=self.vehicle.session.status
        fresh=s is not None and 0<=self.vehicle.session.clock()-self.vehicle.session.status_at<=1.5
        debug=(fresh and s['mode']==1 and not self.vehicle.session.transition) or (
            s is None and self.run_mode.get()=='DEBUG' and self.advanced_ui.get())
        self.motor_can_push()
        changing=self.vehicle.session.transition
        selector_state='disabled' if changing or self.vehicle.firmware.flow.busy else 'readonly'
        if str(self.mode_selector.cget('state'))!=selector_state:self.mode_selector.configure(state=selector_state)
        if changing:
            label='正在切换/核验模式；禁止驾驶'
        elif fresh:
            label=('NORMAL已确认 · 精简数据','DEBUG已确认 · 完整数据','固件维护中')[s['mode']]
            if s['mode'] in (0,1):
                actual=('NORMAL','DEBUG')[s['mode']]
                # 稳定状态不每20ms重写Tk变量；只反映已确认状态，不自动发切换命令。
                if self.run_mode.get()!=actual:self.run_mode.set(actual)
        elif not self.ser or not self.ser.is_open:label='未连接 · 模式未确认'
        else:label='主控模式未确认；禁止驾驶'
        if self.mode_actual.get()!=label:self.mode_actual.set(label)
        signature=(bool(debug),self.advanced_ui.get())
        if not force and signature==self.__dict__.get('_profile_signature'):return
        self._profile_signature=signature
        show={self.t_pose:self.advanced_ui.get(),self.t_motor:debug,self.t_jy:debug,self.vehicle.frame:False,self.t_debug:debug}
        for page,visible in show.items():
            if visible:self.main_tabs.add(page)
            else:
                if self.main_tabs.select()==str(page):self.main_tabs.select(self.t_home)
                self.main_tabs.hide(page)
        self.motor_ui.set_advanced(bool(debug))
        # NORMAL姿态页只保留姿态与新鲜度；配置/校准控件在DEBUG才展示。
        for widget in self.__dict__.get('_f407_debug_widgets',[]):
            if debug:widget.pack(**self._f407_debug_pack[str(widget)])
            else:widget.pack_forget()
        def buttons(parent):
            for child in parent.winfo_children():
                if child.winfo_class() in ('TButton','Button'):child.configure(state='normal' if debug else 'disabled')
                buttons(child)
        buttons(self.t_pose)
        if not debug:
            self.pose_running=False;self.jy_live_running=False
            self.pose_request_pending=False

    def set_log_visible(self):
        if self.show_logs.get():
            self.communication_log.pack(side="bottom", fill="x", before=self.main_tabs, padx=10, pady=(0, 4))
        else:
            self.communication_log.pack_forget()

    def stop_from_toolbar(self):
        # 复用原 STOP/撤销租约路径；断线时只清本机控制，不声称硬件已停止。
        v = self.vehicle
        v.clear_legacy_motion()
        v.unlocked.set(False)
        self.motor_armed.set(False)
        if not self.ser or not self.ser.is_open:
            v.session.halt("未连接：本机控制已撤销，硬件停止未确认")
            self.stop_notice.set("未连接：本机控制已撤销，硬件停止未确认")
            return
        try:
            v.stop()
            self.stop_notice.set("停止请求已入队；请以设备反馈确认停机")
        except (ValueError, RuntimeError, OSError) as exc:
            self.stop_notice.set(f"停止发送失败：{exc}；硬件停止未确认")

    # ========================================================
    # ECHO
    # ========================================================
    def _echo_ui(self):
        f = ttk.LabelFrame(self.t_echo, text="发送")
        f.pack(fill="x", padx=10, pady=10)
        r = ttk.Frame(f)
        r.pack(fill="x", padx=8, pady=8)
        ttk.Label(r, text="格式：").pack(side="left")
        self.echo_mode = tk.StringVar(value="文本")
        ttk.Combobox(r, textvariable=self.echo_mode, values=["文本", "HEX"], width=8, state="readonly").pack(side="left")
        ttk.Button(r, text="发送 ECHO", command=self.send_echo).pack(side="right")
        self.echo_in = ScrolledText(f, height=7, font=("Consolas", 11))
        self.echo_in.pack(fill="x", padx=8, pady=(0, 8))
        self.echo_in.insert("1.0", "Hello STM32F407")

        f2 = ttk.LabelFrame(self.t_echo, text="返回")
        f2.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.echo_out = ScrolledText(f2, height=8, font=("Consolas", 11))
        self.echo_out.pack(fill="both", expand=True, padx=8, pady=8)
        self.echo_out.configure(state="disabled")

    # ========================================================
    # 通用 I2C
    # ========================================================
    def _i2c_ui(self):
        f = ttk.LabelFrame(self.t_i2c, text="I2C 请求")
        f.pack(fill="x", padx=10, pady=10)
        g = ttk.Frame(f)
        g.pack(fill="x", padx=10, pady=10)

        ttk.Label(g, text="7位地址：").grid(row=0, column=0, sticky="e", padx=4, pady=5)
        self.i2c_addr = tk.StringVar(value="0x50")
        ttk.Entry(g, textvariable=self.i2c_addr, width=12).grid(row=0, column=1)

        ttk.Label(g, text="模式：").grid(row=0, column=2, sticky="e", padx=(20, 4))
        self.i2c_mode = tk.StringVar(value="Register Read")
        ttk.Combobox(
            g,
            textvariable=self.i2c_mode,
            values=["Write", "Read", "Write + Read", "Register Read", "Register Write"],
            state="readonly",
            width=17,
        ).grid(row=0, column=3)

        ttk.Label(g, text="读取长度：").grid(row=0, column=4, sticky="e", padx=(20, 4))
        self.i2c_rx = tk.StringVar(value="2")
        ttk.Entry(g, textvariable=self.i2c_rx, width=8).grid(row=0, column=5)

        ttk.Label(g, text="发送HEX：").grid(row=1, column=0, sticky="ne", padx=4, pady=5)
        self.i2c_tx = ScrolledText(g, height=5, width=70, font=("Consolas", 10))
        self.i2c_tx.grid(row=1, column=1, columnspan=5, sticky="ew", pady=5)
        self.i2c_tx.insert("1.0", "34")

        ttk.Label(
            g,
            text="Register Read: 发送HEX第1字节=寄存器地址；Register Write: 第1字节=寄存器地址，后面=数据。"
        ).grid(row=2, column=0, columnspan=5, sticky="w")
        ttk.Button(g, text="发送 I2C 请求", command=self.send_i2c).grid(row=2, column=5, sticky="e", pady=8)

        f2 = ttk.LabelFrame(self.t_i2c, text="I2C 返回")
        f2.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.i2c_out = ScrolledText(f2, height=9, font=("Consolas", 11))
        self.i2c_out.pack(fill="both", expand=True, padx=8, pady=8)
        self.i2c_out.configure(state="disabled")

    # ========================================================
    # CAN
    # ========================================================
    def _can_ui(self):
        f = ttk.LabelFrame(self.t_can, text="CAN 请求")
        f.pack(fill="x", padx=10, pady=10)
        g = ttk.Frame(f)
        g.pack(fill="x", padx=10, pady=10)

        ttk.Label(g, text="帧类型：").grid(row=0, column=0, sticky="e", padx=4)
        self.can_type = tk.StringVar(value="标准帧")
        ttk.Combobox(g, textvariable=self.can_type, values=["标准帧", "扩展帧"], state="readonly", width=10).grid(row=0, column=1)

        ttk.Label(g, text="TX ID：").grid(row=0, column=2, sticky="e", padx=(20, 4))
        self.can_txid = tk.StringVar(value="0x201")
        ttk.Entry(g, textvariable=self.can_txid, width=12).grid(row=0, column=3)

        ttk.Label(g, text="等待RX ID：").grid(row=0, column=4, sticky="e", padx=(20, 4))
        self.can_rxid = tk.StringVar(value="0x181")
        ttk.Entry(g, textvariable=self.can_rxid, width=12).grid(row=0, column=5)

        ttk.Label(g, text="超时ms：").grid(row=0, column=6, sticky="e", padx=(20, 4))
        self.can_to = tk.StringVar(value="500")
        ttk.Entry(g, textvariable=self.can_to, width=8).grid(row=0, column=7)

        ttk.Label(g, text="DATA HEX：").grid(row=1, column=0, sticky="ne", padx=4, pady=5)
        self.can_data = ScrolledText(g, height=5, width=70, font=("Consolas", 10))
        self.can_data.grid(row=1, column=1, columnspan=7, sticky="ew", pady=5)
        self.can_data.insert("1.0", "01 02 03 04")

        ttk.Label(g, text="经典CAN单帧最多8字节；RX ID填0xFFFFFFFF表示接受第一帧同类型回复").grid(row=2, column=0, columnspan=7, sticky="w", pady=5)
        ttk.Button(g, text="发送 CAN 请求", command=self.send_can).grid(row=2, column=7, sticky="e")

        f2 = ttk.LabelFrame(self.t_can, text="CAN 返回")
        f2.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.can_out = ScrolledText(f2, height=9, font=("Consolas", 11))
        self.can_out.pack(fill="both", expand=True, padx=8, pady=8)
        self.can_out.configure(state="disabled")

    # ========================================================
    # VQF姿态可视化
    # ========================================================
    def _pose_ui(self):
        controls = ttk.Frame(self.t_pose)
        controls.pack(fill="x", padx=10, pady=(10, 5))

        self.pose_btn = ttk.Button(
            controls, text="开始姿态显示", command=self.pose_toggle
        )
        self.pose_btn.pack(side="left")
        ttk.Label(controls, text="算法：").pack(side="left", padx=(14, 2))
        self.pose_mode = tk.StringVar(value="6轴 VQF（推荐）")
        ttk.Combobox(
            controls,
            textvariable=self.pose_mode,
            values=("6轴 VQF（推荐）", "9轴 VQF（使用磁力计）"),
            state="readonly",
            width=23,
        ).pack(side="left")
        ttk.Button(controls, text="应用切换", command=self.pose_apply_mode).pack(
            side="left", padx=5
        )
        ttk.Button(
            controls, text="姿态归零", command=lambda: self.pose_control(2)
        ).pack(side="left", padx=6)
        ttk.Button(
            controls, text="停止F103端VQF", command=lambda: self.pose_control(0)
        ).pack(side="left")

        self.pose_status = tk.StringVar(value="等待连接；显示刷新率 20 Hz")
        ttk.Label(controls, textvariable=self.pose_status).pack(side="left", padx=16)

        calibration = ttk.LabelFrame(self.t_pose, text="6轴Yaw比例校准（解决转90°只显示87°）")
        calibration.pack(fill="x", padx=10, pady=(0, 5))
        ttk.Button(
            calibration, text="1. 开始记录", command=self.pose_calibration_start
        ).pack(side="left", padx=(8, 4), pady=6)
        ttk.Button(
            calibration, text="2. 转动整整360°后完成", command=self.pose_calibration_finish
        ).pack(side="left", padx=4, pady=6)
        ttk.Button(
            calibration, text="恢复比例1.0", command=self.pose_calibration_reset
        ).pack(side="left", padx=4, pady=6)
        self.pose_scale_text = tk.StringVar(
            value=f"比例 X/Y/Z = {self.vqf_gyro_scale[0]:.6f} / "
                  f"{self.vqf_gyro_scale[1]:.6f} / {self.vqf_gyro_scale[2]:.6f}"
        )
        ttk.Label(calibration, textvariable=self.pose_scale_text).pack(
            side="left", padx=12
        )
        self.pose_cal_text = tk.StringVar(value="保持水平，任意方向匀速转一整圈；不要来回转。")
        ttk.Label(calibration, textvariable=self.pose_cal_text).pack(
            side="right", padx=10
        )

        diagnostic = ttk.LabelFrame(self.t_pose, text="运行性能自检")
        diagnostic.pack(fill="x", padx=10, pady=(0, 5))
        self.pose_diag_duration = tk.StringVar(value="30秒")
        ttk.Combobox(
            diagnostic,
            textvariable=self.pose_diag_duration,
            values=("10秒", "30秒", "60秒"),
            width=7,
            state="readonly",
        ).pack(side="left", padx=(8, 4), pady=6)
        self.pose_diag_btn = ttk.Button(
            diagnostic, text="开始性能自检", command=self.pose_diagnostic_toggle
        )
        self.pose_diag_btn.pack(side="left", padx=4, pady=6)
        self.pose_diag_text = tk.StringVar(
            value="检查100 Hz采样、I²C占空比、VQF计算耗时、调度抖动和串口错误"
        )
        ttk.Label(diagnostic, textvariable=self.pose_diag_text).pack(
            side="left", padx=12
        )

        body = ttk.Frame(self.t_pose)
        body.pack(fill="both", expand=True, padx=10, pady=(5, 10))

        visual = ttk.LabelFrame(body, text="实时三维姿态（红色箭头为车头 +X）")
        visual.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.pose_canvas = PoseCanvas(visual, width=720, height=560)
        self.pose_canvas.pack(fill="both", expand=True, padx=6, pady=6)

        values_shell = ttk.Frame(body, width=315)
        values_shell.pack(side="right", fill="y", padx=(6, 0))
        values_shell.pack_propagate(False)
        self.pose_values_canvas = tk.Canvas(
            values_shell, width=292, highlightthickness=0,
            background=self.cget("background")
        )
        values_scroll = ttk.Scrollbar(
            values_shell, orient="vertical",
            command=self.pose_values_canvas.yview
        )
        self.pose_values_canvas.configure(yscrollcommand=values_scroll.set)
        values_scroll.pack(side="right", fill="y")
        self.pose_values_canvas.pack(side="left", fill="both", expand=True)
        values = ttk.Frame(self.pose_values_canvas)
        values_window = self.pose_values_canvas.create_window(
            (0, 0), window=values, anchor="nw"
        )
        values.bind(
            "<Configure>",
            lambda _event: self.pose_values_canvas.configure(
                scrollregion=self.pose_values_canvas.bbox("all")
            ),
        )
        self.pose_values_canvas.bind(
            "<Configure>",
            lambda event: self.pose_values_canvas.itemconfigure(
                values_window, width=event.width
            ),
        )

        def pose_values_mousewheel(event):
            self.pose_values_canvas.yview_scroll(
                int(-event.delta / 120), "units"
            )

        def enable_pose_values_wheel(_event):
            self.pose_values_canvas.bind_all(
                "<MouseWheel>", pose_values_mousewheel
            )

        def disable_pose_values_wheel(_event):
            self.pose_values_canvas.unbind_all("<MouseWheel>")

        values_shell.bind("<Enter>", enable_pose_values_wheel)
        values_shell.bind("<Leave>", disable_pose_values_wheel)

        self.pose_vars = {}
        angle_box = ttk.LabelFrame(values, text="姿态角")
        angle_box.pack(fill="x", pady=(0, 8))
        for row, (key, name, unit) in enumerate((
            ("roll", "Roll 横滚", "°"),
            ("pitch", "Pitch 俯仰", "°"),
            ("yaw", "Yaw 航向", "° (0~360)"),
            ("yaw_cont", "连续航向", "°"),
            ("direction", "方位", ""),
        )):
            ttk.Label(angle_box, text=name, width=12).grid(
                row=row, column=0, sticky="w", padx=8, pady=7
            )
            var = tk.StringVar(value="--")
            self.pose_vars[key] = var
            ttk.Label(angle_box, textvariable=var, width=12,
                      font=("Consolas", 16, "bold"), anchor="e").grid(
                row=row, column=1, sticky="e", padx=4, pady=7
            )
            ttk.Label(angle_box, text=unit).grid(
                row=row, column=2, sticky="w", padx=(0, 8), pady=7
            )

        gyro_box = ttk.LabelFrame(values, text="角速度")
        gyro_box.pack(fill="x", pady=8)
        for row, (key, name) in enumerate((("gx", "X"), ("gy", "Y"), ("gz", "Z"))):
            ttk.Label(gyro_box, text=name).grid(row=row, column=0, padx=8, pady=4)
            var = tk.StringVar(value="--")
            self.pose_vars[key] = var
            ttk.Label(gyro_box, textvariable=var, width=14,
                      font=("Consolas", 11), anchor="e").grid(
                row=row, column=1, padx=4, pady=4
            )
            ttk.Label(gyro_box, text="°/s").grid(row=row, column=2, padx=(0, 8))

        health_box = ttk.LabelFrame(values, text="解算状态")
        health_box.pack(fill="x", pady=8)
        self.pose_health = tk.StringVar(
            value="VQF: --\n磁场状态: --\n静止检测: --\n轮速保护: --\n采样/失败/超时: --"
        )
        ttk.Label(health_box, textvariable=self.pose_health,
                  justify="left", font=("Consolas", 10), wraplength=390).pack(
            anchor="w", padx=8, pady=8
        )

        ttk.Label(
            values,
            text="6轴不受电机磁场影响，但Yaw会缓慢漂移。\n9轴能锁定绝对航向，但磁场受扰时可能偏转。",
            justify="left", wraplength=270,
        ).pack(fill="x", pady=(10, 0))

    # ========================================================
    # P3: F407 receive/cache diagnostics (no calibration)
    # ========================================================
    def _f407_ui(self):
        controls = ttk.Frame(self.t_f407)
        controls.pack(fill="x", padx=10, pady=(10, 5))

        self.f407_btn = ttk.Button(
            controls, text="开始407接收显示", command=self.f407_toggle
        )
        self.f407_btn.pack(side="left")
        ttk.Label(controls, text="算法：").pack(side="left", padx=(14, 2))
        self.f407_mode = tk.StringVar(value="6轴 VQF（推荐）")
        ttk.Combobox(
            controls, textvariable=self.f407_mode,
            values=("6轴 VQF（推荐）", "9轴 VQF（使用磁力计）"),
            state="readonly", width=23,
        ).pack(side="left")
        ttk.Button(controls, text="应用切换", command=self.f407_apply_mode).pack(
            side="left", padx=5
        )
        ttk.Button(
            controls, text="姿态归零",
            command=lambda: self.f407_control(2)
        ).pack(side="left", padx=6)
        ttk.Button(
            controls, text="停止F103端VQF",
            command=lambda: self.f407_control(0)
        ).pack(side="left")

        self._f407_debug_widgets=list(controls.winfo_children())[1:]
        self.f407_status = tk.StringVar(
            value="等待连接；本页读取F407缓存，不直接校准F103"
        )
        ttk.Label(controls, textvariable=self.f407_status).pack(
            side="left", padx=16
        )

        link_box = ttk.LabelFrame(self.t_f407, text="F407接收链路")
        link_box.pack(fill="x", padx=10, pady=(0, 5))
        self._f407_debug_widgets.append(link_box)
        self.f407_link_text = tk.StringVar(
            value="缓存：--　默认算法：--　当前算法：--　数据年龄：--　时间同步RTT：--"
        )
        ttk.Label(
            link_box, textvariable=self.f407_link_text,
            font=("Consolas", 10), justify="left"
        ).pack(anchor="w", padx=8, pady=7)
        self.f407_system_text = tk.StringVar(
            value="协议/固件：等待查询　启动纪元：--\n"
                  "诊断：等待F407健康数据"
        )
        ttk.Label(
            link_box, textvariable=self.f407_system_text,
            font=("Consolas", 9), justify="left", wraplength=1120
        ).pack(anchor="w", padx=8, pady=(0, 7))

        body = ttk.Frame(self.t_f407)
        body.pack(fill="both", expand=True, padx=10, pady=(5, 10))
        visual = ttk.LabelFrame(body, text="F407收到的实时三维姿态（红色箭头为车头 +X）")
        visual.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.f407_canvas = PoseCanvas(visual, width=720, height=560)
        self.f407_canvas.pack(fill="both", expand=True, padx=6, pady=6)

        values_shell = ttk.Frame(body, width=330)
        values_shell.pack(side="right", fill="y", padx=(6, 0))
        values_shell.pack_propagate(False)
        values_canvas = tk.Canvas(
            values_shell, width=307, highlightthickness=0,
            background=self.cget("background")
        )
        values_scroll = ttk.Scrollbar(
            values_shell, orient="vertical", command=values_canvas.yview
        )
        values_canvas.configure(yscrollcommand=values_scroll.set)
        values_scroll.pack(side="right", fill="y")
        values_canvas.pack(side="left", fill="both", expand=True)
        values = ttk.Frame(values_canvas)
        values_window = values_canvas.create_window((0, 0), window=values, anchor="nw")
        values.bind(
            "<Configure>",
            lambda _event: values_canvas.configure(
                scrollregion=values_canvas.bbox("all")
            ),
        )
        values_canvas.bind(
            "<Configure>",
            lambda event: values_canvas.itemconfigure(
                values_window, width=event.width
            ),
        )

        self.f407_vars = {}
        angle_box = ttk.LabelFrame(values, text="姿态角")
        angle_box.pack(fill="x", pady=(0, 8))
        for row, (key, name, unit) in enumerate((
            ("roll", "Roll 横滚", "°"),
            ("pitch", "Pitch 俯仰", "°"),
            ("yaw", "Yaw 航向", "° (0~360)"),
            ("yaw_cont", "连续航向", "°"),
            ("direction", "方位", ""),
        )):
            ttk.Label(angle_box, text=name, width=12).grid(
                row=row, column=0, sticky="w", padx=8, pady=7
            )
            var = tk.StringVar(value="--")
            self.f407_vars[key] = var
            ttk.Label(
                angle_box, textvariable=var, width=12,
                font=("Consolas", 16, "bold"), anchor="e"
            ).grid(row=row, column=1, sticky="e", padx=4, pady=7)
            ttk.Label(angle_box, text=unit).grid(
                row=row, column=2, sticky="w", padx=(0, 8), pady=7
            )

        gyro_box = ttk.LabelFrame(values, text="角速度")
        gyro_box.pack(fill="x", pady=8)
        for row, (key, name) in enumerate((("gx", "X"), ("gy", "Y"), ("gz", "Z"))):
            ttk.Label(gyro_box, text=name).grid(row=row, column=0, padx=8, pady=4)
            var = tk.StringVar(value="--")
            self.f407_vars[key] = var
            ttk.Label(
                gyro_box, textvariable=var, width=14,
                font=("Consolas", 11), anchor="e"
            ).grid(row=row, column=1, padx=4, pady=4)
            ttk.Label(gyro_box, text="°/s").grid(
                row=row, column=2, padx=(0, 8)
            )

        health_box = ttk.LabelFrame(values, text="F103解算与F407接收状态")
        health_box.pack(fill="x", pady=8)
        self._f407_debug_widgets.extend((gyro_box,health_box))
        self._f407_debug_pack={str(w):w.pack_info() for w in self._f407_debug_widgets}
        self.f407_health = tk.StringVar(value="等待F407姿态缓存……")
        ttk.Label(
            health_box, textvariable=self.f407_health, justify="left",
            font=("Consolas", 10), wraplength=300
        ).pack(anchor="w", padx=8, pady=8)

        ttk.Label(
            values,
            text="本页只允许F407姿态读取、运行控制和6/9轴切换。\n"
                 "比例、加速度计和磁场校准请将USB-TTL直连F103后使用P1/P2。",
            justify="left", wraplength=300,
        ).pack(fill="x", pady=(10, 0))

    # ========================================================
    # P4: PC -> F407 USB CDC -> CAN -> four stepper drivers
    # ========================================================
    def _motor_ui(self):
        from motor_official_ui import MotorOfficialUI
        MotorOfficialUI(self, self.t_motor)
    # ========================================================
    # JY901B 总页
    # ========================================================
    def _jy_ui(self):
        top = ttk.LabelFrame(self.t_jy, text="JY901B / JY90x I2C")
        top.pack(fill="x", padx=8, pady=8)

        ttk.Label(top, text="7位I2C地址：").pack(side="left", padx=(8, 2), pady=7)
        self.jy_addr = tk.StringVar(value="0x50")
        ttk.Entry(top, textvariable=self.jy_addr, width=10).pack(side="left")
        ttk.Button(top, text="Ping", command=self.jy_ping).pack(side="left", padx=4)
        ttk.Button(top, text="扫描I2C", command=self.jy_scan).pack(side="left", padx=4)
        self.jy_device_status = tk.StringVar(value="未检测")
        ttk.Label(top, textvariable=self.jy_device_status).pack(side="left", padx=12)

        ttk.Label(
            top,
            text="接线建议：SCL/SDA各4.7K上拉到3.3V；I2C短线使用（文档建议10cm以内）"
        ).pack(side="right", padx=8)

        nb = ttk.Notebook(self.t_jy)
        nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self.jy_live_tab = ttk.Frame(nb)
        self.jy_quick_tab = ttk.Frame(nb)
        self.jy_regs_tab = ttk.Frame(nb)

        nb.add(self.jy_live_tab, text="实时数据")
        nb.add(self.jy_quick_tab, text="快捷配置/校准")
        nb.add(self.jy_regs_tab, text="全部寄存器")

        self._jy_live_ui()
        self._jy_quick_ui()
        self._jy_regs_ui()

    # ------------------ JY901B 实时数据 ------------------
    def _jy_live_ui(self):
        ctrl = ttk.Frame(self.jy_live_tab)
        ctrl.pack(fill="x", padx=8, pady=8)

        ttk.Button(ctrl, text="读取一次", command=self.jy_read_live_once).pack(side="left")
        self.jy_live_btn = ttk.Button(ctrl, text="开始实时读取", command=self.jy_toggle_live)
        self.jy_live_btn.pack(side="left", padx=5)

        ttk.Label(ctrl, text="周期(ms)：").pack(side="left", padx=(16, 2))
        self.jy_interval = tk.StringVar(value="100")
        ttk.Entry(ctrl, textvariable=self.jy_interval, width=8).pack(side="left")
        ttk.Label(ctrl, text="I2C需要主机主动读取；周期不是传感器串口RRATE").pack(side="left", padx=10)

        body = ttk.Frame(self.jy_live_tab)
        body.pack(fill="both", expand=True, padx=8, pady=4)

        left = ttk.Frame(body)
        left.pack(side="left", fill="both", expand=True, padx=(0, 4))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(4, 0))

        self.live_vars = {}

        def make_group(parent, title, names):
            lf = ttk.LabelFrame(parent, text=title)
            lf.pack(fill="x", pady=4)
            for row, (key, label, unit) in enumerate(names):
                ttk.Label(lf, text=label, width=14).grid(row=row, column=0, sticky="w", padx=8, pady=3)
                var = tk.StringVar(value="--")
                self.live_vars[key] = var
                ttk.Label(lf, textvariable=var, width=22, font=("Consolas", 10)).grid(row=row, column=1, sticky="e", padx=8)
                ttk.Label(lf, text=unit, width=10).grid(row=row, column=2, sticky="w", padx=(0, 8))
            return lf

        make_group(left, "加速度", [
            ("ax", "X", "g / m/s²"),
            ("ay", "Y", "g / m/s²"),
            ("az", "Z", "g / m/s²"),
        ])
        make_group(left, "角速度", [
            ("gx", "X", "°/s"),
            ("gy", "Y", "°/s"),
            ("gz", "Z", "°/s"),
        ])
        make_group(left, "姿态角", [
            ("roll", "Roll", "°"),
            ("pitch", "Pitch", "°"),
            ("yaw", "Yaw", "°"),
        ])
        make_group(left, "温度", [("temp", "TEMP", "℃")])

        make_group(right, "磁场", [
            ("hx", "X", "LSB"),
            ("hy", "Y", "LSB"),
            ("hz", "Z", "LSB"),
        ])
        make_group(right, "四元数", [
            ("q0", "q0", ""),
            ("q1", "q1", ""),
            ("q2", "q2", ""),
            ("q3", "q3", ""),
        ])
        make_group(right, "气压/高度（若该型号具备）", [
            ("pressure", "Pressure", "Pa"),
            ("height", "Height", "cm"),
        ])
        make_group(right, "D0~D3状态", [
            ("d0", "D0", "raw"),
            ("d1", "D1", "raw"),
            ("d2", "D2", "raw"),
            ("d3", "D3", "raw"),
        ])

        info = ttk.LabelFrame(self.jy_live_tab, text="设备信息")
        info.pack(fill="x", padx=8, pady=5)
        self.jy_info = tk.StringVar(value="VERSION: --    WERROR: --    REF: --    NUMBERID: --")
        ttk.Label(info, textvariable=self.jy_info, font=("Consolas", 10)).pack(anchor="w", padx=8, pady=6)
        ttk.Button(info, text="读取扩展信息", command=self.jy_read_ext_info).pack(anchor="e", padx=8, pady=(0, 6))

    # ------------------ JY901B 快捷配置 ------------------
    def _jy_quick_ui(self):
        canvas = tk.Canvas(self.jy_quick_tab, highlightthickness=0)
        sb = ttk.Scrollbar(self.jy_quick_tab, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        opts = ttk.LabelFrame(inner, text="写入策略")
        opts.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        self.jy_auto_save = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="普通参数写入后自动保存", variable=self.jy_auto_save).pack(side="left", padx=8, pady=5)
        ttk.Label(opts, text="写寄存器会自动先KEY解锁；校准按钮按官方流程单独处理").pack(side="left", padx=12)

        dev = ttk.LabelFrame(inner, text="设备操作")
        dev.grid(row=1, column=0, sticky="nsew", padx=8, pady=6)
        for txt, act in [
            ("解锁", JY_ACT_UNLOCK),
            ("保存参数", JY_ACT_SAVE),
            ("重启", JY_ACT_REBOOT),
            ("恢复出厂", JY_ACT_FACTORY_RESET),
            ("正常模式", JY_ACT_NORMAL_MODE),
        ]:
            ttk.Button(dev, text=txt, command=lambda a=act: self.jy_action(a)).pack(fill="x", padx=8, pady=3)

        cal = ttk.LabelFrame(inner, text="校准 / 置零")
        cal.grid(row=1, column=1, sticky="nsew", padx=8, pady=6)

        ttk.Button(
            cal,
            text="加速度校准向导（带计时进度）",
            command=self.open_acc_calibration,
        ).pack(fill="x", padx=8, pady=3)

        for txt, act in [
            ("高度清零", JY_ACT_HEIGHT_ZERO),
            ("Yaw/航向角置零", JY_ACT_YAW_ZERO),
            ("设置角度参考", JY_ACT_ANGLE_REFERENCE),
        ]:
            ttk.Button(cal, text=txt, command=lambda a=act: self.jy_action(a)).pack(fill="x", padx=8, pady=3)

        ttk.Separator(cal, orient="horizontal").pack(fill="x", padx=8, pady=5)

        ttk.Button(
            cal,
            text="磁场校准：球型拟合可视化",
            command=lambda: self.open_mag_calibration("sphere"),
        ).pack(fill="x", padx=8, pady=3)

        ttk.Button(
            cal,
            text="磁场校准：双平面可视化",
            command=lambda: self.open_mag_calibration("dual"),
        ).pack(fill="x", padx=8, pady=3)

        ttk.Button(
            cal,
            text="紧急结束当前磁场校准并保存",
            command=lambda: self.jy_action(JY_ACT_MAG_STOP),
        ).pack(fill="x", padx=8, pady=3)

        common = ttk.LabelFrame(inner, text="常用参数")
        common.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=6)

        self.quick_vars = {}

        def add_combo(row, label, reg, mapping, default):
            r = row * 2
            ttk.Label(common, text=label).grid(row=r, column=0, sticky="e", padx=5, pady=(5, 1))
            var = tk.StringVar(value=default)
            self.quick_vars[label] = var
            cb = ttk.Combobox(common, textvariable=var, values=list(mapping.keys()), state="readonly", width=28)
            cb.grid(row=r, column=1, sticky="w", pady=(5, 1))
            ttk.Button(
                common,
                text="应用",
                command=lambda: self.jy_quick_write(reg, mapping[var.get()], label),
            ).grid(row=r, column=2, padx=5, pady=(5, 1))
            ttk.Label(
                common,
                text=PARAM_HELP.get(label, ""),
                wraplength=760,
                justify="left",
            ).grid(row=r + 1, column=0, columnspan=3, sticky="w", padx=18, pady=(0, 5))

        add_combo(0, "输出速率 RRATE", 0x03, RRATE_MAP, "10 Hz")
        add_combo(1, "串口波特率 BAUD", 0x04, BAUD_MAP, "9600")
        add_combo(2, "带宽 BANDWIDTH", 0x1F, BANDWIDTH_MAP, "20 Hz")
        add_combo(3, "安装方向 ORIENT", 0x23, ORIENT_MAP, "水平安装")
        add_combo(4, "算法 AXIS6", 0x24, AXIS6_MAP, "9轴算法（磁场绝对航向）")
        add_combo(5, "D0MODE", 0x0E, D_MODE_MAP, "模拟输入")
        add_combo(6, "D1MODE", 0x0F, D1_MODE_MAP, "模拟输入")
        add_combo(7, "D2MODE", 0x10, D_MODE_MAP, "模拟输入")
        add_combo(8, "D3MODE", 0x11, D_MODE_MAP, "模拟输入")

        numeric = ttk.LabelFrame(inner, text="数值参数")
        numeric.grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=6)

        def add_num(row, label, reg, default, tip):
            r = row * 2
            ttk.Label(numeric, text=label).grid(row=r, column=0, sticky="e", padx=5, pady=(5, 1))
            var = tk.StringVar(value=str(default))
            self.quick_vars[label] = var
            ttk.Entry(numeric, textvariable=var, width=16).grid(row=r, column=1, sticky="w", pady=(5, 1))
            ttk.Label(numeric, text=tip).grid(row=r, column=2, sticky="w", padx=8, pady=(5, 1))
            ttk.Button(
                numeric,
                text="应用",
                command=lambda: self.jy_quick_num_write(reg, var.get(), label),
            ).grid(row=r, column=3, padx=5, pady=(5, 1))
            ttk.Label(
                numeric,
                text=PARAM_HELP.get(label, ""),
                wraplength=760,
                justify="left",
            ).grid(row=r + 1, column=0, columnspan=4, sticky="w", padx=18, pady=(0, 5))

        add_num(0, "FILTK", 0x25, 30, "1~10000；文档默认30")
        add_num(1, "ACCFILT", 0x2A, 500, "1~10000；文档默认500")
        add_num(2, "WZTIME", 0x6E, 0, "公开协议未给单位，按原始值")
        add_num(3, "WZSTATIC", 0x6F, 0, "公开协议未给换算，按原始值")

        gyro_auto = ttk.LabelFrame(inner, text="陀螺仪自动校准")
        gyro_auto.grid(row=4, column=0, columnspan=2, sticky="ew", padx=8, pady=6)

        self.gyro_auto_manage = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            gyro_auto,
            text="由本上位机管理/写入自动校准参数",
            variable=self.gyro_auto_manage,
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=5)

        ttk.Label(gyro_auto, text="GYROCALITHR 静止阈值：").grid(row=1, column=0, sticky="e", padx=5, pady=4)
        self.gyro_auto_thr = tk.StringVar(value="")
        ttk.Entry(gyro_auto, textvariable=self.gyro_auto_thr, width=14).grid(row=1, column=1, sticky="w")

        ttk.Label(gyro_auto, text="GYROCALTIME 时间(ms)：").grid(row=1, column=2, sticky="e", padx=5, pady=4)
        self.gyro_auto_time = tk.StringVar(value="1000")
        ttk.Entry(gyro_auto, textvariable=self.gyro_auto_time, width=14).grid(row=1, column=3, sticky="w")

        ttk.Button(gyro_auto, text="读取当前参数", command=self.jy_gyro_auto_read).grid(row=2, column=1, padx=5, pady=5)
        ttk.Button(gyro_auto, text="应用并保存", command=self.jy_gyro_auto_apply).grid(row=2, column=2, padx=5, pady=5)
        self.gyro_auto_status = tk.StringVar(value="尚未读取")
        ttk.Label(gyro_auto, textvariable=self.gyro_auto_status).grid(row=2, column=3, sticky="w", padx=5)

        ttk.Label(
            gyro_auto,
            text=(
                PARAM_HELP["GYROCALTIME"] + "\n" + PARAM_HELP["GYROCALITHR"]
                + "\n注意：公开 IIC 文档没有给出单独的“自动校准开/关”寄存器或关闭值。"
                  "因此这个复选框只控制本上位机是否允许写入这两个参数；取消勾选不会向设备写一个未经文档确认的“关闭值”。"
            ),
            wraplength=980,
            justify="left",
        ).grid(row=3, column=0, columnspan=4, sticky="w", padx=12, pady=(2, 7))

        addrbox = ttk.LabelFrame(inner, text="修改JY901B I2C地址")
        addrbox.grid(row=5, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        ttk.Label(addrbox, text="新7位地址：").pack(side="left", padx=(8, 2), pady=6)
        self.jy_new_addr = tk.StringVar(value="0x50")
        ttk.Entry(addrbox, textvariable=self.jy_new_addr, width=10).pack(side="left")
        ttk.Button(addrbox, text="修改地址并保存", command=self.jy_change_address).pack(side="left", padx=8)
        ttk.Label(addrbox, text="范围0x01~0x7F；默认0x50。修改后请重新Ping/扫描确认。 ").pack(side="left", padx=8)

        rsw = ttk.LabelFrame(inner, text="RSW 串口输出内容位掩码")
        rsw.grid(row=6, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        ttk.Label(rsw, text="注意：JY901B的I2C模式不主动回传；这里配置的是传感器自身串口输出内容。 ").grid(row=0, column=0, columnspan=6, sticky="w", padx=8, pady=4)
        self.rsw_vars = {}
        bit_items = [
            (0, "TIME"), (1, "ACC"), (2, "GYRO"), (3, "ANGLE"), (4, "MAG"),
            (5, "PORT"), (6, "PRESS"), (7, "GPS"), (8, "VELOCITY"), (9, "QUATER"), (10, "GSA"),
        ]
        for i, (bit, name) in enumerate(bit_items):
            v = tk.BooleanVar(value=name in {"ACC", "GYRO", "ANGLE", "MAG"})
            self.rsw_vars[bit] = v
            ttk.Checkbutton(rsw, text=name, variable=v).grid(row=1 + i // 6, column=i % 6, sticky="w", padx=8, pady=3)
        ttk.Button(rsw, text="写入 RSW", command=self.jy_apply_rsw).grid(row=3, column=5, sticky="e", padx=8, pady=5)

        note = ttk.LabelFrame(inner, text="协议文档未给完整枚举的功能")
        note.grid(row=7, column=0, columnspan=2, sticky="ew", padx=8, pady=6)
        ttk.Label(
            note,
            text=(
                "GYRORANGE、ACCRANGE、SLEEP、LEDOFF、GPSBAUD、POWONSEND、报警参数等在PDF寄存器表中存在，"
                "但PDF没有给出完整取值定义。为了不猜参数，本程序在“全部寄存器”页提供原始16位读写，"
                "不会擅自给它们编造枚举。实时数据仍严格按PDF公式：±16g、±2000°/s、角度±180°。"
            ),
            wraplength=1000,
            justify="left",
        ).pack(anchor="w", padx=8, pady=6)

        inner.columnconfigure(0, weight=1)
        inner.columnconfigure(1, weight=1)

    # ------------------ JY901B 全部寄存器 ------------------
    def _jy_regs_ui(self):
        top = ttk.Frame(self.jy_regs_tab)
        top.pack(fill="both", expand=True, padx=8, pady=8)

        columns = ("addr", "name", "access", "function", "last")
        self.reg_tree = ttk.Treeview(top, columns=columns, show="headings", height=18)
        self.reg_tree.heading("addr", text="地址")
        self.reg_tree.heading("name", text="寄存器")
        self.reg_tree.heading("access", text="读写")
        self.reg_tree.heading("function", text="功能/说明")
        self.reg_tree.heading("last", text="最近值")
        self.reg_tree.column("addr", width=70, anchor="center")
        self.reg_tree.column("name", width=130)
        self.reg_tree.column("access", width=90, anchor="center")
        self.reg_tree.column("function", width=600)
        self.reg_tree.column("last", width=120, anchor="center")

        sy = ttk.Scrollbar(top, orient="vertical", command=self.reg_tree.yview)
        self.reg_tree.configure(yscrollcommand=sy.set)
        self.reg_tree.pack(side="left", fill="both", expand=True)
        sy.pack(side="right", fill="y")

        for addr, name, access, desc in JY_REGS:
            self.reg_tree.insert("", "end", iid=f"{addr:02X}", values=(f"0x{addr:02X}", name, access, desc, "--"))

        self.reg_tree.bind("<<TreeviewSelect>>", self.on_reg_select)

        edit = ttk.LabelFrame(self.jy_regs_tab, text="选中寄存器")
        edit.pack(fill="x", padx=8, pady=(0, 8))

        self.reg_selected = tk.StringVar(value="请选择寄存器")
        ttk.Label(edit, textvariable=self.reg_selected).grid(row=0, column=0, columnspan=6, sticky="w", padx=8, pady=4)

        ttk.Label(edit, text="原始16位值：").grid(row=1, column=0, sticky="e", padx=5, pady=5)
        self.reg_value = tk.StringVar(value="0x0000")
        ttk.Entry(edit, textvariable=self.reg_value, width=16).grid(row=1, column=1, sticky="w")
        ttk.Button(edit, text="读取选中", command=self.jy_read_selected_reg).grid(row=1, column=2, padx=5)
        ttk.Button(edit, text="写入（自动解锁）", command=lambda: self.jy_write_selected_reg(False)).grid(row=1, column=3, padx=5)
        ttk.Button(edit, text="写入并保存", command=lambda: self.jy_write_selected_reg(True)).grid(row=1, column=4, padx=5)
        ttk.Button(edit, text="读取设备信息组", command=self.jy_read_ext_info).grid(row=1, column=5, padx=5)

        ttk.Label(
            edit,
            text="值可输入十进制或0x十六进制。带符号的零偏/报警值也按16位原码写入，例如 -1 会转换成0xFFFF。JY901L ONLY项在JY901B模式禁止发送。",
            wraplength=1000,
            justify="left",
        ).grid(row=2, column=0, columnspan=6, sticky="w", padx=8, pady=5)

    # ========================================================
    # 串口/USB
    # ========================================================
    def refresh_ports(self):
        vals = [p.device for p in list_ports.comports()]
        self.cb_port["values"] = vals
        if vals and self.port.get() not in vals:
            self.port.set(vals[0])

    def toggle(self):
        if self.serial_opening:
            self._cancel_serial_open("已取消连接")
            return

        if self.ser and self.ser.is_open:
            self.close_serial()
            return

        if not self.port.get():
            messagebox.showwarning("提示", "没有选择COM口")
            return

        port_name = self.port.get()
        self.serial_open_token += 1
        token = self.serial_open_token
        self.serial_opening = True
        self.serial_open_deadline = time.monotonic() + 5.0
        self.btn_conn.config(text="取消连接")
        self.lbl_conn.config(text=f"正在打开 {port_name}…")
        threading.Thread(
            target=self._serial_open_worker,
            args=(token, port_name),
            name="serial-open",
            daemon=True,
        ).start()

    def _serial_open_worker(self, token, port_name):
        candidate = None
        error = None
        traffic = self.__dict__.get("traffic_log")
        probe_frame = None
        try:
            # Windows上的蓝牙/异常虚拟COM可能在CreateFile阶段长时间阻塞，
            # 因此整个打开和设备握手都只能放在后台线程。
            candidate = serial.Serial(
                port_name, 460800, timeout=0, write_timeout=0.5
            )
            try:
                candidate.reset_input_buffer()
            except (AttributeError, OSError):
                pass

            # 只有本项目STM32网关会正确返回带CRC的ECHO帧。这样选到
            # GPS、蓝牙或其他串口时不会被误报为“已连接”。
            probe_seq = 0xFE
            probe_payload = b"STM32-GW?"
            probe_frame = build_frame(CMD_ECHO, probe_seq, probe_payload)
            try:
                count = candidate.write(probe_frame)
            except Exception as exc:
                if traffic is not None:
                    traffic.record("TX", token, probe_frame, "write_error", str(exc))
                raise
            if traffic is not None:
                traffic.written(token, probe_frame, count)
            probe_parser = FrameParser()
            handshake_deadline = time.monotonic() + 2.0
            matched = False
            while time.monotonic() < handshake_deadline:
                waiting = min(int(candidate.in_waiting), 512)
                if waiting:
                    data = candidate.read(waiting)
                    if traffic is not None:
                        traffic.record("RX", token, data)
                    for cmd, seq, payload in probe_parser.feed(data):
                        if cmd == RSP_ECHO and seq == probe_seq and payload == probe_payload:
                            matched = True
                            break
                if matched:
                    break
                time.sleep(0.01)
            if not matched:
                raise TimeoutError("串口已打开，但未收到本项目协议握手。F407请检查板载USB及应用启动；F103直连请检查460800和TX/RX接线")
            # 握手后改为后台限时阻塞读：数据到达即唤醒，不靠Windows短sleep轮询。
            # 超时只用于空闲时检查连接代次；这不改变协议/事务超时门限。
            candidate.timeout = SERIAL_READ_TIMEOUT_S
        except Exception as exc:
            error = exc
            if candidate is not None:
                try:
                    candidate.close()
                except Exception:
                    pass
                candidate = None
        self.serial_open_results.put((token, port_name, candidate, error))

    def _cancel_serial_open(self, status_text):
        self.serial_open_token += 1
        self.serial_opening = False
        self.serial_open_deadline = 0.0
        self.btn_conn.config(text="连接")
        self.lbl_conn.config(text=status_text)

    def _finish_serial_open(self, token, port_name, candidate, error):
        if token != self.serial_open_token or not self.serial_opening:
            if candidate is not None:
                try:
                    candidate.close()
                except Exception:
                    pass
            return

        self.serial_opening = False
        self.serial_open_deadline = 0.0
        if error is not None or candidate is None:
            self.ser = None
            self.btn_conn.config(text="连接")
            self.lbl_conn.config(text="连接失败")
            messagebox.showerror("打开失败", str(error or "未知串口错误"))
            return

        self.ser = candidate
        self.parser = FrameParser()
        self.pending.clear()
        self.serial_tx_queue = TxQueue(maxsize=128)
        self._seq_quarantine_until = {}
        self._seq_tx_pending = set()
        threading.Thread(
            target=self._serial_tx_worker,
            args=(token, candidate, self.serial_tx_queue),
            name="serial-tx",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._serial_rx_worker,
            args=(token, candidate),
            name="serial-rx",
            daemon=True,
        ).start()
        self.btn_conn.config(text="断开")
        self.lbl_conn.config(text=f"已连接 {port_name}")
        self.log(f"OPEN {port_name}（STM32协议握手通过）")
        self.vehicle.connected()

    def _serial_tx_worker(self, token, serial_port, tx_queue):
        # 每个连接独立保存；旧线程结束不能释放新连接同SEQ的预留。
        tx_pending = self.__dict__.get("_seq_tx_pending", set())
        flash_deadline = 0.0
        traffic = self.__dict__.get("traffic_log")
        while True:
            control_generation=self.__dict__.get('_tx_control_generation',0)
            try:
                if isinstance(tx_queue,TxQueue):frame,wait_age=tx_queue.get_timed(timeout=.1)
                else:frame=tx_queue.get(timeout=.1);wait_age=0.
            except queue.Empty:
                if token != self.serial_open_token or not serial_port.is_open:
                    return
                continue
            if frame is None or token != self.serial_open_token:
                return
            try:
                dequeued_at=time.perf_counter()
                if isinstance(tx_queue,TxQueue) and tx_priority(frame[2],frame[6:-2])==1 and wait_age>.100:
                    self.serial_tx_results.put((token,TxExpired(frame[3],generation=control_generation)))
                    continue
                now = time.monotonic()
                # 仅合法本机BEGIN后的擦除窗口可延长写等待，不能让正常控制在OS中积压数秒。
                if len(frame)==22 and frame[2]==0x40 and frame[4:8]==b"\x0e\x00\x40\x00":flash_deadline=now+5.0
                deadline=now+max(.5,flash_deadline-now);offset=0
                while offset<len(frame):
                    if token!=self.serial_open_token:return
                    remaining=deadline-(now if offset==0 else time.monotonic())
                    if remaining<=0:raise TimeoutError('串口整帧写入超时')
                    serial_port.write_timeout=remaining
                    # STOP可发生在writer已取帧但尚未写USB期间；先撤销旧代次，不能晚到再启动。
                    if offset==0 and tx_priority(frame[2],frame[6:-2])==1:
                        cancelled=control_generation!=self.__dict__.get('_tx_control_generation',0)
                        stale=isinstance(tx_queue,TxQueue) and wait_age+time.perf_counter()-dequeued_at>.100
                        if cancelled or stale:
                            self.serial_tx_results.put((token,TxExpired(frame[3], '停止已撤销未写出的控制请求' if cancelled else None,control_generation)))
                            break
                    part=frame[offset:];count=serial_port.write(part)
                    if not isinstance(count,int) or not 0<count<=len(part):raise OSError('串口write未完整接收数据')
                    if traffic is not None:traffic.written(token,part,count)
                    offset+=count
            except Exception as exc:
                if traffic is not None:
                    traffic.record("TX", token, frame, "write_error", str(exc))
                self.serial_tx_results.put((token, exc))
                return
            finally:
                tx_pending.discard(frame[3])

    def _serial_rx_worker(self, token, serial_port):
        """Parse frames off the Tk thread and timestamp receipt immediately.

        Capturing t3 here avoids Tk polling/dispatch delay becoming part
        of the PC/F407 clock-offset estimate.
        """
        parser = FrameParser()
        traffic = self.__dict__.get("traffic_log")
        try:
            while token == self.serial_open_token and serial_port.is_open:
                # 无缓存时等首字节；有缓存时批量读，read不进入Tk线程。
                # 保留CRC分帧、真实read完成时间和旧连接token隔离。
                waiting = max(1, min(int(serial_port.in_waiting), 4096))
                data = serial_port.read(waiting)
                # 先保留原链路的read完成时戳，日志开销不得计入时钟同步接收时刻。
                rx_pc_us = time.perf_counter_ns() // 1000
                # 原始块在CRC解析/遥测合并前记录，包含半帧、连帧和错误字节。
                if traffic is not None:
                    traffic.record("RX", token, data)
                if token != self.serial_open_token:
                    return  # read等待期间可能已断开/重连，不让旧帧覆盖新连接缓存。
                if not data:
                    continue
                # 同批解析帧共享上面的read完成时戳，不是硬件采样时刻。
                for cmd, seq, payload in parser.feed(data):
                    if cmd == 0xE0:
                        self.vehicle.inbox.offer(token, rx_pc_us, payload)
                        continue
                    try:
                        self.serial_rx_frames.put_nowait(
                            (token, rx_pc_us, cmd, seq, payload)
                        )
                    except queue.Full:
                        raise BufferError("串口接收帧队列溢出")
        except Exception as exc:
            if token == self.serial_open_token:
                self.serial_rx_results.put((token, exc))

    def close_serial(self, _final=False):
        vehicle = self.__dict__.get("vehicle")
        if not _final and vehicle and vehicle.online and self.ser and self.ser.is_open:
            if self.__dict__.get("_closing", False):
                return
            try:
                vehicle.stop()
            except (ValueError, RuntimeError):
                pass
            vehicle.disconnected()
            self._closing = True
            # Give the existing TX worker a bounded opportunity to send STOP.
            # This is not a hardware acknowledgement; firmware lease remains the fallback.
            self.after(100, lambda: self.close_serial(_final=True))
            return
        self._closing = False
        if vehicle:
            vehicle.disconnected()
        if self.serial_opening:
            self._cancel_serial_open("未连接")
        else:
            self.serial_open_token += 1
        if self.serial_tx_queue is not None:
            try:
                self.serial_tx_queue.put_nowait(None)
            except queue.Full:
                pass
        self.serial_tx_queue = None
        self.jy_live_running = False
        self.pose_running = False
        self.f407_running = False
        self.f407_request_pending = False
        self.f407_pc_sync_pending = False
        self.f407_pc_sync_seq = None
        self.f407_pc_sync_valid = False
        self.f407_pc_sync_samples.clear()
        self.f407_pc_sync_rebase_samples.clear()
        self.f407_pc_sync_rtt_rejects = 0
        self.f407_pc_sync_offset_rejects = 0
        self.f407_sample_pc_us = None
        self.f407_last_sync_clock_us = None
        self.f407_protocol_received = False
        self.f407_protocol_compatible = False
        self.f103_protocol_compatible = False
        self.f407_capabilities = 0
        self.f407_system_pending = False
        self.f407_pps_supported = False
        self.f407_pps_next = 0.0
        self.f407_pps_received_at = 0.0
        self.f407_pps_summary = "PPS：等待能力协商"
        self.f407_recovery_diag_supported = False
        if self.f407_system_seq is not None:
            self.pending.pop(self.f407_system_seq, None)
        self.f407_system_seq = None
        self.f407_boot_id = None
        self.f103_boot_id = None
        self.f407_tick_generation += 1
        self.motor_running = False
        self.motor_run_kind = None
        self.motor_run_raw = None
        self.motor_run_can_id = None
        self.motor_tick_generation += 1
        self.motor_status_pending = False
        self.motor_rx_pending = False
        if self.motor_status_seq is not None:
            self.pending.pop(self.motor_status_seq, None)
        if self.motor_rx_seq is not None:
            self.pending.pop(self.motor_rx_seq, None)
        self.motor_status_seq = None
        self.motor_rx_seq = None
        self.motor_rx_streams.clear()
        if self.f407_pending_seq is not None:
            self.pending.pop(self.f407_pending_seq, None)
        self.f407_pending_seq = None
        self.pose_diag_running = False
        self.pose_diag_points = []
        if hasattr(self, "pose_diag_btn"):
            self.pose_diag_btn.config(text="开始性能自检")
        self.pose_tick_generation += 1
        self.pose_request_pending = False
        if self.pose_pending_seq is not None:
            self.pending.pop(self.pose_pending_seq, None)
        self.pose_pending_seq = None
        if self.mag_cal_window is not None and self.mag_cal_window.winfo_exists():
            try:
                self.mag_cal_window.stop_sampling_only()
            except Exception:
                pass
        if hasattr(self, "jy_live_btn"):
            self.jy_live_btn.config(text="开始实时读取")
        if hasattr(self, "pose_btn"):
            self.pose_btn.config(text="开始姿态显示")
        if hasattr(self, "f407_btn"):
            self.f407_pps_received_at = 0.0
            self.f407_pps_summary = "PPS：诊断轮询已停止"
            self.refresh_f407_system_text()
            self.f407_btn.config(text="开始407接收显示")
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.btn_conn.config(text="连接")
        self.lbl_conn.config(text="未连接")

    def _allocate_seq(self, background=False):
        now = time.perf_counter()
        quarantine = self.__dict__.setdefault("_seq_quarantine_until", {})
        tx_pending = self.__dict__.setdefault("_seq_tx_pending", set())
        # 每次分配都观察全部已退役ID，不能等轮转再次选中它才开始隔离。
        # 否则第256次之后会把早已完成的整池ID同时隔离，连续OTA在中途断链。
        # 事务和实际TX都结束后才起算；仍须完整等待250ms，未完成ID绝不复用。
        for retired, deadline in quarantine.items():
            if deadline is None and retired not in self.pending and retired not in tx_pending:
                quarantine[retired] = time.perf_counter() + .25
        for _ in range(256):
            seq = self.seq
            self.seq = (self.seq + 1) & 0xFF
            if background and seq>=224:continue
            if seq in self.pending or seq in tx_pending:
                continue
            if seq in quarantine:
                if quarantine[seq] is None:
                    # 首次观察到旧事务已结束且TX已交付后，再隔离完整250ms。
                    # 不从请求排队起算，否则长队列/长Flash事务结束时窗口早已过期。
                    quarantine[seq] = time.perf_counter() + .25
                if now <= quarantine[seq]:
                    continue
            return seq
        return None

    def cancel_pending(self,seq):
        self.pending.pop(seq,None);self._pending_since.pop(seq,None)
        lane=self.__dict__.get('serial_tx_queue')
        # 仅撤销尚未交给writer的帧；在途SEQ继续保留，不能提前复用。
        if isinstance(lane,TxQueue) and lane.cancel(seq):self.__dict__.get('_seq_tx_pending',set()).discard(seq)

    def send_frame(self, cmd, payload, context=None):
        vehicle = self.__dict__.get("vehicle")
        self.last_send_error=''
        if self.__dict__.get("_closing", False):
            self.last_send_error='串口正在关闭';return None
        if vehicle:
            try:
                vehicle.legacy_guard(cmd, payload)
            except ValueError as exc:
                vehicle.result.set(str(exc))
                if cmd == CMD_JY901B:
                    self.jy_device_status.set(str(exc))
                    self.jy_live_running = self.pose_running = False
                    self.jy_live_btn.config(text="开始实时读取")
                    self.pose_btn.config(text="开始姿态显示")
                    return None
                raise
        # STOP must not sit behind queued motion/debug traffic.
        if cmd == 0x40 and payload == b"\x03" and self.serial_tx_queue is not None:
            self._tx_control_generation=self.__dict__.get('_tx_control_generation',0)+1
            lane=self.serial_tx_queue
            if isinstance(lane,TxQueue):
                discarded=lane.discard_for_stop()
            else:
                # 兼容离线Queue替身；生产串口始终使用有优先级/锁的TxQueue。
                discarded=[];kept=[]
                while True:
                    try:
                        frame=lane.get_nowait()
                        (kept if frame is None or tx_priority(frame[2],frame[6:-2])==2 else discarded).append(frame)
                    except queue.Empty:break
                for frame in kept:lane.put_nowait(frame)
            for stale in discarded:
                self.pending.pop(stale[3],None)
                self._pending_since.pop(stale[3],None)
                self.__dict__.get('_seq_tx_pending',set()).discard(stale[3])
                if vehicle:
                    job=vehicle.session.jobs.pop(stale[3],None)
                    if job and job[2]:
                        try:job[2](None,'STOP 取消尚未发送的控制/查询')
                        except Exception as exc:self.last_stop_callback_error=str(exc)
        if not self.ser or not self.ser.is_open or self.serial_tx_queue is None:
            messagebox.showwarning("提示", "请先打开F103 USB-TTL或F407 USB CDC串口")
            return None

        kind=tx_priority(cmd,payload)
        lane=self.serial_tx_queue
        if kind==3 and isinstance(lane,TxQueue) and lane.background_pending(cmd,payload,self.pending):
            self.last_send_error='相同只读查询已排队，本次合并';return None
        seq = self._allocate_seq(background=kind==3)
        if seq is None:
            self.last_send_error='事务ID仍在发送/等待回复/250ms隔离窗口'
            self.log("SEQ仍在发送/事务/250ms隔离窗口；命令未发送，未覆盖旧上下文")
            return None
        frame = build_frame(cmd, seq, payload)
        # 必须先预留再入队；否则TX线程可能已结束，前台却随后留下永久预留。
        self._seq_quarantine_until[seq] = None
        self._seq_tx_pending.add(seq)
        try:
            self.serial_tx_queue.put_nowait(frame)
        except queue.Full:
            self._seq_tx_pending.discard(seq)
            self.last_send_error='后台查询已限流' if kind==3 else '串口发送队列拥塞'
            self.log("TX队列已满，命令未发送")
            self.lbl_conn.config(text="发送拥塞")
            return None
        if context is not None:
            if context[0] == 'motor_cmd':
                # UI上下文记录发送时的STOP代次；晚到失效通知不能误伤后来同SEQ的新控制。
                context=(*context[:3],self.__dict__.get('_tx_control_generation',0))
            self.pending[seq] = context
            self._pending_since[seq] = time.monotonic()
        if not context or context[0] not in (
                "vqf_pose", "f407_pose", "f407_time_sync", "f407_system", "device_versions",
                "motor_cmd", "motor_status", "motor_rx", "vehicle"):
            self.log(f"TX CMD=0x{cmd:02X} SEQ={seq} LEN={len(payload)}\n   {hx(frame)}")
        return seq

    # ========================================================
    # 原通用命令
    # ========================================================
    def send_echo(self):
        try:
            s = self.echo_in.get("1.0", "end-1c")
            p = parse_hex(s) if self.echo_mode.get() == "HEX" else s.encode("utf-8")
            self.send_frame(CMD_ECHO, p)
        except Exception as e:
            messagebox.showerror("ECHO输入错误", str(e))

    def send_i2c(self):
        try:
            addr = int(self.i2c_addr.get(), 0)
            mode_map = {
                "Write": I2C_OP_WRITE,
                "Read": I2C_OP_READ,
                "Write + Read": I2C_OP_WRITE_READ,
                "Register Read": I2C_OP_MEM_READ8,
                "Register Write": I2C_OP_MEM_WRITE8,
            }
            op = mode_map[self.i2c_mode.get()]
            rx = int(self.i2c_rx.get(), 0)
            tx = parse_hex(self.i2c_tx.get("1.0", "end-1c"))

            if not 0 <= addr <= 0x7F:
                raise ValueError("I2C地址必须是7位0x00~0x7F")
            if not 0 <= rx <= 252:
                raise ValueError("读取长度范围0~252")
            if op == I2C_OP_READ:
                tx = b""
            if op == I2C_OP_MEM_READ8 and len(tx) != 1:
                raise ValueError("Register Read 的发送HEX必须恰好1字节：寄存器地址")
            if op == I2C_OP_MEM_WRITE8 and len(tx) < 2:
                raise ValueError("Register Write 至少需要：寄存器地址 + 1字节数据")

            p = bytes([addr, op]) + struct.pack("<HH", rx, len(tx)) + tx
            self.send_frame(CMD_I2C, p)
        except Exception as e:
            messagebox.showerror("I2C输入错误", str(e))

    def send_can(self):
        try:
            typ = 0 if self.can_type.get() == "标准帧" else 1
            txid = int(self.can_txid.get(), 0)
            rxid = int(self.can_rxid.get(), 0)
            tout = int(self.can_to.get(), 0)
            data = parse_hex(self.can_data.get("1.0", "end-1c"))

            if len(data) > 8:
                raise ValueError("经典CAN单帧最多8字节")
            if typ == 0 and not 0 <= txid <= 0x7FF:
                raise ValueError("标准帧TX ID范围0~0x7FF")
            if typ == 1 and not 0 <= txid <= 0x1FFFFFFF:
                raise ValueError("扩展帧TX ID范围0~0x1FFFFFFF")
            if rxid != 0xFFFFFFFF:
                if typ == 0 and not 0 <= rxid <= 0x7FF:
                    raise ValueError("标准帧RX ID范围0~0x7FF或0xFFFFFFFF")
                if typ == 1 and not 0 <= rxid <= 0x1FFFFFFF:
                    raise ValueError("扩展帧RX ID范围0~0x1FFFFFFF或0xFFFFFFFF")
            if not 0 <= tout <= 65535:
                raise ValueError("超时范围0~65535ms")

            p = bytes([typ]) + struct.pack("<IIH", txid, rxid, tout) + bytes([len(data)]) + data
            self.send_frame(CMD_CAN, p)
        except Exception as e:
            messagebox.showerror("CAN输入错误", str(e))

    # ========================================================
    # JY901B 命令发送
    # ========================================================
    def _load_vqf_settings(self):
        default = [1.0, 1.0, 1.0]
        try:
            with open(self.vqf_settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            values = [float(x) for x in data.get("gyro_scale", default)]
            if len(values) != 3 or any(not 0.8 <= x <= 1.2 for x in values):
                raise ValueError("gyro_scale超出0.8~1.2")
            return values
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return default

    def _save_vqf_settings(self):
        temp_path = self.vqf_settings_path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump({"gyro_scale": self.vqf_gyro_scale}, f, indent=2)
            f.write("\n")
        os.replace(temp_path, self.vqf_settings_path)

    def get_jy_addr(self) -> int:
        addr = int(self.jy_addr.get().strip(), 0)
        if not 1 <= addr <= 0x7F:
            raise ValueError("JY901B I2C地址必须为0x01~0x7F")
        return addr

    # ------------------ F103端VQF姿态 ------------------
    def pose_send_tuning(self, scale=None, silent=False, reset_after=False):
        values = list(self.vqf_gyro_scale if scale is None else scale)
        try:
            if len(values) != 3 or any(not 0.8 <= float(x) <= 1.2 for x in values):
                raise ValueError("陀螺比例必须有3项，且每项范围为0.8~1.2")
            payload = bytes([JY_SUB_VQF_TUNING, 1]) + struct.pack(
                "<3f", *(float(x) for x in values)
            )
            return self.send_frame(
                CMD_JY901B, payload,
                context=("vqf_tuning", tuple(values), bool(reset_after), bool(silent)),
            )
        except Exception as e:
            if not silent:
                messagebox.showerror("VQF比例参数错误", str(e))
            return None

    def pose_read_tuning(self):
        return self.send_frame(
            CMD_JY901B, bytes([JY_SUB_VQF_TUNING, 0]),
            context=("vqf_tuning_read",),
        )

    def vqf_set_mag_calibration(self, offset, matrix):
        try:
            flat_offset = [float(x) for x in offset]
            flat_matrix = [float(matrix[r][c]) for r in range(3) for c in range(3)]
            if len(flat_offset) != 3 or len(flat_matrix) != 9:
                raise ValueError("磁场校准参数尺寸错误")
            payload = bytes([JY_SUB_MAG_CAL_MATRIX, 1]) + struct.pack(
                "<12f", *(flat_offset + flat_matrix)
            )
            return self.send_frame(
                CMD_JY901B, payload, context=("vqf_mag_cal_save",)
            )
        except Exception as exc:
            messagebox.showerror("保存磁场矩阵失败", str(exc))
            return None

    @staticmethod
    def _diagnostic_percentile(values, percentile):
        if not values:
            return 0.0
        ordered = sorted(values)
        index = int(round((len(ordered) - 1) * percentile))
        return float(ordered[max(0, min(index, len(ordered) - 1))])

    def pose_diagnostic_toggle(self):
        if self.pose_diag_running:
            self.pose_diag_running = False
            self.pose_diag_btn.config(text="开始性能自检")
            self.pose_diag_text.set("性能自检已取消")
            return
        if not self.pose_running:
            messagebox.showwarning("性能自检", "请先启动VQF姿态显示。")
            return
        try:
            duration = int(self.pose_diag_duration.get().replace("秒", ""))
        except ValueError:
            duration = 30
        self.pose_diag_points = []
        self.pose_diag_started = time.monotonic()
        self.pose_diag_target_seconds = duration
        self.pose_diag_running = True
        self.pose_diag_btn.config(text="取消自检")
        self.pose_diag_text.set(
            f"正在检测{duration}秒：可以正常转动，但不要在P4读写/校准寄存器…"
        )

    def _pose_diagnostic_add(self, point):
        self.pose_last_perf = point
        if not self.pose_diag_running:
            return
        if point["sample_time_us"] == 0 or not point["valid"]:
            self.pose_diag_text.set("等待有效姿态和微秒时间戳…")
            return
        self.pose_diag_points.append(point)
        elapsed = time.monotonic() - self.pose_diag_started
        remaining = max(0.0, self.pose_diag_target_seconds - elapsed)
        self.pose_diag_text.set(
            f"自检中：剩余{remaining:4.1f}s · I²C {point['i2c_us']:.0f}us · "
            f"计算 {point['processing_us']:.0f}us · 调度迟到 {point['schedule_us']:.0f}us"
        )
        if elapsed >= self.pose_diag_target_seconds:
            self._finish_pose_diagnostic()

    def _finish_pose_diagnostic(self):
        self.pose_diag_running = False
        self.pose_diag_btn.config(text="开始性能自检")
        points = self.pose_diag_points
        if len(points) < 5:
            self.pose_diag_text.set("有效数据不足，自检未完成")
            messagebox.showwarning("性能自检", "收到的有效数据不足，请检查连接后重试。")
            return

        first, last = points[0], points[-1]
        elapsed_device = (last["sample_time_us"] - first["sample_time_us"]) / 1_000_000.0
        elapsed_device = max(elapsed_device, 1e-6)
        sample_delta = max(0, last["samples"] - first["samples"])
        filter_delta = max(0, last["filter_steps"] - first["filter_steps"])
        fail_delta = max(0, last["failures"] - first["failures"])
        overrun_delta = max(0, last["overruns"] - first["overruns"])
        reject_delta = max(0, last["gap_rejects"] - first["gap_rejects"])
        tick_delta = max(0, last["timer_ticks"] - first["timer_ticks"])
        tx_drop_delta = max(0, last["tx_drops"] - first["tx_drops"])
        rx_overflow_delta = max(0, last["rx_overflows"] - first["rx_overflows"])
        uart_error_delta = max(0, last["uart_errors"] - first["uart_errors"])
        crc_error_delta = max(0, last["crc_errors"] - first["crc_errors"])
        i2c_berr_delta = max(0, last["i2c_berr"] - first["i2c_berr"])
        i2c_arlo_delta = max(0, last["i2c_arlo"] - first["i2c_arlo"])
        i2c_af_delta = max(0, last["i2c_af"] - first["i2c_af"])
        i2c_timeout_delta = max(0, last["i2c_timeout"] - first["i2c_timeout"])
        i2c_other_delta = max(0, last["i2c_other"] - first["i2c_other"])
        i2c_busy_delta = max(0, last["i2c_start_busy"] - first["i2c_start_busy"])
        sample_hz = sample_delta / elapsed_device
        filter_hz = filter_delta / elapsed_device
        timer_hz = tick_delta / elapsed_device if tick_delta else 0.0

        periods = [p["period_ms"] for p in points if p["period_ms"] > 0.0]
        i2c_values = [p["i2c_us"] for p in points if p["i2c_us"] > 0.0]
        processing_values = [p["processing_us"] for p in points if p["processing_us"] > 0.0]
        schedule_values = [p["schedule_us"] for p in points]
        mean_period = statistics.fmean(periods) if periods else 0.0
        mean_i2c = statistics.fmean(i2c_values) if i2c_values else 0.0
        p95_i2c = self._diagnostic_percentile(i2c_values, 0.95)
        mean_processing = statistics.fmean(processing_values) if processing_values else 0.0
        p95_processing = self._diagnostic_percentile(processing_values, 0.95)
        p95_schedule = self._diagnostic_percentile(schedule_values, 0.95)
        max_schedule = max(schedule_values) if schedule_values else 0.0
        attempts = max(1, sample_delta + fail_delta)
        fail_rate = fail_delta * 100.0 / attempts
        i2c_occupancy = mean_i2c / 10000.0 * 100.0

        if 99.0 <= sample_hz <= 101.0 and overrun_delta == 0 and reject_delta == 0:
            frequency_advice = "100 Hz合适：实际采样率稳定，不需要降频。"
        elif 98.0 <= sample_hz <= 102.0 and overrun_delta <= 1:
            frequency_advice = "100 Hz基本可用，但建议延长到60秒复测。"
        else:
            frequency_advice = "100 Hz当前不够稳定：先处理I²C错误/计算余量，再决定降到80 Hz。"

        if fail_delta:
            i2c_advice = (
                f"本次新增{fail_delta}次I²C失败（{fail_rate:.3f}%）：先检查10 cm内短线、4.7 kΩ上拉和共地；"
                "DMA不能修复总线电气错误。修好后可对比测试400 kHz。"
            )
        elif mean_i2c <= 2500.0:
            i2c_advice = (
                f"100 kHz I²C占用约{i2c_occupancy:.1f}%周期，当前足够；改400 kHz只增加余量，不是必须。"
            )
        else:
            i2c_advice = "I²C占用偏高；建议先试400 kHz并再次运行本自检。"

        if processing_values and p95_processing > 5500.0:
            dma_advice = (
                "主要压力来自F103无FPU下的VQF计算；I²C DMA只能减少少量中断开销，不能解决主要耗时。"
            )
        elif overrun_delta == 0 and p95_schedule < 2000.0 and fail_delta == 0:
            dma_advice = "暂时不需要I²C DMA：没有新增超时且95%调度迟到低于2 ms。"
        else:
            dma_advice = "存在调度抖动；排除接线/I²C错误后，再考虑I²C RX DMA并做前后对比。"

        report = (
            f"检测时长：{elapsed_device:.2f}s\n"
            f"TIM2/成功采样/滤波：{timer_hz:.2f} / {sample_hz:.2f} / {filter_hz:.2f} Hz\n"
            f"估计周期：{mean_period:.4f} ms\n"
            f"I²C：平均{mean_i2c:.1f} us，P95={p95_i2c:.1f} us，占10 ms周期{i2c_occupancy:.1f}%\n"
            f"VQF处理：平均{mean_processing:.1f} us，P95={p95_processing:.1f} us\n"
            f"调度迟到：P95={p95_schedule:.1f} us，采样点最大={max_schedule:.1f} us\n"
            f"新增失败/超时/丢弃：{fail_delta}/{overrun_delta}/{reject_delta}\n"
            f"I²C错误分类 BERR/ARLO/AF/TIMEOUT/OTHER/BUSY："
            f"{i2c_berr_delta}/{i2c_arlo_delta}/{i2c_af_delta}/"
            f"{i2c_timeout_delta}/{i2c_other_delta}/{i2c_busy_delta}\n"
            f"新增串口TX丢帧/RX溢出/UART错误/CRC错误："
            f"{tx_drop_delta}/{rx_overflow_delta}/{uart_error_delta}/{crc_error_delta}\n\n"
            f"结论：\n1. {frequency_advice}\n2. {i2c_advice}\n3. {dma_advice}"
        )
        self.pose_diag_text.set(
            f"完成：采样{sample_hz:.2f}Hz · I²C失败+{fail_delta} · 超时+{overrun_delta} · 点击可重新测试"
        )
        self.log("性能自检完成\n" + report.replace("\n", " | "))
        messagebox.showinfo("F103 VQF性能自检结果", report)

    def pose_calibration_start(self):
        if not self.pose_running or self.pose_last_yaw_cont is None:
            messagebox.showwarning("360°校准", "请先启动第2页姿态显示并等待角度有效。")
            return
        if not self.pose_mode.get().startswith("6轴"):
            messagebox.showwarning("360°校准", "请先切换到6轴VQF，再开始360°校准。")
            return
        self.pose_cal_start_yaw = self.pose_last_yaw_cont
        self.pose_cal_text.set("已开始：保持水平，向同一方向转动整整360°，然后点“完成”。")

    def pose_calibration_finish(self):
        if self.pose_cal_start_yaw is None or self.pose_last_yaw_cont is None:
            messagebox.showwarning("360°校准", "请先点击“1. 开始记录”。")
            return
        measured = abs(self.pose_last_yaw_cont - self.pose_cal_start_yaw)
        self.pose_cal_start_yaw = None
        if not 300.0 <= measured <= 420.0:
            self.pose_cal_text.set(f"本次测得{measured:.2f}°，未应用；请只转一整圈后重试。")
            messagebox.showwarning(
                "360°校准无效",
                f"本次只测到 {measured:.2f}°。要求300°~420°，并且只能同向转一整圈。",
            )
            return

        new_scale = list(self.vqf_gyro_scale)
        new_scale[2] *= 360.0 / measured
        if not 0.8 <= new_scale[2] <= 1.2:
            self.pose_cal_text.set("计算出的比例异常，未应用。")
            messagebox.showerror("360°校准失败", f"计算比例 {new_scale[2]:.6f} 超出安全范围。")
            return

        self.pose_cal_text.set(
            f"本次测得{measured:.2f}°，正在应用Z轴比例{new_scale[2]:.6f}…"
        )
        self.pose_send_tuning(new_scale, reset_after=True)

    def pose_calibration_reset(self):
        self.pose_cal_start_yaw = None
        self.pose_cal_text.set("正在恢复陀螺比例1.0…")
        self.pose_send_tuning([1.0, 1.0, 1.0], reset_after=True)

    def pose_control(self, action, start_display=False):
        try:
            addr = self.get_jy_addr()
            seq = self.send_frame(
                CMD_JY901B,
                bytes([JY_SUB_VQF_CONTROL, addr, action & 0xFF]),
                context=("vqf_control", action),
            )
            if seq is None:
                return
            if action == 0:
                self.pose_status.set("F103端VQF已请求停止")
            elif action == 1:
                self.pose_status.set("正在启动并复位F103端VQF…")
            elif action == 5:
                self.pose_status.set("正在启动显示（保留已学习的陀螺零偏）…")
            else:
                self.pose_status.set("正在复位姿态零点…")
            if start_display:
                self.pose_running = True
                self.pose_tick_generation += 1
                generation = self.pose_tick_generation
                self.pose_request_pending = False
                self.pose_btn.config(text="停止姿态显示")
                self.after(80, lambda: self.pose_tick(generation))
        except Exception as e:
            messagebox.showerror("VQF控制错误", str(e))

    def pose_apply_mode(self, silent=False):
        try:
            addr = self.get_jy_addr()
            use_mag = self.pose_mode.get().startswith("9轴")
            action = 4 if use_mag else 3
            seq = self.send_frame(
                CMD_JY901B,
                bytes([JY_SUB_VQF_CONTROL, addr, action]),
                context=("vqf_mode", 9 if use_mag else 6),
            )
            if seq is not None and not silent:
                self.pose_status.set(f"正在切换到{'9轴' if use_mag else '6轴'}VQF…")
        except Exception as e:
            if not silent:
                messagebox.showerror("VQF模式切换错误", str(e))

    def pose_toggle(self):
        if self.pose_running:
            self.pose_running = False
            if self.pose_diag_running:
                self.pose_diag_running = False
                self.pose_diag_btn.config(text="开始性能自检")
                self.pose_diag_text.set("姿态显示已停止，性能自检已取消")
            self.pose_tick_generation += 1
            self.pose_request_pending = False
            if self.pose_pending_seq is not None:
                self.pending.pop(self.pose_pending_seq, None)
            self.pose_pending_seq = None
            self.pose_btn.config(text="开始姿态显示")
            self.pose_status.set("画面已暂停；F103端VQF仍在运行")
            return

        if not self.ser or not self.ser.is_open:
            messagebox.showwarning("提示", "请先打开F103的USB-TTL COM口")
            return
        # F103 Flash中的标定值是权威来源；连接新的电脑时不能用本地JSON覆盖。
        self.pose_read_tuning()
        self.pose_apply_mode(silent=True)
        # Firmware has already been learning gyro bias since boot. Starting the
        # display must not erase that estimate immediately before motion.
        self.pose_control(5, start_display=True)

    def pose_tick(self, generation=None):
        if generation is None:
            generation = self.pose_tick_generation
        if not self.pose_running or generation != self.pose_tick_generation:
            return
        if not self.ser or not self.ser.is_open:
            self.pose_running = False
            self.pose_request_pending = False
            self.pose_btn.config(text="开始姿态显示")
            return

        # Do not build an unlimited request queue when USB/I2C is interrupted.
        if self.pose_request_pending and time.monotonic() - self.pose_pending_since > 0.5:
            if self.pose_pending_seq is not None:
                self.pending.pop(self.pose_pending_seq, None)
            self.pose_pending_seq = None
            self.pose_request_pending = False
        if not self.pose_request_pending:
            seq = self.send_frame(
                CMD_JY901B, bytes([JY_SUB_VQF_GET]), context=("vqf_pose",)
            )
            if seq is not None:
                self.pose_request_pending = True
                self.pose_pending_seq = seq
                self.pose_pending_since = time.monotonic()
        self.after(50, lambda: self.pose_tick(generation))

    @staticmethod
    def heading_name(yaw_deg):
        names = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")
        return names[int((yaw_deg + 22.5) // 45.0) % 8]

    def f407_toggle(self):
        if self.f407_running:
            self.f407_running = False
            self.f407_tick_generation += 1
            self.f407_request_pending = False
            self.f407_pc_sync_pending = False
            if self.f407_pending_seq is not None:
                self.pending.pop(self.f407_pending_seq, None)
            self.f407_pending_seq = None
            if self.f407_pc_sync_seq is not None:
                self.pending.pop(self.f407_pc_sync_seq, None)
            self.f407_pc_sync_seq = None
            if self.f407_system_seq is not None:
                self.pending.pop(self.f407_system_seq, None)
            self.f407_system_seq = None
            self.f407_system_pending = False
            self.f407_pps_received_at = 0.0
            self.f407_pps_summary = "PPS：诊断轮询已停止"
            self.refresh_f407_system_text()
            self.f407_btn.config(text="开始407接收显示")
            self.f407_status.set("显示已停止；F407仍在后台接收F103姿态")
            return
        if not self.ser or not self.ser.is_open:
            messagebox.showwarning("提示", "请先连接F407的USB CDC串口")
            return
        self.f407_running = True
        self.f407_tick_generation += 1
        generation = self.f407_tick_generation
        self.f407_request_pending = False
        self.f407_pc_sync_pending = False
        self.f407_pc_sync_seq = None
        self.f407_pc_sync_next = 0.0
        self.f407_pc_sync_warmup = 8
        self.f407_pc_sync_samples.clear()
        self.f407_pc_sync_rebase_samples.clear()
        self.f407_pc_sync_valid = False
        self.f407_pc_sync_rtt_rejects = 0
        self.f407_pc_sync_offset_rejects = 0
        self.f407_sample_pc_us = None
        self.f407_last_sync_clock_us = None
        self.f407_protocol_received = False
        self.f407_protocol_compatible = False
        self.f103_protocol_compatible = False
        self.f407_system_pending = False
        self.f407_system_seq = None
        self.f407_diag_next = 0.0
        self.f407_recovery_diag_next = 0.0
        self.f407_info_next = 0.0
        self.f407_diag_summary = "诊断：等待版本与健康数据"
        self.f407_pps_supported = False
        self.f407_pps_next = 0.0
        self.f407_pps_received_at = 0.0
        self.f407_pps_summary = "PPS：等待能力协商"
        self.f407_recovery_diag_supported = False
        self.f407_recovery_diag_summary = "UART恢复：等待能力协商"
        self.f407_protocol_summary = "协议/固件：等待查询　启动纪元：--"
        self.f407_btn.config(text="停止407接收显示")
        self.after(50, lambda: self.f407_tick(generation))

    def f407_apply_mode(self):
        if not self.ser or not self.ser.is_open:
            messagebox.showwarning("提示", "请先连接F407的USB CDC串口")
            return
        if (not self.f407_protocol_received or
                not self.f407_protocol_compatible or
                not self.f103_protocol_compatible):
            messagebox.showwarning("协议未就绪", "请先启动407接收显示，等待F407/F103协议门禁通过后再切换算法。")
            return
        mode = 1 if self.f407_mode.get().startswith("9轴") else 0
        self.f407_status.set(f"正在请求F407切换到{9 if mode else 6}轴VQF……")
        self.send_frame(
            CMD_F407_DEBUG, bytes([F407_SUB_SET_MODE, mode]),
            context=("f407_control", F407_SUB_SET_MODE, mode),
        )

    def f407_control(self, action, silent=False):
        if not self.ser or not self.ser.is_open:
            if not silent:
                messagebox.showwarning("提示", "请先连接F407的USB CDC串口")
            return
        if (not self.f407_protocol_received or
                not self.f407_protocol_compatible or
                not self.f103_protocol_compatible):
            if not silent:
                messagebox.showwarning("协议未就绪", "F407/F103协议协商尚未通过，不会发送控制命令。")
            return
        if not silent:
            names = {0: "停止VQF", 1: "启动并复位VQF", 2: "姿态归零", 5: "启动VQF"}
            self.f407_status.set(f"正在请求F407：{names.get(action, action)}……")
        self.send_frame(
            CMD_F407_DEBUG, bytes([F407_SUB_CONTROL, action & 0xFF]),
            context=("f407_control", F407_SUB_CONTROL, action),
        )

    def f407_request_time_sync(self):
        pc_t0_us = time.perf_counter_ns() // 1000
        seq = self.send_frame(
            CMD_F407_DEBUG,
            bytes([F407_SUB_TIME_SYNC]) + struct.pack("<Q", pc_t0_us),
            context=("f407_time_sync", pc_t0_us),
        )
        if seq is not None:
            self.f407_pc_sync_pending = True
            self.f407_pc_sync_seq = seq
            self.f407_pc_sync_since = time.monotonic()
        return seq

    def f407_request_system(self, sub):
        seq = self.send_frame(
            CMD_SYSTEM_INFO, bytes([sub]),
            context=("f407_system", sub),
        )
        if seq is not None:
            self.f407_system_pending = True
            self.f407_system_seq = seq
            self.f407_system_since = time.monotonic()
        return seq

    def f407_mark_sync_pending(self):
        # 映射过期时撤下上一帧的“全链同步有效”，不能让旧画面伪装实时。
        label = self.__dict__.get("f407_link_text")
        if label is not None:
            text = "PC↔F407对时预热/失效：暂停姿态更新，等待3个新样本；暂无可信PC采样年龄"
            if label.get() != text:
                label.set(text)

    def f407_check_sync_freshness(self, now=None):
        """Expire clock mappings even when pose/status traffic still arrives."""
        if now is None:
            now = time.monotonic()
        # 时钟映射按最后一次有效对时独立过期，姿态或状态持续到达也不得给它续期。
        last = self.__dict__.get("f407_pc_sync_last_good_at", 0.0)
        active = self.f407_pc_sync_valid or bool(self.f407_pc_sync_samples)
        if active and (last <= 0 or now < last or now-last >= PC_F407_SYNC_MAX_AGE_S):
            self.f407_pc_sync_valid = False
            self.f407_pc_sync_samples.clear()
            self.f407_pc_sync_rebase_samples.clear()
            self.f407_pc_sync_last_good_at = 0.0
            self.f407_sample_pc_us = None
            self.f407_pc_sync_next = 0.0
            self.f407_pc_sync_warmup = 3
            self.f407_mark_sync_pending()
            vehicle = self.__dict__.get("vehicle")
            if vehicle:
                vehicle.sync_good_at = 0.0
        return self.f407_pc_sync_valid

    def f407_tick(self, generation=None):
        if generation is None:
            generation = self.f407_tick_generation
        if not self.f407_running or generation != self.f407_tick_generation:
            return
        vehicle=self.__dict__.get('vehicle')
        if vehicle and vehicle.session.status and vehicle.session.status['mode']==0:
            age=time.monotonic()-self.__dict__.get('compact_pose_at',0)
            if age>.25:self.f407_status.set('精简姿态未更新 / 已过期');self.f407_sample_pc_us=None
            self.after(33,lambda:self.f407_tick(generation));return
        if not self.ser or not self.ser.is_open:
            self.f407_running = False
            self.f407_pps_received_at = 0.0
            self.f407_pps_summary = "PPS：诊断轮询已停止"
            self.refresh_f407_system_text()
            self.f407_btn.config(text="开始407接收显示")
            return
        now = time.monotonic()
        self.f407_check_sync_freshness(now)
        if (self.f407_pc_sync_pending and
                now - self.f407_pc_sync_since > 0.5):
            if self.f407_pc_sync_seq is not None:
                self.pending.pop(self.f407_pc_sync_seq, None)
            self.f407_pc_sync_seq = None
            self.f407_pc_sync_pending = False
            self.f407_pc_sync_next = now + 0.2
        if (self.f407_system_pending and
                now - self.f407_system_since > 0.7):
            if self.f407_system_seq is not None:
                self.pending.pop(self.f407_system_seq, None)
            self.f407_system_seq = None
            self.f407_system_pending = False
            self.f407_diag_next = now + 1.0
            self.f407_recovery_diag_next = now + 1.0
        protocol_ready = (
            self.f407_protocol_received and
            self.f407_protocol_compatible and
            self.f103_protocol_compatible
        )
        if not protocol_ready:
            if (not self.f407_system_pending and
                    not self.f407_request_pending and
                    not self.f407_pc_sync_pending and
                    now >= self.f407_info_next):
                if self.f407_request_system(SYSTEM_SUB_PROTOCOL_INFO) is not None:
                    self.f407_info_next = now + 0.5
            self.after(50, lambda: self.f407_tick(generation))
            return

        if self.f407_request_pending and time.monotonic() - self.f407_pending_since > 0.5:
            if self.f407_pending_seq is not None:
                self.pending.pop(self.f407_pending_seq, None)
            self.f407_pending_seq = None
            self.f407_request_pending = False
            self.f407_status.set("F407缓存读取超时")
        if not self.f407_pc_sync_valid:
            self.f407_mark_sync_pending()
            if (not self.f407_system_pending and
                    not self.f407_pc_sync_pending and
                    now >= self.f407_pc_sync_next):
                if self.f407_request_time_sync() is not None:
                    interval = 0.1 if self.f407_pc_sync_warmup > 1 else 1.0
                    self.f407_pc_sync_next = now + interval
            self.after(20, lambda: self.f407_tick(generation))
            return

        if self.__dict__.get("f407_pps_received_at", 0.0):
            self.refresh_f407_system_text()
        # Pose is the real-time lane.  Do not make it wait behind the 1 Hz
        # clock-sync, protocol-info or diagnostic transactions: those old
        # early returns produced a visible periodic freeze and a large PC age.
        if not self.f407_request_pending:
            seq = self.send_frame(
                CMD_F407_DEBUG, bytes([F407_SUB_GET]), context=("f407_pose",)
            )
            if seq is not None:
                self.f407_request_pending = True
                self.f407_pending_seq = seq
                self.f407_pending_since = time.monotonic()

        # Maintenance is a separate low-rate lane.  The protocol already
        # tracks transactions by SEQ, so one maintenance response can coexist
        # with the outstanding pose response without blocking the next view.
        if (not self.f407_system_pending and
                not self.f407_pc_sync_pending and
                now >= self.f407_pc_sync_next):
            if self.f407_request_time_sync() is not None:
                interval = 0.1 if self.f407_pc_sync_warmup > 1 else 1.0
                self.f407_pc_sync_next = now + interval
        elif (not self.f407_system_pending and
              not self.f407_pc_sync_pending):
            if now >= self.f407_info_next:
                if self.f407_request_system(SYSTEM_SUB_PROTOCOL_INFO) is not None:
                    self.f407_info_next = now + 5.0
            elif now >= self.f407_diag_next:
                if self.f407_request_system(SYSTEM_SUB_DIAGNOSTICS) is not None:
                    self.f407_diag_next = now + 1.0
            elif (self.__dict__.get("f407_pps_supported",False) and
                  now >= self.__dict__.get("f407_pps_next",0.0)):
                if self.f407_request_system(SYSTEM_SUB_PPS) is not None:
                    self.f407_pps_next = now + 1.0
            elif (self.f407_recovery_diag_supported and
                  now >= self.f407_recovery_diag_next):
                if self.f407_request_system(SYSTEM_SUB_UART_RECOVERY) is not None:
                    self.f407_recovery_diag_next = now + 1.0
        self.after(F407_POSE_POLL_MS, lambda: self.f407_tick(generation))

    def update_f407_pose_view(self, p, default_mode, cache_fresh, age_us,
                              sync_rtt_us, chain_sync_valid,
                              f407_sample_time_us=None, pc_queue_us=0):
        if len(p) < 232:
            self.f407_status.set(f"F407缓存中的姿态包过短：{len(p)}")
            return
        flags = p[2]
        addr = p[3]
        last_tick, samples, failures, overruns = struct.unpack_from("<IIII", p, 4)
        raw_gyr = struct.unpack_from("<3h", p, 26)
        quat = struct.unpack_from("<4f", p, 32)
        roll, pitch, yaw = struct.unpack_from("<3f", p, 48)
        yaw_cont = struct.unpack_from("<f", p, 60)[0]
        fusion_mode = p[94]
        mag_disturbed = bool(p[95])
        gyro_scale = struct.unpack_from("<3f", p, 96)
        actual_period_ms = struct.unpack_from("<f", p, 108)[0]
        filter_steps = struct.unpack_from("<I", p, 112)[0]
        effective_mode = p[116]
        bias_locked = bool(p[117])
        mag_used = bool(p[118])
        mag_quality = p[119]
        sample_time_us = struct.unpack_from("<Q", p, 120)[0]
        i2c_read_us, schedule_late_us = struct.unpack_from("<2f", p, 128)
        mag_updates, mag_duplicates = struct.unpack_from("<II", p, 136)
        max_sample_gap_ms = struct.unpack_from("<f", p, 144)[0]
        yaw_gap_rejects = struct.unpack_from("<I", p, 148)[0]
        integration_bias_ready = bool(p[152])
        integration_bias = struct.unpack_from("<3f", p, 156)
        processing_us, max_processing_us, max_i2c_us, max_schedule_us = struct.unpack_from(
            "<4f", p, 168
        )
        timer_ticks, tx_drops, rx_overflows, uart_errors, crc_errors = struct.unpack_from(
            "<5I", p, 184
        )
        (last_i2c_error, i2c_berr, i2c_arlo, i2c_af,
         i2c_timeout, i2c_other, i2c_start_busy) = struct.unpack_from("<7I", p, 204)

        roll_deg = math.degrees(roll)
        pitch_deg = math.degrees(pitch)
        yaw_deg = math.degrees(yaw) % 360.0
        yaw_cont_deg = math.degrees(yaw_cont)
        gyr_dps = [raw * 2000.0 / 32768.0 * scale
                   for raw, scale in zip(raw_gyr, gyro_scale)]
        self.f407_vars["roll"].set(f"{roll_deg:+8.2f}")
        self.f407_vars["pitch"].set(f"{pitch_deg:+8.2f}")
        self.f407_vars["yaw"].set(f"{yaw_deg:8.2f}")
        self.f407_vars["yaw_cont"].set(f"{yaw_cont_deg:+8.2f}")
        self.f407_vars["direction"].set(self.heading_name(yaw_deg))
        for key, value in zip(("gx", "gy", "gz"), gyr_dps):
            self.f407_vars[key].set(f"{value:+10.3f}")
        self.f407_canvas.set_pose(quat, yaw_deg)
        self.f407_check_sync_freshness()
        # 逐包更新可信采样映射；长文本诊断降为10Hz，避免Tk重排阻塞收包/姿态绘图。
        # 新鲜度、同步状态或传感器flags改变时立即刷新，不等待节流期限。
        self.f407_sample_pc_us = (float(f407_sample_time_us) - self.f407_minus_pc_us
            if chain_sync_valid and self.f407_pc_sync_valid and f407_sample_time_us else None)
        detail_state = (cache_fresh, chain_sync_valid, self.f407_pc_sync_valid, flags)
        detail_now = time.monotonic()
        if (detail_now < self.__dict__.get("_f407_detail_next", 0.0) and
                detail_state == self.__dict__.get("_f407_detail_state")):
            return
        self._f407_detail_next = detail_now + 0.1
        self._f407_detail_state = detail_state

        self.f407_mode.set(
            "9轴 VQF（使用磁力计）" if fusion_mode == 9 else "6轴 VQF（推荐）"
        )
        self.f407_check_sync_freshness()
        cache_text = "新鲜" if cache_fresh else "过期"
        pc_age_text = "--"
        if (chain_sync_valid and self.f407_pc_sync_valid and
                f407_sample_time_us is not None and f407_sample_time_us != 0):
            self.f407_sample_pc_us = (
                float(f407_sample_time_us) - self.f407_minus_pc_us
            )
            pc_age_us = (time.perf_counter_ns() // 1000) - self.f407_sample_pc_us
            if pc_age_us >= 0:
                pc_age_text = f"{pc_age_us / 1000.0:.2f} ms"
        self.f407_link_text.set(
            f"缓存：{cache_text}　config.h默认：{9 if default_mode else 6}轴　"
            f"当前：{fusion_mode}轴　F407缓存年龄：{(age_us-pc_queue_us) / 1000.0:.2f} ms　"
            f"PC排队：{pc_queue_us / 1000.0:.2f} ms　PC采样总年龄：{pc_age_text}\n"
            f"103↔407 RTT：{sync_rtt_us} us　"
            f"407↔PC RTT：{self.f407_pc_sync_rtt_us:.0f} us　"
            f"全链同步：{'有效' if chain_sync_valid and self.f407_pc_sync_valid else '无效'}　"
            f"PC同步样本={len(self.f407_pc_sync_samples)}/16　"
            f"候选={len(self.f407_pc_sync_rebase_samples)}/{PC_F407_SYNC_REBASE_COUNT}　"
            f"拒绝RTT/偏移={self.f407_pc_sync_rtt_rejects}/"
            f"{self.f407_pc_sync_offset_rejects}"
        )
        enabled = "运行" if flags & 0x01 else "停止"
        valid = "有效" if flags & 0x02 else "等待首帧"
        rest = "静止" if flags & 0x04 else "运动"
        fault = "，I2C故障" if flags & 0x20 else ""
        mag_text = "未参与姿态（仅保留环境检测）"
        if mag_used:
            mag_text = "正在参与9轴融合，质量正常"
        elif fusion_mode == 9 or mag_quality == 2:
            mag_text = "检测到干扰，未参与姿态/已退回6轴"
        bias_state = "已完成" if integration_bias_ready else "等待静止2秒"
        bias_dps = tuple(math.degrees(v) for v in integration_bias)
        self.f407_status.set(
            f"F407缓存{cache_text} · F103地址0x{addr:02X} · {enabled} · {valid} · "
            f"最近采样{last_tick} ms{fault}"
        )
        self.f407_health.set(
            f"VQF: 请求{fusion_mode}轴 / 实际{effective_mode}轴 / {enabled} / {valid}\n"
            f"磁场状态: {mag_text}\n"
            f"静止检测: {rest}；Bias保护: {'锁定' if bias_locked else '允许学习'}\n"
            f"航向Bias: {bias_state}，X/Y/Z="
            f"{bias_dps[0]:+.4f}/{bias_dps[1]:+.4f}/{bias_dps[2]:+.4f}°/s\n"
            f"实际周期: {actual_period_ms:.3f} ms；样本/滤波={samples}/{filter_steps}\n"
            f"F103时间: {sample_time_us / 1_000_000.0:.3f}s；I2C={i2c_read_us:.1f}us\n"
            f"调度迟到={schedule_late_us:.1f}us；最大间隔={max_sample_gap_ms:.1f}ms；丢弃={yaw_gap_rejects}\n"
            f"磁场更新/重复={mag_updates}/{mag_duplicates}\n"
            f"处理={processing_us:.1f}us（最大{max_processing_us:.1f}us）；"
            f"I2C最大={max_i2c_us:.1f}us；调度最大={max_schedule_us:.1f}us\n"
            f"链路错误: TX丢{tx_drops} / RX溢出{rx_overflows} / UART{uart_errors} / CRC{crc_errors}\n"
            f"I2C错误: BERR{i2c_berr} / ARLO{i2c_arlo} / AF{i2c_af} / "
            f"TO{i2c_timeout} / OTHER{i2c_other} / BUSY{i2c_start_busy} "
            f"（末次0x{last_i2c_error:02X}）\n"
            f"TIM2计数={timer_ticks}；失败/超时={failures}/{overruns}"
        )

    def f407_pps_text(self):
        stamp = self.__dict__.get("f407_pps_received_at", 0.0)
        now=time.monotonic()
        expires=self.__dict__.get("f407_pps_expires_at",stamp+3.0)
        if stamp and (not 0 <= now-stamp < 3.0 or now>=expires):
            return "PPS：诊断已过期，当前硬件锁定状态未知"
        return self.__dict__.get("f407_pps_summary", "PPS：等待能力协商")

    def refresh_f407_system_text(self):
        text = (f"{self.f407_protocol_summary}\n{self.f407_diag_summary}\n"
                f"{self.f407_recovery_diag_summary}\n{self.f407_pps_text()}")
        # 长诊断文本通常1Hz才变化；重复set会让Tk每帧重排/重绘整块文字。
        # 仍每次检查PPS有效期，但内容不变时不触发布局。
        if text != self.__dict__.get("_f407_system_rendered_text"):
            self.f407_system_text.set(text)
            self._f407_system_rendered_text = text

    def handle_f407_system_response(self, seq, p, context, rx_pc_us=None):
        if len(p) < 2:
            self.f407_status.set("F407系统信息响应过短")
            return
        status, sub = p[0], p[1]
        if context is None or context[0] != "f407_system" or context[1] != sub:
            self.f407_status.set("F407系统响应与请求不匹配，已丢弃")
            return
        if seq == self.f407_system_seq:
            self.f407_system_pending = False
            self.f407_system_seq = None
        if status != 0:
            self.f407_status.set(
                f"F407系统查询失败：{STATUS.get(status, status)}"
            )
            return
        if sub == SYSTEM_SUB_PROTOCOL_INFO:
            if len(p) != F407_PROTOCOL_INFO_LENGTH:
                self.f407_status.set(f"F407协议信息长度错误：{len(p)}")
                return
            (proto_major, proto_minor, fw_major, fw_minor, fw_patch,
             p3_schema) = p[2:8]
            capabilities, build_id = struct.unpack_from("<II", p, 8)
            self.f407_capabilities = capabilities
            self.f407_pps_supported = bool(capabilities & 0x200)
            f407_boot, f103_boot = struct.unpack_from("<QQ", p, 16)
            f103_proto_major, f103_proto_minor = p[32], p[33]
            f103_fw_major, f103_fw_minor, f103_fw_patch = p[34:37]
            f103_schema, f103_info_valid, chain_sync = p[37:40]
            f103_caps = struct.unpack_from("<I", p, 40)[0]
            self.f103_capabilities = f103_caps
            pose_len, p3_len = struct.unpack_from("<HH", p, 44)
            f407_reset, f103_build, f103_reset = struct.unpack_from("<III", p, 48)
            diag_schema = p[60]
            f103_compatible = bool(p[61])
            f103_actual_pose_len = struct.unpack_from("<H", p, 62)[0]

            if self.f407_boot_id is not None and f407_boot != self.f407_boot_id:
                self.f407_pc_sync_samples.clear()
                self.f407_pc_sync_rebase_samples.clear()
                self.f407_pc_sync_valid = False
                self.f407_last_sync_clock_us = None
                self.f407_sample_pc_us = None
            if (self.f407_boot_id != f407_boot or
                    self.__dict__.get("f103_boot_id") != f103_boot):
                self.f407_pps_received_at = 0.0
                self.f407_pps_summary = "PPS：启动标识变化，等待新诊断"
            if not self.f407_pps_supported:
                self.f407_pps_received_at = 0.0
                self.f407_pps_summary = "PPS：当前固件未声明硬件同步能力"
            self.f407_boot_id = f407_boot
            self.f103_boot_id = f103_boot
            self.f407_protocol_received = True
            self.f407_recovery_diag_supported = bool(
                capabilities & F407_CAP_UART_RECOVERY_DIAG
            )
            self.f407_protocol_compatible = f407_protocol_compatible(
                p, F407_REQUIRED_CAPABILITIES, F407_P3_PAYLOAD_LENGTH
            )
            self.f103_protocol_compatible = (
                bool(f103_info_valid) and bool(f103_compatible) and
                f103_boot != 0 and
                f103_proto_major == 1 and f103_proto_minor >= 2 and
                f103_schema == 2 and
                (f103_caps & F103_REQUIRED_CAPABILITIES) ==
                F103_REQUIRED_CAPABILITIES and
                pose_len == F103_VQF_PAYLOAD_LENGTH and
                f103_actual_pose_len == F103_VQF_PAYLOAD_LENGTH
            )
            if (not self.f407_protocol_compatible or
                    not self.f103_protocol_compatible):
                self.f407_sample_pc_us = None
            self.f407_diag_next = time.monotonic()
            self.f407_recovery_diag_next = time.monotonic()
            self.f407_info_next = time.monotonic() + (
                5.0 if self.f103_protocol_compatible else 0.5
            )
            compatibility = "兼容" if self.f407_protocol_compatible else "版本不匹配"
            f103_version = (
                f"{f103_proto_major}.{f103_proto_minor}/"
                f"{f103_fw_major}.{f103_fw_minor}.{f103_fw_patch}"
                if f103_info_valid else "尚未读取"
            )
            self.f407_protocol_summary = (
                f"协议/固件：F407 {proto_major}.{proto_minor}/"
                f"{fw_major}.{fw_minor}.{fw_patch} P3v{p3_schema} ({compatibility})　"
                f"F103 {f103_version} VQFv{f103_schema} "
                f"({'兼容' if self.f103_protocol_compatible else '拒绝/待识别'})　"
                f"构建={build_id}/{f103_build}\n"
                f"启动纪元：F407=0x{f407_boot:016X}　F103=0x{f103_boot:016X}　"
                f"同步={'有效' if chain_sync else '预热/无效'}　"
                f"长度=期望{pose_len}/实报{f103_actual_pose_len}/P3 {p3_len}　"
                f"诊断v{diag_schema}　"
                f"能力=0x{capabilities:08X}/0x{f103_caps:08X}　"
                f"复位=0x{f407_reset:08X}/0x{f103_reset:08X}"
            )
            self.refresh_f407_system_text()
            return

        if sub == SYSTEM_SUB_PPS:
            from pps_diag import decode_pps, format_pps
            try:
                d = decode_pps(p)
                dispatch_us = 0 if rx_pc_us is None else time.perf_counter_ns()//1000-rx_pc_us
                if not 0 <= dispatch_us <= PC_SYNC_MAX_DISPATCH_US:
                    raise ValueError("接收队列中的诊断已过期")
                if d['source']==2 and d['age_us']+dispatch_us >= 2_500_000:
                    raise ValueError("PPS样本在显示前已过期")
                if d["boot_id"] != getattr(self,"f103_boot_id",None):
                    self.f407_pps_received_at = 0.0
                    self.f407_pps_summary = "PPS：节点启动标识变化，等待重新协商"
                else:
                    self.f407_pps_received_at = time.monotonic()-dispatch_us/1_000_000.0
                    self.f407_pps_expires_at = self.f407_pps_received_at + (
                        (2_500_000-d['age_us'])/1_000_000.0 if d['source']==2 else 3.0)
                    self.f407_pps_summary = format_pps(d)
            except ValueError as exc:
                self.f407_pps_received_at = 0.0
                self.f407_pps_summary = "PPS：诊断无效：" + str(exc)
            self.refresh_f407_system_text()
            return

        if sub == SYSTEM_SUB_DIAGNOSTICS:
            if len(p) != F407_DIAGNOSTICS_LENGTH or p[2] != 2:
                self.f407_status.set(
                    f"F407诊断格式不兼容：版本={p[2] if len(p) > 2 else '--'}，长度={len(p)}"
                )
                return
            d = struct.unpack_from("<28I", p, 4)
            sync_valid, info_valid, online, pose_valid = p[116:120]
            response_age, pose_age = struct.unpack_from("<II", p, 120)
            age_text = "--" if response_age == 0xFFFFFFFF else f"{response_age / 1000:.1f}ms"
            pose_age_text = "--" if pose_age == 0xFFFFFFFF else f"{pose_age / 1000:.1f}ms"
            self.f407_diag_summary = (
                f"诊断：F103={'在线' if online else '离线'}　"
                f"同步={'有效' if sync_valid else '无效'}　"
                f"信息={'有效' if info_valid else '无效'}　缓存={'有效' if pose_valid else '无效'}　"
                f"响应年龄={age_text}　姿态年龄={pose_age_text}\n"
                f"轮询请求/响应/跳期={d[13]}/{d[14]}/{d[15]}　"
                f"下游超时/忙={d[8]}/{d[9]}　重启={d[17]}　缓存陈旧={d[16]}　"
                f"同步拒绝RTT/偏移={d[18]}/{d[19]}　失效/恢复={d[20]}/{d[21]}\n"
                f"USB丢字节/CRC/长度/重同步={d[0]}/{d[2]}/{d[4]}/{d[6]}　"
                f"UART丢字节/CRC/长度/重同步/错误={d[1]}/{d[3]}/{d[5]}/{d[7]}/{d[24]}　"
                f"SEQ/CMD/意外帧={d[10]}/{d[11]}/{d[12]}　"
                f"USB队列丢弃/忙重试={d[22]}/{d[23]}　"
                f"主循环最大间隔/处理={d[25]}/{d[26]}us　"
                f"F103事务最大={d[27]}us"
            )
            self.refresh_f407_system_text()
            return

        if sub == SYSTEM_SUB_UART_RECOVERY:
            if len(p) != F407_UART_RECOVERY_LENGTH or p[2] != 1:
                self.f407_status.set(
                    f"UART恢复诊断格式不兼容："
                    f"版本={p[2] if len(p) > 2 else '--'}，长度={len(p)}"
                )
                return
            flags = p[3]
            d = struct.unpack_from("<23I", p, 4)
            remote_age = d[22]
            remote_age_text = (
                "--" if remote_age == 0xFFFFFFFF
                else f"{remote_age / 1000:.1f}ms"
            )
            self.f407_recovery_diag_summary = (
                f"UART恢复：F407 RX={'运行' if flags & 0x01 else '停止'}"
                f"/{'恢复中' if flags & 0x02 else '稳定'}　"
                f"F103诊断={'新鲜' if flags & 0x04 else '无效'}"
                f" RX={'运行' if flags & 0x08 else '停止'}"
                f"/{'恢复中' if flags & 0x10 else '稳定'}　"
                f"年龄={remote_age_text}　TX={'忙' if flags & 0x20 else '空闲'}\n"
                f"F407 总错/线路/DMA={d[0]}/{d[1]}/{d[2]}　"
                f"RX abort 尝试/失败={d[3]}/{d[4]}　"
                f"重启 尝试/失败/成功={d[5]}/{d[6]}/{d[7]}　"
                f"TX abort/事务中止={d[8]}/{d[9]}　"
                f"末次=0x{d[10]:08X}\n"
                f"F103 总错/线路/DMA={d[11]}/{d[12]}/{d[13]}　"
                f"RX abort 尝试/失败={d[14]}/{d[15]}　"
                f"重启 尝试/失败/成功={d[16]}/{d[17]}/{d[18]}　"
                f"TX abort={d[19]}　末次=0x{d[20]:08X}　"
                f"RX溢出={d[21]}"
            )
            self.refresh_f407_system_text()
            return

    def handle_f407_response(self, seq, p, context, rx_pc_us=None):
        if len(p) < 2:
            self.f407_status.set("F407响应过短")
            return
        status, sub = p[0], p[1]
        if sub == F407_SUB_TIME_SYNC:
            if context is None or context[0] != "f407_time_sync":
                return
            if seq == self.f407_pc_sync_seq:
                self.f407_pc_sync_pending = False
                self.f407_pc_sync_seq = None
            if status != 0 or len(p) != 26 or rx_pc_us is None:
                return
            pc_t0_us, f407_t1_us, f407_t2_us = struct.unpack_from("<QQQ", p, 2)
            if (context is None or context[0] != "f407_time_sync" or
                    pc_t0_us != context[1] or f407_t2_us < f407_t1_us):
                return
            sync_now = time.monotonic()
            self.f407_check_sync_freshness(sync_now)
            # 排队耗时与传输耗时分开校验；UI 迟处理不能把旧对时样本重新变新。
            dispatch_us = time.perf_counter_ns()//1000-rx_pc_us
            if not 0 <= dispatch_us <= PC_SYNC_MAX_DISPATCH_US:
                self.f407_pc_sync_rtt_rejects += 1
                return
            received_at = sync_now-dispatch_us/1_000_000.0
            if (self.f407_last_sync_clock_us is not None and
                    f407_t2_us < self.f407_last_sync_clock_us):
                self.f407_pc_sync_samples.clear()
                self.f407_pc_sync_rebase_samples.clear()
                self.f407_pc_sync_valid = False
                self.f407_sample_pc_us = None
            self.f407_last_sync_clock_us = f407_t2_us
            self.f407_pc_sync_samples = [item for item in self.f407_pc_sync_samples
                if len(item) == 3 and 0 <= sync_now-item[2] < PC_F407_SYNC_WINDOW_S]
            # 四时间戳：t0/t3 属于 PC，t1/t2 属于 F407；扣除设备处理时间后估计往返延迟。
            # offset 的符号为 F407 - PC，映射设备时间到 PC 时应减去该偏移。
            pc_t3_us = rx_pc_us
            path_delay_us = ((pc_t3_us - pc_t0_us) -
                             (f407_t2_us - f407_t1_us))
            if 0 <= path_delay_us <= PC_F407_SYNC_MAX_RTT_US:
                offset_us = ((f407_t1_us - pc_t0_us) +
                             (f407_t2_us - pc_t3_us)) / 2.0
                if self.f407_pc_sync_samples:
                    center = statistics.median(
                        item[1] for item in self.f407_pc_sync_samples
                    )
                    # 大偏移先进入候选集合，连续相近样本足够后才重建映射，避免单包抖动跳时。
                    if abs(offset_us - center) > PC_F407_SYNC_MAX_OFFSET_STEP_US:
                        self.f407_pc_sync_offset_rejects += 1
                        sample = (path_delay_us, offset_us, received_at)
                        if self.f407_pc_sync_rebase_samples:
                            candidate_center = statistics.median(
                                item[1] for item in
                                self.f407_pc_sync_rebase_samples
                            )
                            if (abs(offset_us - candidate_center) >
                                    PC_F407_SYNC_MAX_OFFSET_STEP_US):
                                self.f407_pc_sync_rebase_samples = [sample]
                            else:
                                self.f407_pc_sync_rebase_samples.append(sample)
                        else:
                            self.f407_pc_sync_rebase_samples = [sample]
                        if (len(self.f407_pc_sync_rebase_samples) <
                                PC_F407_SYNC_REBASE_COUNT):
                            return
                        self.f407_pc_sync_samples = list(
                            self.f407_pc_sync_rebase_samples[
                                -PC_F407_SYNC_REBASE_COUNT:
                            ]
                        )
                        self.f407_pc_sync_rebase_samples.clear()
                    else:
                        self.f407_pc_sync_rebase_samples.clear()
                        self.f407_pc_sync_samples.append(
                            (path_delay_us, offset_us, received_at)
                        )
                else:
                    self.f407_pc_sync_rebase_samples.clear()
                    self.f407_pc_sync_samples.append((path_delay_us, offset_us, received_at))
                self.f407_pc_sync_samples = self.f407_pc_sync_samples[-16:]
                best_delay, best_offset, _ = min(
                    self.f407_pc_sync_samples, key=lambda item: item[0]
                )
                self.f407_pc_sync_last_good_at = received_at
                self.f407_pc_sync_rtt_us = float(best_delay)
                self.f407_minus_pc_us = float(best_offset)
                self.f407_pc_sync_valid = len(self.f407_pc_sync_samples) >= 3
                vehicle = self.__dict__.get("vehicle")
                if vehicle and self.f407_pc_sync_valid:
                    vehicle.sync_good_at = received_at
                if self.f407_pc_sync_warmup > 0:
                    self.f407_pc_sync_warmup -= 1
            else:
                self.f407_pc_sync_rtt_rejects += 1
            return
        if sub == F407_SUB_GET:
            if context is None or context[0] != "f407_pose":
                return
            if seq == self.f407_pending_seq:
                self.f407_request_pending = False
                self.f407_pending_seq = None
            if status == 14:
                self.f103_protocol_compatible = False
                self.f407_sample_pc_us = None
                self.f407_info_next = 0.0
                self.f407_status.set("F103协议或姿态结构不兼容，已清缓存并重新查询协议")
                return
            if (self.f407_protocol_received and
                    (not self.f407_protocol_compatible or
                     not self.f103_protocol_compatible)):
                self.f407_status.set("F407或F103协议/能力/结构门禁未通过，姿态已拒绝")
                return
            if status not in (0, 11) or len(p) != F407_P3_PAYLOAD_LENGTH:
                self.f407_sample_pc_us = None
                reason = STATUS.get(status, f"未知状态{status}")
                self.f407_status.set(f"F407姿态不可用：{reason}")
                return
            # 下位机打包时的 fresh 不跨 PC 队列延迟继承；显示年龄加上本地排队年龄。
            dispatch_us = 0 if rx_pc_us is None else time.perf_counter_ns()//1000-rx_pc_us
            if dispatch_us < 0 or dispatch_us > 250000:
                self.f407_sample_pc_us = None
                self.f407_status.set("姿态接收队列已过期/时间异常，本帧已拒绝")
                return
            cache_fresh = status == 0 and bool(p[2])
            default_mode = p[3]
            chain_sync_valid = bool(p[5])
            if not bool(p[7]):
                self.f407_status.set("F103协议或姿态结构不兼容，本帧已拒绝")
                return
            if not chain_sync_valid:
                self.f407_sample_pc_us = None
                self.f407_status.set("F103↔F407时间同步无效，本帧已拒绝")
                return
            age_us, sync_rtt_us = struct.unpack_from("<II", p, 8)
            age_us += dispatch_us
            cache_fresh = cache_fresh and age_us <= 200000
            f407_sample_time_us = (
                struct.unpack_from("<Q", p, 248)[0] if len(p) >= 256 else None
            )
            self.update_f407_pose_view(
                p[16:248], default_mode, cache_fresh, age_us,
                sync_rtt_us, chain_sync_valid, f407_sample_time_us, dispatch_us
            )
            return
        if sub in (F407_SUB_SET_MODE, F407_SUB_CONTROL):
            if status == 0 and len(p) >= 8:
                enabled = bool(p[3])
                mode = p[4]
                self.f407_mode.set(
                    "9轴 VQF（使用磁力计）" if mode == 9 else "6轴 VQF（推荐）"
                )
                self.f407_status.set(
                    f"F407控制成功：F103端{mode}轴VQF，{'运行' if enabled else '停止'}"
                )
            else:
                self.f407_status.set(
                    f"F407控制失败：{STATUS.get(status, status)}；请检查F103串口链路"
                )

    def update_pose_view(self, p):
        if len(p) < 88:
            self.pose_request_pending = False
            self.pose_status.set(f"VQF响应长度错误：{len(p)}")
            return

        self.pose_request_pending = False
        self.pose_pending_seq = None
        flags = p[2]
        addr = p[3]
        last_tick, samples, failures, overruns = struct.unpack_from("<IIII", p, 4)
        raw_gyr = struct.unpack_from("<3h", p, 26)
        quat = struct.unpack_from("<4f", p, 32)
        roll, pitch, yaw = struct.unpack_from("<3f", p, 48)
        yaw_cont = struct.unpack_from("<f", p, 60)[0]
        fusion_mode = p[94] if len(p) >= 96 else (9 if flags & 0x80 else 6)
        mag_disturbed = bool(p[95]) if len(p) >= 96 else False
        gyro_scale = list(struct.unpack_from("<3f", p, 96)) if len(p) >= 120 else list(self.vqf_gyro_scale)
        actual_period_ms = struct.unpack_from("<f", p, 108)[0] if len(p) >= 120 else 0.0
        filter_steps = struct.unpack_from("<I", p, 112)[0] if len(p) >= 120 else samples
        effective_mode = p[116] if len(p) >= 120 else fusion_mode
        bias_locked = bool(p[117]) if len(p) >= 120 else bool(flags & 0x10)
        mag_used = bool(p[118]) if len(p) >= 120 else effective_mode == 9
        mag_quality = p[119] if len(p) >= 120 else (
            2 if fusion_mode == 9 and mag_disturbed else
            (1 if fusion_mode == 9 else 0)
        )
        if len(p) >= 144:
            sample_time_us = struct.unpack_from("<Q", p, 120)[0]
            i2c_read_us, schedule_late_us = struct.unpack_from("<2f", p, 128)
            mag_updates, mag_duplicates = struct.unpack_from("<II", p, 136)
        else:
            sample_time_us = 0
            i2c_read_us = schedule_late_us = 0.0
            mag_updates = mag_duplicates = 0
        if len(p) >= 152:
            max_sample_gap_ms = struct.unpack_from("<f", p, 144)[0]
            yaw_gap_rejects = struct.unpack_from("<I", p, 148)[0]
        else:
            max_sample_gap_ms = 0.0
            yaw_gap_rejects = 0
        if len(p) >= 168:
            integration_bias_ready = bool(p[152])
            integration_bias = struct.unpack_from("<3f", p, 156)
        else:
            integration_bias_ready = False
            integration_bias = (0.0, 0.0, 0.0)
        if len(p) >= 204:
            processing_us, max_processing_us, max_i2c_us, max_schedule_us = (
                struct.unpack_from("<4f", p, 168)
            )
            timer_ticks, tx_drops, rx_overflows, uart_errors, crc_errors = (
                struct.unpack_from("<5I", p, 184)
            )
        else:
            processing_us = max_processing_us = 0.0
            max_i2c_us = max_schedule_us = 0.0
            timer_ticks = tx_drops = rx_overflows = uart_errors = crc_errors = 0
        if len(p) >= 232:
            (last_i2c_error, i2c_berr, i2c_arlo, i2c_af,
             i2c_timeout, i2c_other, i2c_start_busy) = struct.unpack_from(
                "<7I", p, 204
            )
        else:
            last_i2c_error = 0
            i2c_berr = i2c_arlo = i2c_af = 0
            i2c_timeout = i2c_other = i2c_start_busy = 0

        roll_deg = math.degrees(roll)
        pitch_deg = math.degrees(pitch)
        yaw_deg = math.degrees(yaw) % 360.0
        yaw_cont_deg = math.degrees(yaw_cont)
        gyr_dps = [raw * 2000.0 / 32768.0 * scale for raw, scale in zip(raw_gyr, gyro_scale)]
        self.pose_last_yaw_cont = yaw_cont_deg
        self.vqf_gyro_scale = gyro_scale
        self.pose_scale_text.set(
            f"比例 X/Y/Z = {gyro_scale[0]:.6f} / {gyro_scale[1]:.6f} / {gyro_scale[2]:.6f}"
        )
        if self.pose_cal_start_yaw is not None:
            progress = abs(yaw_cont_deg - self.pose_cal_start_yaw)
            self.pose_cal_text.set(f"校准进行中：已累计 {progress:.2f}° / 360°")

        self.pose_vars["roll"].set(f"{roll_deg:+8.2f}")
        self.pose_vars["pitch"].set(f"{pitch_deg:+8.2f}")
        self.pose_vars["yaw"].set(f"{yaw_deg:8.2f}")
        self.pose_vars["yaw_cont"].set(f"{yaw_cont_deg:+8.2f}")
        self.pose_vars["direction"].set(self.heading_name(yaw_deg))
        for key, value in zip(("gx", "gy", "gz"), gyr_dps):
            self.pose_vars[key].set(f"{value:+10.3f}")

        self.pose_canvas.set_pose(quat, yaw_deg)
        enabled = "运行" if flags & 0x01 else "停止"
        valid = "有效" if flags & 0x02 else "等待首帧"
        rest = "静止" if flags & 0x04 else "运动"
        if flags & 0x08:
            motion = "车辆运动" if flags & 0x10 else "车辆静止"
        else:
            motion = "未接入轮速"
        fault = "，I2C故障" if flags & 0x20 else ""
        self.pose_status.set(
            f"地址0x{addr:02X} · {enabled} · {valid} · 最近采样 {last_tick} ms{fault}"
        )
        mag_text = "未参与姿态（仅保留环境检测）"
        if mag_used:
            mag_text = "正在参与9轴融合，质量正常"
        elif fusion_mode == 9 or mag_quality == 2:
            mag_text = "检测到干扰，未参与姿态/已退回6轴"
        mode_text = f"请求{fusion_mode}轴 / 实际{effective_mode}轴"
        bias_text = "已锁定（检测到运动）" if bias_locked else "允许静止学习"
        if len(p) >= 168:
            bias_state = "已完成" if integration_bias_ready else "等待静止2秒"
            bias_dps = tuple(math.degrees(v) for v in integration_bias)
            integration_bias_text = (
                f"航向Bias: {bias_state}，X/Y/Z="
                f"{bias_dps[0]:+.4f}/{bias_dps[1]:+.4f}/{bias_dps[2]:+.4f}°/s"
            )
        else:
            integration_bias_text = "航向Bias: 旧固件未提供"
        period_text = f"{actual_period_ms:.3f} ms" if actual_period_ms > 0 else "--"
        sync_text = (
            f"t={sample_time_us / 1000000.0:.3f}s，I2C={i2c_read_us:.1f}us，"
            f"调度迟到={schedule_late_us:.1f}us，最大间隔={max_sample_gap_ms:.1f}ms，"
            f"丢弃={yaw_gap_rejects}"
            if sample_time_us else "旧固件未提供"
        )
        mag_rate_text = f"VQF更新/重复读数={mag_updates}/{mag_duplicates}"
        performance_text = (
            f"处理耗时: {processing_us:.1f}us（最大{max_processing_us:.1f}us）\n"
            f"链路计数: TX丢帧{tx_drops} / RX溢出{rx_overflows} / "
            f"UART{uart_errors} / CRC{crc_errors}\n"
            f"I²C错误: BERR{i2c_berr} / ARLO{i2c_arlo} / AF{i2c_af} / "
            f"TO{i2c_timeout} / BUSY{i2c_start_busy}（末次0x{last_i2c_error:02X}）"
            if len(p) >= 204 else "处理耗时: 请烧录带性能自检的新固件"
        )
        self.pose_health.set(
            f"VQF: {mode_text} / {enabled} / {valid}\n"
            f"磁场状态: {mag_text}\n"
            f"静止检测: {rest}\n"
            f"Bias保护: {bias_text}；{motion}\n"
            f"{integration_bias_text}\n"
            f"实际周期: {period_text}\n"
            f"时间同步: {sync_text}\n"
            f"磁场采样: {mag_rate_text}\n"
            f"{performance_text}\n"
            f"采样/滤波步/失败/超时: {samples}/{filter_steps}/{failures}/{overruns}"
        )
        self._pose_diagnostic_add({
            "host_time": time.monotonic(),
            "valid": bool(flags & 0x02),
            "sample_time_us": sample_time_us,
            "samples": samples,
            "filter_steps": filter_steps,
            "failures": failures,
            "overruns": overruns,
            "gap_rejects": yaw_gap_rejects,
            "period_ms": actual_period_ms,
            "i2c_us": i2c_read_us,
            "schedule_us": schedule_late_us,
            "processing_us": processing_us,
            "timer_ticks": timer_ticks,
            "tx_drops": tx_drops,
            "rx_overflows": rx_overflows,
            "uart_errors": uart_errors,
            "crc_errors": crc_errors,
            "max_i2c_us": max_i2c_us,
            "max_schedule_us": max_schedule_us,
            "last_i2c_error": last_i2c_error,
            "i2c_berr": i2c_berr,
            "i2c_arlo": i2c_arlo,
            "i2c_af": i2c_af,
            "i2c_timeout": i2c_timeout,
            "i2c_other": i2c_other,
            "i2c_start_busy": i2c_start_busy,
        })

    def jy_scan(self):
        self.send_frame(CMD_JY901B, bytes([JY_SUB_SCAN]), context=("jy_scan",))

    def jy_ping(self):
        try:
            addr = self.get_jy_addr()
            self.send_frame(CMD_JY901B, bytes([JY_SUB_PING, addr]), context=("jy_ping",))
        except Exception as e:
            messagebox.showerror("JY901B地址错误", str(e))

    def jy_read_regs(self, start_reg: int, count: int, context=None):
        try:
            addr = self.get_jy_addr()
            if not 0 <= start_reg <= 0xFF:
                raise ValueError("寄存器地址超出0x00~0xFF")
            if not 1 <= count <= 120:
                raise ValueError("一次读取寄存器数量范围1~120")
            p = bytes([JY_SUB_READ_REGS, addr, start_reg & 0xFF, count & 0xFF])
            return self.send_frame(CMD_JY901B, p, context=context)
        except Exception as e:
            messagebox.showerror("JY901B读取错误", str(e))
            return None

    def jy_write_reg(self, reg: int, value: int, save=False, context=None):
        try:
            addr = self.get_jy_addr()
            if not 0 <= reg <= 0xFF:
                raise ValueError("寄存器地址超出0x00~0xFF")
            value &= 0xFFFF
            flags = JY_WRITE_UNLOCK
            if save:
                flags |= JY_WRITE_SAVE
            p = bytes([JY_SUB_WRITE_REG, addr, reg & 0xFF, flags]) + struct.pack("<H", value)
            return self.send_frame(CMD_JY901B, p, context=context or ("jy_write", reg, value))
        except Exception as e:
            messagebox.showerror("JY901B写入错误", str(e))
            return None

    def jy_action(self, action: int, silent=False):
        try:
            if not silent:
                if action == JY_ACT_FACTORY_RESET:
                    if not messagebox.askyesno("确认恢复出厂", "恢复出厂会改变传感器参数，通常会恢复默认I2C地址0x50。确定继续吗？"):
                        return
                elif action == JY_ACT_REBOOT:
                    if not messagebox.askyesno("确认重启", "确定让JY901B重启吗？"):
                        return
                elif action in (JY_ACT_MAG_SPHERE_START, JY_ACT_MAG_DUAL_START):
                    messagebox.showinfo("磁场校准", "开始后请按传感器要求充分旋转传感器；完成后点击“结束磁场校准并保存”。")

            addr = self.get_jy_addr()
            p = bytes([JY_SUB_ACTION, addr, action & 0xFF])
            self.send_frame(CMD_JY901B, p, context=("jy_action", action))
        except Exception as e:
            messagebox.showerror("JY901B动作错误", str(e))

    # ------------------ 校准窗口 / 自动校准参数 ------------------
    def open_acc_calibration(self):
        if self.acc_cal_dialog is not None and self.acc_cal_dialog.winfo_exists():
            self.acc_cal_dialog.lift()
            return
        self.acc_cal_dialog = AccelCalibrationDialog(self)

    def open_mag_calibration(self, mode):
        if self.mag_cal_window is not None and self.mag_cal_window.winfo_exists():
            try:
                self.mag_cal_window.destroy()
            except Exception:
                pass
        self.mag_cal_window = MagCalibrationWindow(self, mode=mode)

    def jy_read_mag_params(self):
        try:
            addr = self.get_jy_addr()
            p = bytes([JY_SUB_MAG_PARAMS, addr])
            self.send_frame(CMD_JY901B, p, context=("jy_mag_params",))
        except Exception as e:
            messagebox.showerror("读取磁场参数失败", str(e))

    def jy_gyro_auto_read(self):
        try:
            addr = self.get_jy_addr()
            p = bytes([JY_SUB_GYRO_AUTO_CFG, addr, 0x00])
            self.send_frame(CMD_JY901B, p, context=("jy_gyro_auto_read",))
        except Exception as e:
            messagebox.showerror("读取自动校准参数失败", str(e))

    def jy_gyro_auto_apply(self):
        try:
            if not self.gyro_auto_manage.get():
                messagebox.showinfo(
                    "未写入",
                    "当前未勾选“由本上位机管理/写入自动校准参数”，因此没有向传感器发送写命令。"
                )
                return

            thr_text = self.gyro_auto_thr.get().strip()
            if not thr_text:
                raise ValueError("请先填写 GYROCALITHR，建议先点“读取当前参数”")
            thr = int(thr_text, 0)
            cal_time = int(self.gyro_auto_time.get().strip(), 0)

            if not 0 <= thr <= 0xFFFF:
                raise ValueError("GYROCALITHR 必须为 0~65535 的原始16位值")
            if not 0 <= cal_time <= 0xFFFF:
                raise ValueError("GYROCALTIME 必须为 0~65535 ms")

            if cal_time == 0:
                if not messagebox.askyesno(
                    "确认写0",
                    "公开 IIC 文档没有说明 GYROCALTIME=0 是否代表关闭自动校准。仍然要写入 0 吗？"
                ):
                    return

            addr = self.get_jy_addr()
            flags = 0x01 if self.jy_auto_save.get() else 0x00
            p = (
                bytes([JY_SUB_GYRO_AUTO_CFG, addr, 0x01, flags])
                + struct.pack("<HH", thr, cal_time)
            )
            self.send_frame(CMD_JY901B, p, context=("jy_gyro_auto_write",))
        except Exception as e:
            messagebox.showerror("自动校准参数错误", str(e))

    # ------------------ 实时读取 ------------------
    def jy_read_live_once(self):
        # 0x34~0x48 共21个寄存器：ACC/GYRO/MAG/ANGLE/TEMP/D0~D3/Pressure/Height
        self.jy_read_regs(0x34, 21, context=("jy_live_main",))
        # 四元数0x51~0x54
        self.jy_read_regs(0x51, 4, context=("jy_live_q",))
        if not self.jy_version_loaded:
            self.jy_read_regs(0x2E, 1, context=("jy_version",))

    def jy_toggle_live(self):
        if self.jy_live_running:
            self.jy_live_running = False
            self.jy_live_btn.config(text="开始实时读取")
            return

        try:
            interval = int(self.jy_interval.get(), 0)
            if not 20 <= interval <= 10000:
                raise ValueError("实时读取周期建议20~10000ms")
            self.get_jy_addr()
        except Exception as e:
            messagebox.showerror("实时读取参数错误", str(e))
            return

        self.jy_live_running = True
        self.jy_live_btn.config(text="停止实时读取")
        self.jy_live_tick()

    def jy_live_tick(self):
        if not self.jy_live_running:
            return
        if not self.ser or not self.ser.is_open:
            self.jy_live_running = False
            self.jy_live_btn.config(text="开始实时读取")
            return

        self.jy_read_live_once()
        try:
            interval = max(20, int(self.jy_interval.get(), 0))
        except Exception:
            interval = 100
        self.after(interval, self.jy_live_tick)

    def jy_read_ext_info(self):
        self.jy_read_regs(0x2E, 1, context=("jy_version",))
        self.jy_read_regs(0x6A, 1, context=("jy_werror",))
        self.jy_read_regs(0x79, 2, context=("jy_ref",))
        self.jy_read_regs(0x7F, 6, context=("jy_numberid",))

    # ------------------ 快捷参数 ------------------
    def jy_quick_write(self, reg, value, label):
        self.jy_write_reg(reg, value, save=self.jy_auto_save.get(), context=("jy_quick", label, reg, value))

    def jy_quick_num_write(self, reg, text, label):
        try:
            value = int(text.strip(), 0)
            if reg in (0x25, 0x2A) and not 1 <= value <= 10000:
                raise ValueError(f"{label} 按文档应为1~10000")
            if not -32768 <= value <= 65535:
                raise ValueError("数值必须能放入16位寄存器")
            self.jy_write_reg(reg, value, save=self.jy_auto_save.get(), context=("jy_quick", label, reg, value & 0xFFFF))
        except Exception as e:
            messagebox.showerror("参数错误", str(e))

    def jy_change_address(self):
        try:
            new_addr = int(self.jy_new_addr.get().strip(), 0)
            if not 1 <= new_addr <= 0x7F:
                raise ValueError("新I2C地址必须为0x01~0x7F")
            if not messagebox.askyesno("修改I2C地址", f"确定把JY901B地址修改为0x{new_addr:02X}并保存吗？"):
                return
            self.jy_write_reg(0x1A, new_addr, save=True, context=("jy_change_addr", new_addr))
        except Exception as e:
            messagebox.showerror("地址错误", str(e))

    def jy_apply_rsw(self):
        value = 0
        for bit, var in self.rsw_vars.items():
            if var.get():
                value |= (1 << bit)
        self.jy_write_reg(0x02, value, save=self.jy_auto_save.get(), context=("jy_quick", "RSW", 0x02, value))

    # ------------------ 全部寄存器 ------------------
    def on_reg_select(self, _event=None):
        sel = self.reg_tree.selection()
        if not sel:
            return
        addr = int(sel[0], 16)
        reg = REG_BY_ADDR[addr]
        self.reg_selected.set(f"0x{addr:02X}  {reg[1]}  [{reg[2]}]  {reg[3]}")
        if addr in self.jy_reg_last_values:
            self.reg_value.set(f"0x{self.jy_reg_last_values[addr]:04X}")

    def selected_reg_addr(self):
        sel = self.reg_tree.selection()
        if not sel:
            raise ValueError("请先在表格里选择一个寄存器")
        return int(sel[0], 16)

    def jy_read_selected_reg(self):
        try:
            reg = self.selected_reg_addr()
            if REG_BY_ADDR[reg][2] == "JY901L ONLY":
                messagebox.showwarning("JY901B安全限制", "该寄存器在PDF中明确标注仅支持JY901L，本JY901B页面不会发送。")
                return
            self.jy_read_regs(reg, 1, context=("jy_reg_read", reg))
        except Exception as e:
            messagebox.showerror("读取错误", str(e))

    def jy_write_selected_reg(self, save):
        try:
            reg = self.selected_reg_addr()
            info = REG_BY_ADDR[reg]
            if info[2] == "R":
                raise ValueError(f"{info[1]} 是只读寄存器")
            if info[2] == "JY901L ONLY":
                raise ValueError("该功能PDF明确标注仅支持JY901L，JY901B模式禁止发送")

            raw = int(self.reg_value.get().strip(), 0)
            if not -32768 <= raw <= 65535:
                raise ValueError("原始寄存器值必须在-32768~65535之间")

            if reg == 0x00:
                messagebox.showwarning("SAVE寄存器", "SAVE涉及保存/重启/恢复出厂，建议使用“快捷配置/校准”页的专用按钮。")
            if reg == 0x69:
                messagebox.showwarning("KEY寄存器", "普通写入会自动解锁。直接写KEY只适合高级调试。")

            self.jy_write_reg(reg, raw, save=save, context=("jy_reg_write", reg, raw & 0xFFFF))
        except Exception as e:
            messagebox.showerror("写入错误", str(e))

    # ========================================================
    # F407 motor gateway helpers
    # ========================================================
    def motor_append_log(self, text):
        if 'motor_log' not in self.__dict__:return
        # 高频CAN解码只入有界显示队列，不逐帧触发Text滚动和整页布局。
        pending=self.__dict__.setdefault('_motor_log_pending',deque(maxlen=256))
        if len(pending)==pending.maxlen:self._motor_log_dropped=self.__dict__.get('_motor_log_dropped',0)+1
        pending.append(f"[{time.strftime('%H:%M:%S')}] {text}\n")
        if not self.__dict__.get('_motor_log_scheduled',False):
            self._motor_log_scheduled=True
            self.after(100,self.flush_motor_log)

    def flush_motor_log(self):
        self._motor_log_scheduled=False
        pending=self.__dict__.get('_motor_log_pending')
        if not pending:return
        text=''.join(pending);pending.clear()
        dropped=self.__dict__.pop('_motor_log_dropped',0)
        if dropped:text=f'[显示限流] 合并丢弃{dropped}条文字日志；原始收发记录独立。\n'+text
        box=self.motor_log;follow=box.yview()[1]>=.999
        box.configure(state='normal');box.insert('end',text)
        lines=int(box.index('end-1c').split('.')[0])
        if lines>1000:box.delete('1.0',f'{lines-1000+1}.0')
        if follow:box.see('end')
        box.configure(state='disabled')

    def motor_require_connection(self, moving=False):
        if not self.ser or not self.ser.is_open:
            messagebox.showwarning("提示", "请先连接F407的USB CDC串口")
            return False
        if moving and not self.motor_armed.get():
            messagebox.showwarning("运动未解锁", "请先确认车轮已架空或现场允许运动，再勾选运动解锁。")
            return False
        if self.f407_protocol_received and not (
                self.f407_capabilities & F407_CAP_MOTOR_GATEWAY):
            messagebox.showerror("固件不支持", "当前F407固件没有声明CAN电机网关能力，请烧录本次生成的新固件。")
            return False
        return True

    def motor_request_status(self, silent=False):
        if not self.ser or not self.ser.is_open:
            if not silent:
                messagebox.showwarning("提示", "请先连接F407的USB CDC串口")
            return None
        if self.motor_status_pending:
            return None
        seq = self.send_frame(CMD_MOTOR, bytes([MOTOR_SUB_STATUS]),
                              context=("motor_status", MOTOR_SUB_STATUS))
        if seq is not None:
            self.motor_status_pending = True
            self.motor_status_seq = seq
            self.motor_last_status_request = time.monotonic()
        return seq

    def motor_can_push(self):
        """DEBUG全量推送是唯一CAN分片源；旧FIFO不能与推送交叉组包。"""
        vehicle=self.__dict__.get('vehicle')
        status=vehicle.session.status if vehicle is not None else None
        push=bool(isinstance(status,dict) and status.get('mode')==1 and status.get('caps',0)&0x100)
        previous=self.__dict__.get('_motor_can_push_source')
        if previous!=push:
            # 源切换只清半包；不修改运动租约，也不伪造驱动器确认。
            self.__dict__.get('motor_rx_streams',{}).clear()
            self._motor_can_push_source=push
        return push

    def motor_request_rx(self, silent=False):
        if not self.ser or not self.ser.is_open:
            if not silent:
                messagebox.showwarning("提示", "请先连接F407的USB CDC串口")
            return None
        if App.motor_can_push(self):
            # CMD30/05会取出另一个FIFO里的旧副本；推送期间不发、不续排。
            if self.motor_rx_seq is not None:self.cancel_pending(self.motor_rx_seq)
            self.motor_rx_pending=False;self.motor_rx_seq=None
            return None
        if self.motor_rx_pending:
            return None
        seq = self.send_frame(CMD_MOTOR, bytes([MOTOR_SUB_RX_POP]),
                              context=("motor_rx", MOTOR_SUB_RX_POP))
        if seq is not None:
            self.motor_rx_pending = True
            self.motor_rx_seq = seq
            self.motor_last_rx_request = time.monotonic()
        return seq

    def motor_send_payload(self, payload, sub, detail=0):
        return self.send_frame(CMD_MOTOR, payload,
                               context=("motor_cmd", sub, detail))

    def motor_start_chassis(self):
        try:
            left = float(self.motor_left_rpm.get())
            right = float(self.motor_right_rpm.get())
            accel = int(self.motor_accel.get(), 0)
            if not math.isfinite(left) or not math.isfinite(right):
                raise ValueError("RPM必须是有限数")
            if abs(left) > 6000 or abs(right) > 6000:
                raise ValueError("左右RPM必须在-6000~6000")
            if not 0 <= accel <= 200:
                raise ValueError("加速度必须在0~200")
            moving = abs(left) > 0.001 or abs(right) > 0.001
            if not self.motor_require_connection(moving=moving):
                return
            self.motor_run_kind = "chassis" if moving else None
            self.motor_running = moving
            self.motor_tick_generation += 1
            payload = bytes([MOTOR_SUB_CHASSIS_SPEED, accel]) + struct.pack("<ff", left, right)
            self.motor_send_payload(payload, MOTOR_SUB_CHASSIS_SPEED, accel)
            if moving:
                generation = self.motor_tick_generation
                self.after(100, lambda: self.motor_tick(generation))
            self.motor_status.set(f"已下发左右轮 {left:+.1f}/{right:+.1f} RPM；{'持续刷新' if moving else '停止'}")
        except Exception as exc:
            messagebox.showerror("参数错误", str(exc))

    def motor_direction(self, direction):
        try:
            rpm = abs(float(self.motor_drive_rpm.get()))
            if not math.isfinite(rpm) or rpm > 6000:
                raise ValueError("快捷RPM必须在0~6000")
            values = {
                "forward": (rpm, rpm), "backward": (-rpm, -rpm),
                "left": (-rpm, rpm), "right": (rpm, -rpm),
            }
            left, right = values[direction]
            self.motor_left_rpm.set(f"{left:g}")
            self.motor_right_rpm.set(f"{right:g}")
            self.motor_start_chassis()
        except Exception as exc:
            messagebox.showerror("参数错误", str(exc))

    def motor_control(self, action):
        if not self.motor_require_connection():
            return
        if action in (1, 2, 3):
            self.motor_running = False
            self.motor_run_kind = None
            self.motor_run_raw = None
            self.motor_tick_generation += 1
            self.motor_left_rpm.set("0")
            self.motor_right_rpm.set("0")
        names = {0: "使能", 1: "失能", 2: "减速停车", 3: "立即停止",
                 4: "清除状态", 5: "开启回传", 6: "关闭回传"}
        self.motor_send_payload(bytes([MOTOR_SUB_CONTROL, action]),
                                MOTOR_SUB_CONTROL, action)
        self.motor_status.set(f"正在执行：{names.get(action, action)}")

    @staticmethod
    def motor_build_command(address, function, params=b""):
        if not 0 <= address <= 254:
            raise ValueError("电机地址必须在0~254")
        body = bytes([0xC5, address, function]) + bytes(params)
        frame = body + bytes([sum(body) & 0xFF, 0x5C])
        if len(frame) > 64:
            raise ValueError("官方协议指令超过F407当前64字节上限")
        return frame

    def motor_selected_address(self):
        return int(self.motor_address.get(), 0)

    def motor_send_raw(self, raw, repeat_continuous=False, can_id=None):
        if len(raw) < 5 or len(raw) > 64 or raw[0] != 0xC5 or raw[-1] != 0x5C:
            raise ValueError("原始指令必须是5~64字节，且以C5开头、5C结尾")
        if raw[-2] != (sum(raw[:-2]) & 0xFF):
            raise ValueError(f"校验错误：应为0x{sum(raw[:-2]) & 0xFF:02X}")
        moving = raw[2] in (0xE0, 0xE1, 0xE2, 0xE3, 0xE4,
                            0xF0, 0xF1, 0xF2, 0xF3, 0xF4,
                            0xF5, 0xF6, 0xF7)
        if not self.motor_require_connection(moving=moving):
            return
        if can_id is None:
            sub = MOTOR_SUB_RAW_COMMAND
            payload = bytes([sub, len(raw)]) + raw
        else:
            if not 0x1000 <= int(can_id) <= 0x100F:
                raise ValueError("电机CAN ID必须在0x1000~0x100F")
            sub = MOTOR_SUB_RAW_CAN_ID
            payload = bytes([sub, len(raw)]) + struct.pack("<I", int(can_id)) + raw
        if self.motor_send_payload(payload, sub, raw[2]) is None:
            if moving or not 0x20<=raw[2]<=0x32:
                self.vehicle.session.halt('电机命令未进入发送队列，不自动重发', send_stop=True)
            return
        self.motor_append_log(
            f"TX CAN={f'0x{can_id:X}' if can_id is not None else '0x1000'} "
            f"motor={raw[1]} fn=0x{raw[2]:02X} "
            f"{MOTOR_FUNCTION_NAMES.get(raw[2], '自定义')} data={hx(raw)}"
        )
        for delay in (20, 60, 120, 220):
            self.after(delay, lambda: self.motor_request_rx(silent=True))
        if raw[2] == 0xFC or (raw[2] == 0xFA and len(raw) > 3 and raw[3] == 1):
            self.motor_running = False
            self.motor_run_kind = None
            self.motor_run_raw = None
            self.motor_run_can_id = None
            self.motor_tick_generation += 1
        if moving and repeat_continuous:
            self.motor_running = True
            self.motor_run_kind = "raw"
            self.motor_run_raw = bytes(raw)
            self.motor_run_can_id = can_id
            self.motor_tick_generation += 1
            generation = self.motor_tick_generation
            self.after(100, lambda: self.motor_tick(generation))

    def motor_send_raw_from_ui(self):
        try:
            raw = parse_hex(self.motor_raw_hex.get())
            self.motor_send_raw(raw, repeat_continuous=(len(raw) > 2 and raw[2] in (0xE0, 0xF0, 0xF1)))
        except Exception as exc:
            messagebox.showerror("原始协议错误", str(exc))

    def motor_send_simple(self, function, parameter=None):
        try:
            params = b"" if parameter is None else bytes([parameter])
            raw = self.motor_build_command(self.motor_selected_address(), function, params)
            if function in (0xFC, 0xFA) and (function == 0xFC or parameter == 1):
                self.motor_running = False
                self.motor_run_kind = None
                self.motor_run_raw = None
                self.motor_tick_generation += 1
            self.motor_send_raw(raw)
        except Exception as exc:
            messagebox.showerror("电机指令错误", str(exc))

    def motor_start_single_speed(self):
        try:
            rpm = float(self.motor_single_rpm.get())
            accel = int(self.motor_accel.get(), 0)
            if not math.isfinite(rpm) or not 0 <= rpm <= 6000:
                raise ValueError("RPM必须在0~6000")
            if not 0 <= accel <= 200:
                raise ValueError("加速度必须在0~200")
            direction = 0 if self.motor_direction_var.get() == "正转" else 1
            raw = self.motor_build_command(
                self.motor_selected_address(), 0xF1,
                bytes([direction, accel]) + struct.pack(">f", rpm),
            )
            self.motor_send_raw(raw, repeat_continuous=True)
        except Exception as exc:
            messagebox.showerror("速度模式参数错误", str(exc))

    def motor_send_relative(self):
        try:
            rpm = int(float(self.motor_single_rpm.get()))
            pulses = int(self.motor_single_pulses.get(), 0)
            accel = int(self.motor_accel.get(), 0)
            if not 0 <= rpm <= 6000 or not 0 <= pulses <= 0xFFFFFFFF or not 0 <= accel <= 200:
                raise ValueError("RPM 0~6000、脉冲0~4294967295、加速度0~200")
            if not self.motor_require_connection(moving=(pulses != 0)):
                return
            direction = 0 if self.motor_direction_var.get() == "正转" else 1
            raw = self.motor_build_command(
                self.motor_selected_address(), 0xF3,
                bytes([direction, accel]) + struct.pack(">HI", rpm, pulses) + b"\x00",
            )
            self.motor_send_raw(raw)
        except Exception as exc:
            messagebox.showerror("相对位置参数错误", str(exc))

    def motor_tick(self, generation):
        if not self.motor_running or generation != self.motor_tick_generation:
            return
        if not self.ser or not self.ser.is_open:
            self.motor_running = False
            self.motor_run_kind = None
            return
        try:
            self.vehicle.legacy_motion_guard(repeating=True)
            if self.motor_run_kind == "chassis":
                left = float(self.motor_left_rpm.get())
                right = float(self.motor_right_rpm.get())
                accel = int(self.motor_accel.get(), 0)
                payload = bytes([MOTOR_SUB_CHASSIS_SPEED, accel]) + struct.pack("<ff", left, right)
                if self.motor_send_payload(payload, MOTOR_SUB_CHASSIS_SPEED, accel) is None:
                    self.vehicle.session.halt('重复运动帧未入队，停止而非重试', send_stop=True)
                    return
            elif self.motor_run_kind == "raw" and self.motor_run_raw:
                raw = self.motor_run_raw
                if self.motor_run_can_id is None:
                    sub = MOTOR_SUB_RAW_COMMAND
                    payload = bytes([sub, len(raw)]) + raw
                else:
                    sub = MOTOR_SUB_RAW_CAN_ID
                    payload = (bytes([sub, len(raw)]) +
                               struct.pack("<I", int(self.motor_run_can_id)) + raw)
                if self.motor_send_payload(payload, sub, raw[2]) is None:
                    self.vehicle.session.halt('重复运动帧未入队，停止而非重试', send_stop=True)
                    return
            else:
                self.motor_running = False
                return
        except Exception as exc:
            self.motor_running = False
            self.motor_status.set(f"持续控制已停止：{exc}")
            return
        now = time.monotonic()
        if now - self.motor_last_status_request > 1.0:
            self.motor_request_status(silent=True)
        if now - self.motor_last_rx_request > 0.05:
            self.motor_request_rx(silent=True)
        self.after(100, lambda: self.motor_tick(generation))

    def motor_feed_protocol_bytes(self, data, ext_id=0x1000):
        stream = self.motor_rx_streams.setdefault(ext_id, bytearray())
        stream.extend(data)
        if len(stream) > 512:
            del stream[:-512]
        while True:
            try:
                start = stream.index(0xC5)
            except ValueError:
                stream.clear()
                return
            if start:
                del stream[:start]
            if len(stream) < 3:
                return
            function = stream[2]
            response_data_length = MOTOR_RESPONSE_DATA_LENGTHS.get(function)
            # 所有功能的拒绝帧都是C5/地址/功能/E1..E6/校验/5C六字节，
            # 不能按FA成功帧7字节或长参数成功帧长度继续等，吞掉后续回复。
            error_reply=len(stream)>=4 and 0xE1<=stream[3]<=0xE6
            expected = 6 if error_reply else (response_data_length + 5
                        if response_data_length is not None else None)
            if expected is None:
                ends = [i for i in range(4, len(stream)) if stream[i] == 0x5C]
                expected = next((i + 1 for i in ends
                                 if stream[i - 1] == (sum(stream[:i - 1]) & 0xFF)), None)
                if expected is None:
                    return
            if len(stream) < expected:
                return
            candidate = bytes(stream[:expected])
            if candidate[-1] != 0x5C or candidate[-2] != (sum(candidate[:-2]) & 0xFF):
                del stream[0]
                continue
            if hasattr(self, "motor_ui"):
                self.motor_ui.on_protocol_frame(candidate, ext_id)
            del stream[:expected]

    def handle_motor_response(self, seq, p, context):
        if len(p) < 2:
            self.motor_status.set("电机响应过短")
            return
        status, sub = p[0], p[1]
        if sub == MOTOR_SUB_STATUS and len(p) == 64:
            self.motor_status_pending = False
            self.motor_status_seq = None
            flags = p[3]
            used, free = struct.unpack_from("<HH", p, 4)
            d = struct.unpack_from("<14I", p, 8)
            self.motor_gateway_ready = status == 0 and bool(flags & 0x03)
            self.motor_status.set(
                f"CAN={'运行' if flags & 0x01 else '未初始化'}/"
                f"{'监听' if flags & 0x02 else '停止'} · 队列{used}/{used + free} · "
                f"TX命令/帧/完成={d[0]}/{d[1]}/{d[2]} · RX={d[6]} · "
                f"BUS-OFF/恢复={d[11]}/{d[12]} · 看门狗刹车={d[13]}"
            )
            return
        if sub == MOTOR_SUB_RX_POP and len(p) == 20:
            self.motor_rx_pending = False
            self.motor_rx_seq = None
            # 已写入的旧POP仍可能回包：消费其事务但不让旧副本污染实时组包器。
            if App.motor_can_push(self):return
            if status == 10:self.__dict__.get('motor_rx_streams',{}).clear()
            if status == 0 and p[3] and p[2] <= 8:
                ext_id, tick = struct.unpack_from("<II", p, 4)
                data = p[12:12 + p[2]]
                self.motor_append_log(f"CAN RX id=0x{ext_id:X} tick={tick} dlc={p[2]} data={hx(data)}")
                self.motor_feed_protocol_bytes(data, ext_id)
                self.after(10, lambda: self.motor_request_rx(silent=True))
            return
        if len(p) == 8:
            queue_used, watchdog_ms = struct.unpack_from("<HH", p, 4)
            self.motor_status.set(
                f"{STATUS.get(status, status)} · 子命令0x{sub:02X} · "
                f"详情0x{p[2]:02X} · 队列={queue_used} · 失联停止={watchdog_ms}ms"
            )
            return

    # ========================================================
    # 接收处理
    # ========================================================
    def drain_serial_frames(self):
        # poll(5ms)与整车tick(50ms)共用入口；先分派已收帧，再清理事务期限。
        # 快照最多512项，与接收队列容量一致；旧连接帧也占预算，不会无限循环。
        frames = self.serial_rx_frames
        budget = min(frames.qsize(), 512)
        deadline_ns = time.perf_counter_ns() + 4_000_000
        for index in range(budget):
            # 给Tk输入/绘制让出机会；单个handle仍是不可抢占的工作单元。
            if index and time.perf_counter_ns() >= deadline_ns:
                break
            try:
                token, rx_pc_us, cmd, seq, payload = frames.get_nowait()
            except queue.Empty:
                break
            if token == self.serial_open_token:
                self.handle(cmd, seq, payload, rx_pc_us)
        return frames.empty()

    def _handle_serial_failure(self, title, error):
        token = self.serial_open_token
        if self.__dict__.get('_serial_error_token') == token:
            return  # 同一连接TX/RX同时失败时只报告一次。
        self._serial_error_token = token
        vehicle = self.__dict__.get('vehicle')
        controller = getattr(vehicle, 'firmware', None)
        flow = getattr(controller, 'flow', None)
        started = getattr(flow, 'wait_started', None)
        package = getattr(flow, 'package', None)
        # 只有收到真实激活ACK后的F407短重启窗口才免弹错误框；结果仍为未知，绝不自动重发。
        expected_reset = (getattr(flow, 'activation_acknowledged', False) and
                          getattr(flow, 'awaiting_install', False) and package and package['target'] == 0 and
                          started is not None and 0 <= time.perf_counter()-started <= 15)
        self.log(f"SERIAL ERROR: {error}")
        if expected_reset:
            self.close_serial(_final=True)
            controller.progress.set('F407已接受安装并重启USB；请重新连接，等待读取新启动身份及镜像CRC，尚未判定成功。')
            return
        self.close_serial()
        messagebox.showerror(title, f'串口通信中断，请重新连接后读取设备状态。\n\n{error}\n\n'
                             'F407使用板载USB；F103直连使用USB-TTL。升级结果未知时不要重复烧录。')

    def _handle_tx_expired(self, error):
        context=self.pending.get(error.seq)
        if error.generation is not None and error.generation!=self.__dict__.get('_tx_control_generation',0):
            # STOP前已失效的原始控制可能已被writer取出；清其旧上下文，不撤新租约。
            if context and context[0]=='motor_cmd' and len(context)>3 and context[3]==error.generation:
                self.cancel_pending(error.seq)
            return
        job=self.vehicle.session.jobs.pop(error.seq,None)
        self.cancel_pending(error.seq)
        # 旧电机页只有App.pending，没有VehicleSession.jobs；同样必须撤权并换重发代次。
        if job or context and context[0]=='motor_cmd':
            self.vehicle.session.halt(str(error),send_stop=True)
            if job and job[2]:job[2](None,str(error))
            self.vehicle.result.set(str(error))

    def poll(self):
        try:
            while True:
                try:
                    result = self.serial_open_results.get_nowait()
                except queue.Empty:
                    break
                self._finish_serial_open(*result)

            while True:
                try:
                    token, tx_error = self.serial_tx_results.get_nowait()
                except queue.Empty:
                    break
                if token == self.serial_open_token:
                    if isinstance(tx_error,TxExpired):
                        self._handle_tx_expired(tx_error)
                    else:self._handle_serial_failure("串口发送失败", tx_error)

            while True:
                try:
                    token, rx_error = self.serial_rx_results.get_nowait()
                except queue.Empty:
                    break
                if token == self.serial_open_token:
                    self._handle_serial_failure("串口接收失败", rx_error)

            rx_drained = self.drain_serial_frames()

            if self.serial_opening and time.monotonic() >= self.serial_open_deadline:
                self._cancel_serial_open("打开超时，请重新选择COM口")
                messagebox.showerror(
                    "打开超时",
                    "该COM口在5秒内没有完成打开。界面不会被阻塞，请选择其他端口。",
                )

            now = time.monotonic()
            for pending_seq, since in list(self._pending_since.items()):
                ctx = self.pending.get(pending_seq)
                if ctx is None:
                    self._pending_since.pop(pending_seq, None)
                    continue
                if ctx[0] == "vehicle":
                    continue  # VehicleSession owns Flash's longer operation deadlines.
                limit = .4 if ctx[0] == "motor_cmd" else 10.0
                if now-since > limit and (rx_drained or now-since > limit+.25):
                    self.pending.pop(pending_seq, None)
                    self._pending_since.pop(pending_seq, None)
                    # 即使失效通知晚到，旧STOP代次的遗留超时也只能清自身，不能撤新控制。
                    if ctx[0]=='motor_cmd' and len(ctx)>3 and ctx[3]!=self.__dict__.get('_tx_control_generation',0):continue
                    if ctx[0] == "motor_cmd" and not (len(ctx)>2 and 0x20<=ctx[2]<=0x32):
                        self.vehicle.session.halt("电机命令应答超时；不自动重试", send_stop=True)
            if (self.motor_status_pending and
                    now - self.motor_last_status_request > 0.7):
                if self.motor_status_seq is not None:
                    self.pending.pop(self.motor_status_seq, None)
                self.motor_status_seq = None
                self.motor_status_pending = False
                self.motor_status.set("电机网关状态查询超时")
            if (self.motor_rx_pending and
                    now - self.motor_last_rx_request > 0.4):
                if self.motor_rx_seq is not None:
                    self.pending.pop(self.motor_rx_seq, None)
                self.motor_rx_seq = None
                self.motor_rx_pending = False

        except Exception as e:
            self.log(f"SERIAL ERROR: {e}")
            self.close_serial()
        self.after(SERIAL_UI_POLL_MS, self.poll)

    @staticmethod
    def _response_matches_context(cmd, p, context):
        """Keep a pending SEQ until response CMD/SUB/length are valid."""
        if not context:
            return True
        name = context[0]
        if name == "vehicle":
            return vehicle_response_matches(cmd, p, context[1])

        if name == "f407_pose":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_F407_DEBUG
            if cmd != RSP_F407_DEBUG or len(p) not in (16, 256):
                return False
            if len(p) < 2 or p[1] != F407_SUB_GET:
                return False
            return ((len(p) == 256 and p[0] in (0, 11)) or
                    (len(p) == 16 and p[0] in (10, 12, 13, 14)))

        if name == "f407_time_sync":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_F407_DEBUG
            if (cmd != RSP_F407_DEBUG or len(p) != 26 or
                    p[0] != 0 or p[1] != F407_SUB_TIME_SYNC or
                    len(context) < 2):
                return False
            pc_t0_us, f407_t1_us, f407_t2_us = struct.unpack_from("<QQQ", p, 2)
            return pc_t0_us == context[1] and f407_t2_us >= f407_t1_us

        if name == "device_versions":
            from device_versions import DeviceVersions
            return DeviceVersions.matches(cmd, p)

        if name == "f407_system":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_SYSTEM_INFO
            expected_sub = context[1]
            expected_lengths = {
                SYSTEM_SUB_PROTOCOL_INFO: F407_PROTOCOL_INFO_LENGTH,
                SYSTEM_SUB_DIAGNOSTICS: F407_DIAGNOSTICS_LENGTH,
                SYSTEM_SUB_UART_RECOVERY: F407_UART_RECOVERY_LENGTH,
                SYSTEM_SUB_PPS: 64,
            }
            expected_len = expected_lengths.get(expected_sub)
            if expected_len is None:
                return False
            return (cmd == RSP_SYSTEM_INFO and len(p) == expected_len and
                    p[0] == 0 and p[1] == expected_sub and
                    (expected_sub != SYSTEM_SUB_PPS or (p[2] == 1 and p[3] <= 2)))

        if name == "f407_control":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_F407_DEBUG
            return (cmd == RSP_F407_DEBUG and len(p) in (3, 8) and
                    p[1] == context[1])

        if name == "motor_status":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_MOTOR
            return (cmd == RSP_MOTOR and len(p) == 64 and
                    p[1] == MOTOR_SUB_STATUS)

        if name == "motor_rx":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_MOTOR
            return (cmd == RSP_MOTOR and len(p) == 20 and
                    p[1] == MOTOR_SUB_RX_POP)

        if name == "motor_cmd":
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_MOTOR
            return (cmd == RSP_MOTOR and len(p) == 8 and
                    p[1] == context[1])

        jy_subs = {
            "vqf_control": JY_SUB_VQF_CONTROL,
            "vqf_mode": JY_SUB_VQF_CONTROL,
            "vqf_tuning": JY_SUB_VQF_TUNING,
            "vqf_tuning_read": JY_SUB_VQF_TUNING,
            "vqf_mag_cal_save": JY_SUB_MAG_CAL_MATRIX,
            "vqf_pose": JY_SUB_VQF_GET,
            "jy_scan": JY_SUB_SCAN,
            "jy_ping": JY_SUB_PING,
            "jy_mag_params": JY_SUB_MAG_PARAMS,
            "jy_gyro_auto_read": JY_SUB_GYRO_AUTO_CFG,
            "jy_gyro_auto_write": JY_SUB_GYRO_AUTO_CFG,
            "jy_live_main": JY_SUB_READ_REGS,
            "jy_live_q": JY_SUB_READ_REGS,
            "jy_version": JY_SUB_READ_REGS,
            "jy_werror": JY_SUB_READ_REGS,
            "jy_ref": JY_SUB_READ_REGS,
            "jy_numberid": JY_SUB_READ_REGS,
            "jy_reg_read": JY_SUB_READ_REGS,
            "jy_write": JY_SUB_WRITE_REG,
            "jy_quick": JY_SUB_WRITE_REG,
            "jy_change_addr": JY_SUB_WRITE_REG,
            "jy_reg_write": JY_SUB_WRITE_REG,
            "jy_action": JY_SUB_ACTION,
        }
        expected_sub = jy_subs.get(name)
        if expected_sub is not None:
            if cmd == RSP_ERROR:
                return len(p) == 2 and p[0] == CMD_JY901B
            if cmd != RSP_JY901B or len(p) < 2 or p[1] != expected_sub:
                return False
            exact_lengths = {
                JY_SUB_VQF_CONTROL: 7,
                JY_SUB_VQF_GET: 232,
                JY_SUB_VQF_TUNING: 15,
                JY_SUB_MAG_CAL_MATRIX: 51,
            }
            return (expected_sub not in exact_lengths or
                    len(p) == exact_lengths[expected_sub])
        return True

    def handle(self, cmd, seq, p, rx_pc_us=None):
        vehicle = self.__dict__.get("vehicle")
        if cmd == 0xE0:
            if vehicle:
                vehicle.inbox.offer(self.serial_open_token, rx_pc_us or time.perf_counter_ns()//1000, p)
            return
        context = self.pending.get(seq)
        if context is not None:
            if not self._response_matches_context(cmd, p, context):
                self.log(
                    f"RX语义不匹配，保留事务：CMD=0x{cmd:02X} "
                    f"SEQ={seq} LEN={len(p)} CONTEXT={context[0]}"
                )
                return
            self.pending.pop(seq, None)
        if context and context[0] == "device_versions":
            if vehicle:
                stamp = rx_pc_us if rx_pc_us is not None else time.perf_counter_ns()//1000
                received_at = stamp / 1e6
                accepted = vehicle.versions.receive(cmd, seq, p, context, received_at)
                if accepted:
                    # 首页版本盘点与姿态页读取的是同一协议帧；通过事务/代次/接收龄验证后统一更新能力与身份。
                    # 不启动姿态显示、不额外查询，普通模式直接进小车页也具备里程计能力信息。
                    self.handle_f407_system_response(seq, p, ("f407_system", SYSTEM_SUB_PROTOCOL_INFO), stamp)
            return
        if context and context[0] == "vehicle":
            if vehicle:
                vehicle.response_rx_us = rx_pc_us if rx_pc_us is not None else time.perf_counter_ns()//1000
                # perf_counter 与 session 单调时钟用当前锚点换算，不混用下位机时钟域。
                queue_age = (time.perf_counter_ns()//1000-vehicle.response_rx_us)/1e6
                received_at = vehicle.session.clock()-queue_age
                vehicle.session.receive(cmd, seq, p, received_at=received_at,
                                        received_pc_us=vehicle.response_rx_us)
            return
        if cmd == 0xC0:
            return  # Late/unsolicited vehicle ACK cannot complete a new transaction.
        if not context or context[0] not in (
                "vqf_pose", "f407_pose", "f407_time_sync", "f407_system", "device_versions",
                "motor_cmd", "motor_status", "motor_rx", "vehicle"):
            self.log(f"RX CMD=0x{cmd:02X} SEQ={seq} LEN={len(p)}\n   {hx(p)}")

        if cmd == RSP_ECHO:
            try:
                txt = p.decode("utf-8")
                body = f"SEQ={seq}\nTEXT:\n{txt}\n\nHEX:\n{hx(p)}"
            except UnicodeDecodeError:
                body = f"SEQ={seq}\nHEX:\n{hx(p)}"
            self.setbox(self.echo_out, body)
            return

        if cmd == RSP_I2C and len(p) >= 4:
            st, addr = p[0], p[1]
            ln = struct.unpack_from("<H", p, 2)[0]
            data = p[4:4 + ln]
            self.setbox(
                self.i2c_out,
                f"SEQ: {seq}\nSTATUS: {st} ({STATUS.get(st, '未知')})\nADDR: 0x{addr:02X}\nRX_LEN: {ln}\nDATA: {hx(data)}"
            )
            return

        if cmd == RSP_CAN and len(p) >= 7:
            st, typ = p[0], p[1]
            rid = struct.unpack_from("<I", p, 2)[0]
            dlc = p[6]
            data = p[7:7 + dlc]
            self.setbox(
                self.can_out,
                f"SEQ: {seq}\nSTATUS: {st} ({STATUS.get(st, '未知')})\nTYPE: {'STD' if typ == 0 else 'EXT'}\nRX_ID: 0x{rid:X}\nDLC: {dlc}\nDATA: {hx(data)}"
            )
            return

        if cmd == RSP_JY901B:
            self.handle_jy_response(seq, p, context)
            return

        if cmd == RSP_F407_DEBUG:
            self.handle_f407_response(seq, p, context, rx_pc_us)
            return

        if cmd == RSP_SYSTEM_INFO:
            self.handle_f407_system_response(seq, p, context, rx_pc_us)
            return

        if cmd == RSP_MOTOR:
            if vehicle and context and context[0] == "motor_cmd" and p and p[0] != 0:
                vehicle.session.halt(f"电机网关拒绝：状态 {p[0]}", send_stop=True)
            self.handle_motor_response(seq, p, context)
            return

        if cmd == RSP_ERROR and len(p) >= 2:
            if p[0] == CMD_F407_DEBUG and p[1] in (1, 7):
                self.f407_request_pending = False
                self.f407_pending_seq = None
                messagebox.showerror(
                    "F407固件版本不匹配",
                    "当前F407没有识别P3命令，而是把CMD 0x20转发给了F103。\n\n"
                    "请烧录F407Project目录中新生成的F407Project.hex，"
                    "不要烧录旧wit工程或此前生成的HEX。",
                )
                return
            if (p[0] == CMD_SYSTEM_INFO and context and
                    context[0] == "f407_system" and
                    seq == self.f407_system_seq):
                self.f407_system_pending = False
                self.f407_system_seq = None
            if p[0] == CMD_MOTOR:
                if context and context[0] == "motor_status":
                    self.motor_status_pending = False
                    self.motor_status_seq = None
                if context and context[0] == "motor_rx":
                    self.motor_rx_pending = False
                    self.motor_rx_seq = None
            messagebox.showerror(
                "STM32返回错误",
                f"源CMD=0x{p[0]:02X}\n状态={p[1]} ({STATUS.get(p[1], '未知')})"
            )

    def handle_jy_response(self, seq, p, context):
        if len(p) < 2:
            self.log("JY901B响应过短")
            return

        st = p[0]
        sub = p[1]

        if sub == JY_SUB_VQF_CONTROL:
            if len(p) < 6:
                self.pose_status.set("VQF控制响应过短")
                return
            addr = p[2]
            enabled = p[3]
            period_ms = struct.unpack_from("<H", p, 4)[0]
            fusion_mode = p[6] if len(p) >= 7 else 6
            self.pose_mode.set(
                "9轴 VQF（使用磁力计）" if fusion_mode == 9 else "6轴 VQF（推荐）"
            )
            if st == 0:
                self.pose_status.set(
                    f"F103端{fusion_mode}轴VQF{'已启动' if enabled else '已停止'} · "
                    f"地址0x{addr:02X} · 采样周期{period_ms} ms"
                )
            else:
                self.pose_status.set(f"VQF控制失败：{STATUS.get(st, st)}")
                if context and context[0] == "vqf_control" and context[1] == 1:
                    self.pose_running = False
                    self.pose_btn.config(text="开始姿态显示")
            return

        if sub == JY_SUB_VQF_TUNING:
            if len(p) < 15:
                self.pose_status.set("VQF比例参数响应过短")
                return
            scales = list(struct.unpack_from("<3f", p, 3))
            if st == 0:
                self.vqf_gyro_scale = scales
                self.pose_scale_text.set(
                    f"比例 X/Y/Z = {scales[0]:.6f} / {scales[1]:.6f} / {scales[2]:.6f}"
                )
                try:
                    self._save_vqf_settings()
                except OSError as e:
                    self.log(f"VQF比例保存失败: {e}")
                reset_after = bool(context and len(context) > 2 and context[2])
                silent = bool(context and len(context) > 3 and context[3])
                if p[2] == 0:
                    self.pose_status.set("已从F103 Flash读取陀螺比例")
                elif not silent:
                    self.pose_cal_text.set(
                        f"已应用：Z轴比例 {scales[2]:.6f}；请再转360°复测。"
                    )
                    self.pose_status.set("陀螺比例已写入并保存到F103 Flash")
                if reset_after:
                    self.pose_control(2)
            else:
                self.pose_cal_text.set("参数设置或保存失败；请重新读取比例确认当前值（旧固件可能已应用）。")
                self.pose_status.set(f"VQF比例设置失败：{STATUS.get(st, st)}")
            return

        if sub == JY_SUB_MAG_CAL_MATRIX:
            if st == 0 and len(p) >= 51:
                offset = struct.unpack_from("<3f", p, 3)
                matrix = struct.unpack_from("<9f", p, 15)
                self.pose_status.set("磁场Offset和3×3矩阵已保存到F103 Flash")
                if self.mag_cal_window is not None and self.mag_cal_window.winfo_exists():
                    self.mag_cal_window.on_module_calibration_saved(offset, matrix)
            else:
                messagebox.showerror("F103磁场校准", f"保存失败：{STATUS.get(st, st)}")
            return

        if sub == JY_SUB_VQF_GET:
            if st == 0:
                self.update_pose_view(p)
            else:
                self.pose_request_pending = False
                self.pose_status.set(f"VQF读取失败：{STATUS.get(st, st)}")
            return

        if sub == JY_SUB_VQF_MOTION:
            return

        if sub == JY_SUB_SCAN:
            if len(p) < 3:
                return
            count = p[2]
            addrs = list(p[3:3 + count])
            text = ", ".join(f"0x{x:02X}" for x in addrs) if addrs else "未发现I2C设备"
            self.jy_device_status.set(f"扫描：{text}")
            if 0x50 in addrs:
                self.jy_addr.set("0x50")
            elif len(addrs) == 1:
                self.jy_addr.set(f"0x{addrs[0]:02X}")
            messagebox.showinfo("I2C扫描完成", text)
            return

        if sub == JY_SUB_PING:
            addr = p[2] if len(p) >= 3 else 0
            if st == 0 and len(p) >= 5:
                version = word_from_le(p, 3)
                self.jy_device_status.set(f"0x{addr:02X} 在线，VERSION=0x{version:04X}")
                self.jy_reg_last_values[0x2E] = version
                self.update_reg_tree_value(0x2E, version)
                self.jy_version_loaded = True
            else:
                self.jy_device_status.set(f"0x{addr:02X} 无响应：{STATUS.get(st, st)}")
            return

        if sub == JY_SUB_READ_REGS:
            if len(p) < 5:
                return
            addr, start_reg, count = p[2], p[3], p[4]
            data = p[5:5 + count * 2]

            if st != 0:
                self.jy_device_status.set(f"0x{addr:02X} 读取失败：{STATUS.get(st, st)}")
                return

            self.jy_device_status.set(f"0x{addr:02X} 在线")
            for i in range(count):
                off = i * 2
                if off + 1 < len(data):
                    reg = (start_reg + i) & 0xFF
                    val = word_from_le(data, off)
                    self.jy_reg_last_values[reg] = val
                    self.update_reg_tree_value(reg, val)

            if context:
                kind = context[0]
                if kind == "jy_live_main":
                    self.process_live_main(start_reg, data)
                elif kind == "jy_live_q":
                    self.process_live_q(start_reg, data)
                elif kind == "jy_version":
                    if count >= 1:
                        self.jy_version_loaded = True
                        self.refresh_info_line()
                elif kind == "jy_axis6_current" and count >= 1:
                    axis6 = word_from_le(data, 0)
                    label = next(
                        (name for name, value in AXIS6_MAP.items() if value == axis6),
                        f"未知值 0x{axis6:04X}",
                    )
                    self.quick_vars["算法 AXIS6"].set(label)
                    self.jy_device_status.set(
                        f"0x{addr:02X} 在线 · JY内部算法：{label}"
                    )
                elif kind in ("jy_werror", "jy_ref", "jy_numberid"):
                    self.refresh_info_line()
                elif kind == "jy_reg_read":
                    reg = context[1]
                    value = self.jy_reg_last_values.get(reg, 0)
                    self.reg_value.set(f"0x{value:04X}")
                elif kind == "mag_cal_sample":
                    if self.mag_cal_window is not None and self.mag_cal_window.winfo_exists():
                        self.mag_cal_window.add_sample(data)
            return

        if sub == JY_SUB_MAG_PARAMS:
            # STATUS SUB ADDR | HXOFF HYOFF HZOFF | MAGRANGX MAGRANGY MAGRANGZ
            if len(p) < 15:
                return
            addr = p[2]
            if st != 0:
                messagebox.showerror("读取磁场参数失败", STATUS.get(st, str(st)))
                return
            offs = [s16(word_from_le(p, 3 + i * 2)) for i in range(3)]
            ranges = [word_from_le(p, 9 + i * 2) for i in range(3)]
            for i, reg in enumerate((0x0B, 0x0C, 0x0D)):
                self.jy_reg_last_values[reg] = offs[i] & 0xFFFF
                self.update_reg_tree_value(reg, offs[i] & 0xFFFF)
            for i, reg in enumerate((0x1C, 0x1D, 0x1E)):
                self.jy_reg_last_values[reg] = ranges[i]
                self.update_reg_tree_value(reg, ranges[i])
            if self.mag_cal_window is not None and self.mag_cal_window.winfo_exists():
                self.mag_cal_window.on_device_params(offs, ranges)
            self.jy_device_status.set(f"0x{addr:02X} 已读取磁场公开校准参数")
            return

        if sub == JY_SUB_GYRO_AUTO_CFG:
            # STATUS SUB ADDR OP THR_L THR_H TIME_L TIME_H
            if len(p) < 8:
                return
            addr = p[2]
            op = p[3]
            if st != 0:
                messagebox.showerror("陀螺仪自动校准参数失败", STATUS.get(st, str(st)))
                return
            thr = word_from_le(p, 4)
            cal_time = word_from_le(p, 6)
            self.gyro_auto_thr.set(str(thr))
            self.gyro_auto_time.set(str(cal_time))
            self.jy_reg_last_values[0x61] = thr
            self.jy_reg_last_values[0x63] = cal_time
            self.update_reg_tree_value(0x61, thr)
            self.update_reg_tree_value(0x63, cal_time)
            self.gyro_auto_status.set(
                f"0x{addr:02X} 当前阈值={thr}，时间={cal_time}ms"
                + ("（已写入）" if op == 1 else "")
            )
            return

        if sub == JY_SUB_WRITE_REG:
            if len(p) < 6:
                return
            effective_addr = p[2]
            reg = p[3]
            value = word_from_le(p, 4)
            if st == 0:
                self.jy_reg_last_values[reg] = value
                self.update_reg_tree_value(reg, value)
                if context and context[0] == "jy_change_addr":
                    self.jy_addr.set(f"0x{effective_addr:02X}")
                    self.jy_new_addr.set(f"0x{effective_addr:02X}")
                    self.jy_device_status.set(f"地址已写入，当前尝试地址0x{effective_addr:02X}")
                elif context and context[0] in ("jy_quick", "jy_reg_write"):
                    self.log(f"JY WRITE OK reg=0x{reg:02X} value=0x{value:04X}")
            else:
                messagebox.showerror("JY901B写入失败", f"寄存器0x{reg:02X}\n{STATUS.get(st, st)}")
            return

        if sub == JY_SUB_ACTION:
            if len(p) < 4:
                return
            action = p[3]
            name = JY_ACTION_NAMES.get(action, f"动作{action}")
            if st == 0:
                self.log(f"JY ACTION OK: {name}")
                if action == JY_ACT_FACTORY_RESET:
                    self.jy_addr.set("0x50")
                    self.jy_new_addr.set("0x50")
                    self.jy_version_loaded = False
                if action in (JY_ACT_REBOOT, JY_ACT_FACTORY_RESET):
                    self.jy_device_status.set("设备正在重启，请稍后Ping")
                else:
                    self.jy_device_status.set(f"完成：{name}")
            else:
                messagebox.showerror("JY901B动作失败", f"{name}\n{STATUS.get(st, st)}")
            return

    # ========================================================
    # JY数据解析
    # ========================================================
    def process_live_main(self, start_reg, data):
        if start_reg != 0x34 or len(data) < 42:
            return

        words = [word_from_le(data, i * 2) for i in range(21)]
        vals = [s16(x) for x in words]

        # 0x34~0x36 ACC
        for key, raw in zip(("ax", "ay", "az"), vals[0:3]):
            g = raw / 32768.0 * 16.0
            ms2 = g * 9.8
            self.live_vars[key].set(f"{g:+.5f} / {ms2:+.4f}")

        # 0x37~0x39 GYRO
        for key, raw in zip(("gx", "gy", "gz"), vals[3:6]):
            dps = raw / 32768.0 * 2000.0
            self.live_vars[key].set(f"{dps:+.4f}")

        # 0x3A~0x3C MAG
        for key, raw in zip(("hx", "hy", "hz"), vals[6:9]):
            self.live_vars[key].set(str(raw))

        # 0x3D~0x3F ANGLE
        for key, raw in zip(("roll", "pitch", "yaw"), vals[9:12]):
            deg = raw / 32768.0 * 180.0
            self.live_vars[key].set(f"{deg:+.4f}")

        # TEMP 0x40
        self.live_vars["temp"].set(f"{vals[12] / 100.0:+.2f}")

        # D0~D3 0x41~0x44
        for key, raw in zip(("d0", "d1", "d2", "d3"), words[13:17]):
            self.live_vars[key].set(f"0x{raw:04X}")

        # Pressure 0x45/0x46, Height 0x47/0x48
        pressure_u32 = words[17] | (words[18] << 16)
        height_u32 = words[19] | (words[20] << 16)
        self.live_vars["pressure"].set(str(s32(pressure_u32)))
        self.live_vars["height"].set(str(s32(height_u32)))

    def process_live_q(self, start_reg, data):
        if start_reg != 0x51 or len(data) < 8:
            return
        for i, key in enumerate(("q0", "q1", "q2", "q3")):
            raw = s16(word_from_le(data, i * 2))
            self.live_vars[key].set(f"{raw / 32768.0:+.6f}")

    def refresh_info_line(self):
        ver = self.jy_reg_last_values.get(0x2E)
        werr = self.jy_reg_last_values.get(0x6A)
        xr = self.jy_reg_last_values.get(0x79)
        yp = self.jy_reg_last_values.get(0x7A)
        ids = [self.jy_reg_last_values.get(x) for x in range(0x7F, 0x85)]

        ver_s = f"0x{ver:04X}" if ver is not None else "--"
        werr_s = f"0x{werr:04X}" if werr is not None else "--"
        ref_s = "--" if xr is None or yp is None else f"XREF=0x{xr:04X}, YREF=0x{yp:04X}"
        id_s = "--" if any(v is None for v in ids) else " ".join(f"{v:04X}" for v in ids)

        self.jy_info.set(f"VERSION: {ver_s}    WERROR: {werr_s}    REF: {ref_s}    NUMBERID words: {id_s}")

    def update_reg_tree_value(self, addr, value):
        iid = f"{addr:02X}"
        if not hasattr(self, "reg_tree") or not self.reg_tree.exists(iid):
            return
        vals = list(self.reg_tree.item(iid, "values"))
        if len(vals) >= 5:
            vals[4] = f"0x{value:04X}"
            self.reg_tree.item(iid, values=vals)

    # ========================================================
    # UI辅助
    # ========================================================
    def setbox(self, w, text):
        w.config(state="normal")
        w.delete("1.0", "end")
        w.insert("1.0", text)
        w.config(state="disabled")

    def log(self, text):
        self.logbox.config(state="normal")
        self.logbox.insert("end", f"[{time.strftime('%H:%M:%S')}] {text}\n")
        if int(self.logbox.index("end-1c").split(".")[0]) > 1500:
            self.logbox.delete("1.0", "301.0")
        self.logbox.see("end")
        self.logbox.config(state="disabled")

    def clear_log(self):
        self.logbox.config(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.config(state="disabled")

    def close_app(self):
        try:
            if self.mag_cal_window is not None and self.mag_cal_window.winfo_exists():
                self.mag_cal_window.stop_sampling_only()
                self.mag_cal_window.destroy()
        except Exception:
            pass
        try:
            if self.acc_cal_dialog is not None and self.acc_cal_dialog.winfo_exists():
                self.acc_cal_dialog.destroy()
        except Exception:
            pass
        self.close_serial()
        self.vehicle.inbox.stop_record()
        self.after(150, self.destroy)


if __name__ == "__main__":
    App().mainloop()


