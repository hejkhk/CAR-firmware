"""Host wire codec and register definitions; no GUI or physical IO."""
import struct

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
