"""Pure codecs for F407 vehicle schema 1 (20261003). No serial/Tk dependencies."""
import math
import struct

CMD, RESPONSE, TELEMETRY = 0x40, 0xC0, 0xE0
STATUS = {0: 'OK', 1: 'INVALID', 2: 'LOCKED', 3: 'OFFLINE',
          4: 'BUSY', 5: 'UNSUPPORTED', 6: 'IO_ERROR', 7: 'NOT_READY'}
MODES = ('NORMAL', 'DEBUG', 'MAINTENANCE')
LENGTHS = {1: 80, 2: 2, 3: 2, 4: 2, 5: 2, 0x10: 2, 0x11: 2,
           0x12: 2, 0x13: 2, 0x14: 2, 0x15: 40, 0x16: 2, 0x20: 2, 0x21: 2, 0x22: 2, 0x23: 2, 0x24: 100,
           0x25: 2, 0x27: 46, 0x30: 30, 0x31: 2, 0x40: 2, 0x41: 2, 0x42: 2,
           0x43: 2, 0x44: 2, 0x45: 30, 0x46: 32, 0x50: 3, 0x60: 2, 0x70: 2, 0x71: 2, 0x72: 2, 0x73: 44}

def floats(values, count):
    v = tuple(float(x) for x in values)
    if len(v) != count or not all(math.isfinite(x) and abs(x) <= 3.4e38 for x in v):
        raise ValueError(f'需要 {count} 个有限数')
    return v

def geometry(values):
    v = floats(values, 4)
    if not (0.01 <= v[0] <= 1 and 0.05 <= v[1] <= 3 and
            1 <= v[2] <= 1000 and 0 < v[3] <= 6000):
        raise ValueError('半径 0.01~1 m；轮距 0.05~3 m；减速比 1~1000；最大转速 (0,6000] RPM')
    return struct.pack('<4f', *v)

def limits(lower, upper):
    lo, hi = floats(lower, 6), floats(upper, 6)
    if any(not -12.566371 <= a < b <= 12.566371 for a, b in zip(lo, hi)):
        raise ValueError('每轴下限 < 上限，范围 ±12.566371 rad；请填实际机械限位')
    return struct.pack('<12f', *(lo + hi))

def config_blob(geom, lo, hi, flags=3):
    if flags not in range(4):
        raise ValueError('配置 flags 必须为 0~3')
    return (bytes([1, flags, 0, 0]) + (geometry(geom) if flags & 1 else bytes(16))
            + (limits(lo, hi) if flags & 2 else bytes(48)))

def decode_config(p):
    if len(p) != 68 or p[0] != 1 or p[1] > 3 or p[2:4] != b'\0\0':
        raise ValueError('配置格式不匹配')
    g = struct.unpack_from('<4f', p, 4)
    lo, hi = struct.unpack_from('<6f', p, 20), struct.unpack_from('<6f', p, 44)
    if p[1] & 1: geometry(g)
    if p[1] & 2: limits(lo, hi)
    return {'flags': p[1], 'geometry': g, 'lower': lo, 'upper': hi}

def native_packet(raw, node=None):
    raw = bytes(raw)
    if not (5 <= len(raw) <= 64 and raw[0] == 0xC5 and raw[-1] == 0x5C
            and raw[-2] == sum(raw[:-2]) & 255):
        raise ValueError('电机原始帧的长度、帧头/尾或校验错误')
    if node is not None and raw[1] != node:
        raise ValueError('原始帧地址必须与选中关节一致')
    return raw

def response_matches(cmd, p, request):
    if not request: return False
    if cmd == 0xFF:
        return len(p) == 2 and p[0] == CMD
    if cmd != RESPONSE or len(p) < 2 or p[1] != request[0] or p[0] not in STATUS:
        return False
    if p[0]: return len(p) == 2
    sub = request[0]
    try:
        if sub == 0x32:
            if len(p) == 2: return True
            decode_config(p[2:]); return True
        if sub == 0x26:
            if len(p) == 2: return True
            if len(p) < 19 or p[10:12] != b'\0\x20' or not 1 <= p[12] <= 6:
                return False
            if len(p) != 14 + p[13]: return False
            native_packet(p[14:], p[12]); return True
        if len(p) != LENGTHS.get(sub): return False
        if sub == 1: return p[2] == 1 and p[3] < 3 and all(x < 2 for x in p[64:66])
        if sub == 0x73:
            from route_protocol import status
            status(p)
        if sub == 0x15:
            from drive_ui import drive_status
            drive_status(p)
        if sub == 0x46: return p[2] == 1 and p[3] <= 2 and p[4] <= 8 and p[5] <= 7 and not (struct.unpack_from("<H", p, 14)[0] & ~15)
        if sub == 0x50: return len(request) == 2 and p[2] == request[1]
        if sub == 0x24: floats(struct.unpack_from('<12f', p, 52), 12)
        return True
    except (ValueError, struct.error):
        return False

def decode_status(p):
    if not response_matches(RESPONSE, p, b'\1') or p[0]: raise ValueError('状态格式错误')
    result = dict(zip(('build','time_us','epoch','fatal','previous_fatal','reply_drops',
                      'telemetry_drops','free_heap'), struct.unpack_from('<IQ6I', p, 4)))
    result.update(mode=p[3], stack_words=struct.unpack_from('<6I', p, 40),
                  geometry_valid=p[64], lease=p[65], motion_flags=p[66],
                  arm_online=p[67], arm_synced=p[68], arm_homed=p[69],
                  flash_ready=p[70], image_verified=p[71],
                  token=struct.unpack_from('<I', p, 72)[0], caps=struct.unpack_from('<I', p, 76)[0])
    return result

def decode_arm(p):
    if not response_matches(RESPONSE, p, b'\x24') or p[0]: raise ValueError('机械臂状态格式错误')
    return dict(online=p[2], synced=p[3], homed=p[4], fault=p[5], result=p[6], limits=p[7],
                boot_id=struct.unpack_from('<Q', p, 8)[0], received_us=struct.unpack_from('<Q', p, 16)[0],
                sample_us=struct.unpack_from('<Q', p, 24)[0],
                rtt_us=struct.unpack_from('<I', p, 32)[0], token=struct.unpack_from('<I', p, 36)[0],
                errors=struct.unpack_from('<3I', p, 40), q=struct.unpack_from('<6f', p, 52),
                dq=struct.unpack_from('<6f', p, 76))

def decode_flash(p):
    if not response_matches(RESPONSE, p, b'\x30') or p[0]: raise ValueError('Flash 状态格式错误')
    return dict(ready=p[2], busy=p[3], verified=p[4], backend=p[5], backend_name={0:"旧版外部 NOR",1:"F407 内部 Flash",2:"F103-1 W25Q32",3:"F103-2 W25Q32"}.get(p[5],"未知"),
                **dict(zip(('jedec','capacity','errors','generation','staged','image_size'),
                           struct.unpack_from('<6I', p, 6))))

def decode_telemetry(p):
    if len(p) < 4 or p[1] != 1: raise ValueError('遥测 schema 错误')
    topic = p[0]
    if topic == 6:
        from arm_info import decode_record
        return decode_record(p)
    d = {'topic': topic, 'raw_hex': p.hex(' ')}
    if topic == 1 and len(p) == 56:
        qg = floats(struct.unpack_from('<7f', p, 28), 7)
        d.update(valid=p[2], now_us=struct.unpack_from('<Q', p, 4)[0],
                 sample_us=struct.unpack_from('<Q', p, 12)[0],
                 generation=struct.unpack_from('<I', p, 20)[0], samples=struct.unpack_from('<I', p, 24)[0],
                 quaternion=qg[:4], gyro=qg[4:])
    elif topic == 2 and len(p) == 72:
        q = floats(struct.unpack_from('<12f', p, 24), 12)
        d.update(online=p[2], synced=p[3], homed=p[4], fault=p[5],
                 sample_us=struct.unpack_from('<Q', p, 8)[0], received_us=struct.unpack_from('<Q', p, 16)[0], q=q[:6], dq=q[6:])
    elif topic == 3 and p[2] <= 4 and len(p) == 4 + p[2]*24:
        records = []
        for i in range(p[2]):
            off = 4+i*24
            if p[off+12] > 8: raise ValueError('CAN DLC > 8')
            records.append(dict(time_us=struct.unpack_from('<Q', p, off)[0],
                                can_id=struct.unpack_from('<I', p, off+8)[0], data=p[off+13:off+13+p[off+12]].hex(' ')))
        d['records'] = records
    elif topic == 4 and len(p) >= 14 and p[2] == 1 and p[3] in (0x90, 0xFF):
        raw = p[12:]
        if p[3] == 0x90:
            if len(raw) < 5 or raw[1] != 2 or len(raw) != 5 + raw[4]*2:
                raise ValueError('JY 寄存器响应长度错误')
            d.update(register=raw[3], count=raw[4])
        elif len(raw) != 2: raise ValueError('JY 错误响应长度错误')
        d.update(received_us=struct.unpack_from('<Q', p, 4)[0], timestamp_kind='F407 接收时刻（非采样时刻）')
    elif topic == 5 and len(p) == 244:
        if p[12:14] != b'\0\x09' or p[3] not in (0,1):
            raise ValueError('VQF 数据头错误')
        floats(struct.unpack_from('<8f', p, 44), 8)
        d.update(synced=p[3], sample_us=struct.unpack_from('<Q', p, 4)[0], vqf_hex=p[12:].hex(' '))
    else:
        raise ValueError('遥测 topic 或精确长度错误')
    return d

def arm_target(epoch, token, execute_us, duration_ms, q):
    q = floats(q, 6)
    if not 20 <= duration_ms <= 10000 or any(abs(v) > 12.566371 for v in q):
        raise ValueError('目标角度 ±12.566371 rad；时长 20~10000 ms')
    return b'\x22' + struct.pack('<IIQI6fB', epoch, token, execute_us, duration_ms, *q, 0)


def validate_image(image, target, version):
    if target not in (0,1,2): raise ValueError('未知镜像目标')
    base,limit,ram=(0x08020000,0x20000,0x20020000) if target==0 else (0x08002000,0xDC00,0x20005000)
    if not 24 <= len(image) <= limit: raise ValueError('镜像超过应用分区（F407 128KB / F103 55KB，含16字节标记）')
    sp,pc=struct.unpack_from('<II',image)
    tag,node,address,build=struct.unpack_from('<4I',image,len(image)-16)
    if tag!=0x3241544F or node!=target or address!=base or build!=version:
        raise ValueError('OTA 镜像标记/目标/版本不一致；请选择打包生成的 OTA.bin，不是原始 BIN 或 HEX')
    if sp%8 or not 0x20000000 < sp <= ram or not pc&1 or not base <= (pc&~1) < base+len(image)-16:
        raise ValueError('镜像向量地址不匹配应用分区')
    return True
