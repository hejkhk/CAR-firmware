"""连接后的只读版本盘点；设备回报与待上传固件包是两种不同的数据。"""
import math
import struct
import time


def f407_protocol_compatible(p, required_capabilities=0x7F, p3_length=256):
    """版本盘点、安装核验与姿态页共用同一F407协议门禁。"""
    return (len(p) == 64 and p[:2] == b'\0\1' and
            p[2] == 1 and p[3] >= 2 and p[7] == 2 and p[60] == 2 and
            struct.unpack_from('<H', p, 46)[0] == p3_length and
            struct.unpack_from('<Q', p, 16)[0] != 0 and
            struct.unpack_from('<I', p, 8)[0] & required_capabilities == required_capabilities)


class DeviceVersions:
    def __init__(self, send, forget, clock=time.perf_counter):
        self.send, self.forget, self.clock = send, forget, clock
        self.generation = 0
        self.connected = False
        self.pending = None
        self.info = None
        self.arm = None
        self.diag = None
        self.next_query = 0

    def reset(self, connected=False):
        if self.pending is not None:
            self.forget(self.pending[0])
        self.generation += 1
        self.connected = connected
        self.pending = self.info = self.arm = self.diag = None
        self.next_query = 0

    @staticmethod
    def matches(cmd, p):
        return ((cmd == 0xA1 and len(p) == 64 and p[:2] == b'\0\1') or
                (cmd == 0xFF and len(p) == 2 and p[0] == 0x21))

    def tick(self, gateway_fresh, paused=False):
        now = self.clock()
        if self.pending is not None and now > self.pending[1]:
            self.forget(self.pending[0])
            self.pending = None
        if not self.connected or not gateway_fresh or paused or self.pending or now < self.next_query:
            return
        # 独立SEQ上下文，不占用姿态页的协议信息事务，也不启动姿态/校准/维护。
        self.next_query = now + 2
        seq = self.send(0x21, b'\1', ('device_versions', self.generation))
        if seq is not None:
            self.pending = (seq, now + 1, now)

    def receive(self, cmd, seq, p, context, received_at):
        now = self.clock()
        if (not self.connected or self.pending is None or seq != self.pending[0] or
                context != ('device_versions', self.generation) or not self.matches(cmd, p)):
            return False
        # 截止时间用真实read接收时刻；UI排队龄另限250ms，沿用时间戳修复原则。
        pending = self.pending
        self.pending = None
        if (not math.isfinite(received_at) or not pending[2] <= received_at <= pending[1] or
                not 0 <= now-received_at <= .25):
            return False
        if cmd == 0xFF:
            self.info = None
            return False
        boot, imu_boot = struct.unpack_from('<QQ', p, 16)
        if not boot:
            self.info = None
            return False
        if self.info is not None and self.info['boot'] != boot:
            self.arm = self.diag = None
        compatible = f407_protocol_compatible(p)
        self.info = dict(at=received_at, boot=boot, imu_boot=imu_boot,
                         f407_compatible=compatible,
                         version='.'.join(map(str, p[4:7])), build=struct.unpack_from('<I', p, 12)[0],
                         # 信息已收到不等于协议兼容；网关拒绝的节点不得作为版本/安装验收证据。
                         imu_valid=compatible and p[38] == 1 and p[61] == 1 and bool(imu_boot),
                         imu_version='.'.join(map(str, p[34:37])),
                         imu_build=struct.unpack_from('<I', p, 52)[0])
        return True

    def arm_status(self, status, received_at):
        if self.arm is None or self.arm['boot_id'] != status['boot_id'] or not status['online']:
            self.diag = None
        self.arm = dict(status, at=received_at)

    def arm_diagnostic(self, diagnostic, received_at):
        self.diag = dict(diagnostic, at=received_at)

    def text(self, gateway_fresh=False):
        if not self.connected:
            return 'F407：未连接\n103-1：未连接\n103-2：未连接'
        now = self.clock()
        info = self.info
        fresh = gateway_fresh and info is not None and 0 <= now-info['at'] <= 6
        if fresh:
            note = '设备回报' if info.get('f407_compatible') is True else '协议不兼容，仅版本回报'
            lines = [f"F407：{info['version']} · 构建 {info['build']}（{note}）"]
            lines.append(f"103-1：{info['imu_version']} · 构建 {info['imu_build']}（节点报告）"
                         if info['imu_valid'] else '103-1：未读取 / 节点信息无效')
        else:
            hint = '待读取' if info is None else '已过期，等待重新读取'
            lines = ['F407：'+hint, '103-1：'+hint]
        arm, diag = self.arm, self.diag
        arm_fresh = gateway_fresh and arm is not None and 0 <= now-arm['at'] <= 1.5
        if not arm_fresh:
            lines.append('103-2：未读取 / 状态未确认')
        elif not arm['online'] or not arm['boot_id']:
            lines.append('103-2：离线，版本未读取')
        elif diag is None or not 0 <= now-diag['at'] <= 1 or not 0 < diag['version'] <= 0xFFFFFF:
            lines.append('103-2：在线，等待版本报告')
        else:
            v = diag['version']
            # 旧0x27没有版本采集时间/boot_id，不能冒充本次启动的已核验版本。
            lines.append(f'103-2：{v >> 16}.{(v >> 8) & 255}.{v & 255}（网关版本缓存，待核验）')
        return '\n'.join(lines)
