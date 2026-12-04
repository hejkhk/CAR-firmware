"""Nonblocking shared-transport transactions, lease and image staging."""
import math
import binascii
import struct
import time
from tx_scheduler import READ_SUBS,ReadDeferred
from vehicle_protocol import CMD, STATUS, decode_status, response_matches, validate_image, decode_flash

class VehicleSession:
    def __init__(self, send, forget, event, clock=None):
        self.send, self.forget, self.event = send, forget, event
        self.clock = time.monotonic if clock is None else clock
        # Windows Python3.10的monotonic可能只有15.625ms分辨率；
        # 与串口read的QPC时戳精确比较时，必须保留独立的QPC请求窗口。
        self.receipt_clock = time.perf_counter if clock is None else clock
        self.jobs = {}
        self.status = None
        self.status_at = 0
        self.status_request_at = None
        self.status_query_generation = 0
        self.response_received_at = 0
        self.last_tick = self.clock()
        self.lease_until = 0
        self.heartbeat_at = 0
        self.lease_source = None
        self.token = 0
        self.stage = None
        self.stage_generation = 0
        self.stage_failure = None
        self.connection_generation = 0
        self.verified_image = None
        self.transition = False

    def request(self, payload, callback=None, timeout=1.0):
        payload = bytes(payload)
        if not payload or len(payload) > 256: raise ValueError('请求长度 1~256')
        if payload == b'\x03':
            # STOP使F407控制纪元推进；旧状态查询/缓存不得为下一次按键授权。
            if self.lease_until or any(j[0][0] in (5,0x11,0x12,0x13,0x22,0x23,0x25,0x70,0x71) for j in self.jobs.values()):
                self.halt('STOP撤销本地控制')
            self.status = None
            self.status_at = 0
            self.status_query_generation += 1
        readonly=payload[0] in READ_SUBS
        # 查询发起即推进水位；即使满队列/未提交/错误回复，也不能复活切换前的旧状态。
        # 代次不依赖QPC分辨率：同一时刻发起的两次查询仍有严格先后。
        status_generation = None
        if payload == b'\x01':
            self.status_query_generation += 1
            status_generation = self.status_query_generation
            self.status_request_at = self.receipt_clock()
        if not readonly and len(self.jobs)>=12:
            # 控制抢占未完成的只读事务，不取消任何写/升级；遗留回包不再完成新事务。
            for seq,job in list(self.jobs.items()):
                if job[0][0] in READ_SUBS:
                    self.jobs.pop(seq,None);self.forget(seq)
                    if job[2]:
                        try:job[2](None,'只读查询已为控制让路')
                        except Exception as exc:self.last_read_callback_error=str(exc)
                    if len(self.jobs)<12:break
        if len(self.jobs)>=12 and readonly:raise ReadDeferred('只读查询为控制/写入让路')
        if len(self.jobs)>=12 and payload!=b'\x03':raise RuntimeError('控制/写入事务队列忙')
        if len(self.jobs)>=13:raise RuntimeError('停止事务仍在等待确认')
        started_at = self.clock()
        receipt_start = self.receipt_clock()
        seq = self.send(CMD, payload, ('vehicle', payload))
        if seq is None:
            owner=getattr(self.send,'__self__',None)
            detail=owner.__dict__.get('last_send_error','') if owner is not None else ''
            if readonly:raise ReadDeferred(detail or '只读查询等待串口容量')
            raise RuntimeError(detail or '命令未进入发送队列')
        # 事务截止时间属于 PC 单调时钟域，不可与下位机启动时间直接相减。
        self.jobs[seq] = (payload, started_at+timeout, callback, started_at,
                          receipt_start, receipt_start+timeout, status_generation)
        return seq

    def has(self, sub):
        return any(j[0][0] == sub for j in self.jobs.values())

    def receive(self, cmd, seq, p, received_at=None, received_pc_us=None):
        job = self.jobs.get(seq)
        if job is None or not response_matches(cmd, p, job[0]): return False
        now = self.clock()
        received_at = now if received_at is None else received_at
        # received_at 属于 PC 单调时钟；它是串口 read 批次完成时刻，不是 UI 处理时刻。
        # 请求前已接收的旧队列回复不能因8位SEQ复用完成新事务。
        # 截止用read时刻，另查250ms队列龄；不把及时回复因UI排队误判超时。
        if received_pc_us is None:
            invalid_window = received_at > job[1] or received_at < job[3]
        else:
            # App传来的原始read时刻与请求QPC边界同域，不用粗时钟锚点倒推下界。
            receipt = received_pc_us / 1e6
            receipt_now = self.receipt_clock()
            invalid_window = (not math.isfinite(receipt) or receipt > receipt_now or
                              receipt_now-receipt > .25 or
                              receipt < job[4] or receipt > job[5])
        if (not math.isfinite(received_at) or received_at > now or
                now-received_at > .25 or invalid_window):
            del self.jobs[seq]
            self.forget(seq)
            error = '响应超时/接收队列过期；执行状态未知，不自动重发'
            if job[0][0] in (5, 0x11, 0x12, 0x13, 0x22, 0x23, 0x25, 0x70, 0x71):
                self.halt('心跳：'+error if job[0][0]==5 else error, send_stop=True)
            if job[2]: job[2](None, error)
            self.event('timeout', job[0][0])
            return False
        # 多个状态查询可能交叉：旧请求晚到不能把已确认DEBUG/纪元覆盖回NORMAL。
        # 按发起代次排序，不屏蔽最新请求观察到的真实主控重启/时钟回退。
        if job[0][0] == 1 and job[6] != self.status_query_generation:
            del self.jobs[seq]
            self.forget(seq)
            if job[2]: job[2](None, '较旧状态查询已被新查询取代')
            self.event('stale_status', seq)
            return False
        # 按接收时刻判断事务及时性，但旧心跳不能复活已经到期的运动租约。
        if self._check_lease(now) and job[0][0] in (5, 0x11, 0x12, 0x13, 0x22, 0x23, 0x25, 0x70, 0x71):
            self.forget(seq)
            error = '运行上限/界面停顿/状态过期；旧控制回复不续跑'
            if job[2]: job[2](None, error)
            self.event('timeout', job[0][0])
            return False
        self.response_received_at = received_at
        del self.jobs[seq]
        error = f'返回 {STATUS.get(p[0], p[0])}' if cmd != 0xFF and p[0] else None
        if cmd == 0xFF: error = f'固件不支持 CMD40：{p.hex(" ")}'
        sub = job[0][0]
        if not error and sub == 1:
            status = decode_status(p)
            old = self.status
            # 控制纪元变化或启动时间倒退会撤销动作租约，旧 token 不应跨启动继续使用。
            if old and (old['epoch'] != status['epoch'] or status['time_us'] < old['time_us']):
                # 新纪元本身已证明旧会话失效，不再重复STOP推进下一纪元。
                self.halt('控制纪元/启动时间改变', send_stop=(old['epoch'] == status['epoch']))
                self.token = status['token']
            elif old:
                self.token = max(self.token, status['token'])
            else:
                self.token = status['token']
            self.status, self.status_at = status, received_at
            if status['fatal'] or status['motion_flags'] & 2:
                self.halt('F407 故障/运动锁定', send_stop=True)
        if not error and sub == 3:
            # STOP确认后只读刷新；既不重试运动，也不自动建立新租约。
            try: self.request(b'\x01')
            except (RuntimeError, ValueError): pass
        if error and sub in (5, 0x11, 0x12, 0x13, 0x22, 0x23, 0x25, 0x70, 0x71):
            self.halt('心跳被拒绝：'+error if sub==5 else error, send_stop=True)
        if job[2]: job[2](p, error)
        self.event('response', (sub, p, error))
        return True

    def ready(self, mode=None):
        if self.transition: raise ValueError('正在切换模式，等待新的状态确认')
        if not self.status or not 0 <= self.clock()-self.status_at <= 1.5:
            raise ValueError('先查询整车状态，状态须在 1.5 秒内更新')
        if self.status['caps'] & 0x3F != 0x3F: raise ValueError('整车能力位不匹配')
        if mode is not None and self.status['mode'] != mode:
            raise ValueError(f'请先切换模式：{("NORMAL", "DEBUG", "MAINTENANCE")[mode]}')
        return self.status

    def next_token(self):
        self.ready()
        if self.token >= 0x7FFFFFFE:
            raise ValueError('控制 token 接近边界，请停止并重新切换模式')
        self.token += 1
        return self.token

    def start_lease(self, seconds, source):
        s = self.ready()
        if s['fatal'] or s['motion_flags'] & 2 or s['mode'] == 2:
            raise ValueError('当前状态禁止运动')
        if not 0 < seconds <= 120: raise ValueError('本次运行上限 0~120 秒')
        if self.lease_until and self.lease_source != source:
            raise ValueError('先停止正在执行的另一控制域，再启动本次控制')
        # 租约限定本次显式运行的最长时间，后续心跳不延长此绝对截止时间。
        self.lease_until = self.clock()+seconds
        self.lease_source = source
        self.last_tick = self.clock()
        self.heartbeat_at = self.clock()

    def halt(self, reason, send_stop=False):
        active = self.lease_until != 0
        self.lease_until = 0
        self.lease_source = None
        for seq, job in list(self.jobs.items()):
            if job[0][0] in (5, 0x11, 0x12, 0x13, 0x22, 0x23, 0x25, 0x70, 0x71):
                self.jobs.pop(seq, None)
                self.forget(seq)
        self.event('halt', reason)
        if send_stop and active:
            try: self.request(b'\x03')
            except (RuntimeError, ValueError): pass

    def stop(self):
        self.halt('停止请求')
        return self.request(b'\x03')

    def abort_application(self):
        """No UI callbacks: revoke motion, stop future stage work, retain admitted writes."""
        errors = []
        self.lease_until = 0; self.lease_source = None
        self.status = None; self.status_at = 0
        self.status_query_generation += 1
        self.stage = None; self.verified_image = None; self.stage_generation += 1
        self.transition = False
        for seq, job in list(self.jobs.items()):
            if job[0][0] in READ_SUBS or job[0][0] in (5,0x11,0x12,0x13,0x22,0x23,0x25,0x70,0x71):
                self.jobs.pop(seq, None)
                try: self.forget(seq)
                except Exception as exc: errors.append('forget: '+repr(exc))
            else:
                # 已提交写操作仍可完成/消费ACK，但旧回调绝不继续上传或激活。
                self.jobs[seq] = (*job[:2], None, *job[3:])
        try: self.request(b'\x03')
        except Exception as exc: errors.append('STOP submission: '+repr(exc))
        return errors

    def disconnect(self):
        # 只读诊断回调也绑定连接代次，旧串口结果不能写回重连后的界面。
        self.connection_generation += 1
        self.halt('连接已断开；重新连接后需显式启动')
        for seq in list(self.jobs): self.forget(seq)
        self.jobs.clear()
        self.status = None
        self.status_request_at = None
        self.status_query_generation = 0
        self.token = 0
        self.transition = False
        self.cancel_stage()

    def _check_lease(self, now):
        # 收包回调也检查绝对租约、UI停顿和旧状态，不能等待下一个tick才停止。
        if not self.lease_until:return False
        if now-self.last_tick > .25:reason='上位机调度停顿超过250ms'
        elif now >= self.lease_until:reason='达到本次运行时限'
        elif now-self.status_at > 1.5:reason='整车状态超过1.5秒未更新'
        else:return False
        self.halt(reason+'；停止，不自动续跑', send_stop=True)
        return True

    def tick(self, defer_response_timeouts=False):
        now = self.clock()
        self._check_lease(now)
        self.last_tick = now
        for seq, job in list(self.jobs.items()):
            if seq not in self.jobs: continue
            receipt_now = self.receipt_clock()
            # 分片分派尚未清空时留出既有250ms接收龄窗口；不延长租约或接受迟收回复。
            if receipt_now > job[5] and (not defer_response_timeouts or receipt_now > job[5]+.25):
                del self.jobs[seq]
                self.forget(seq)
                if job[0][0] in (5, 0x11, 0x12, 0x13, 0x22, 0x23, 0x25, 0x70, 0x71):
                    self.halt('心跳应答超时' if job[0][0]==5 else '控制响应超时', send_stop=True)
                if job[2]: job[2](None, '响应超时；执行状态未知，不自动重发')
                self.event('timeout', job[0][0])
        if self.lease_until and now >= self.heartbeat_at and not self.has(5):
            self.heartbeat_at = now+.10
            try:
                self.request(b'\x05'+struct.pack('<I', self.status['epoch']), timeout=.22)
            except (RuntimeError, ValueError) as exc:
                self.halt('心跳未提交：'+str(exc), send_stop=True)

    def cancel_stage(self):
        self.verified_image = None
        self.stage_generation += 1
        self.stage = None
        self.event('stage', '已停止提交后续分块；已提交的 Flash 操作仍会完成')

    def begin_stage(self, image, target, version):
        status = self.ready(2)
        if self.stage is not None: raise ValueError('已有镜像暂存任务')
        if target not in (0, 1, 2) or not 0 <= version <= 0xFFFFFFFF: raise ValueError('镜像目标/版本错误')
        if not status['caps'] & (0x40 if target==0 else 0x80): raise ValueError('固件尚未声明对应 Bootloader 升级能力')
        validate_image(image,target,version)
        self.verified_image = None
        self.stage_generation += 1
        gen = self.stage_generation
        self.stage_failure = None
        self.stage = {'image': bytes(image), 'offset': 0, 'confirmed': 0,
                      'command': 0x40, 'pending_offset': 0, 'pending_size': 0,
                      'generation': gen, 'target':target, 'version':version}
        payload = b'\x40'+struct.pack('<BIII', target, len(image), binascii.crc32(image), version)
        try:
            # 远端候选区14次擦除+元数据换bank/两次提交可达51秒；网关55秒，PC留60秒。
            self.request(payload, lambda p,e: self._stage_next(gen,e), timeout=60 if target else 600)
        except Exception as exc:
            self._stage_failed(str(exc), notify=False)
            raise
        self.event('stage', '等待候选区擦除；仅暂存，不激活')

    def _stage_next(self, gen, error):
        # 分块回调携带暂存代次，取消后到达的旧回调不得继续提交下一块。
        if self.stage is None or gen != self.stage_generation: return
        if error:
            self._stage_failed(error); return
        s = self.stage
        if s['command'] == 0x41:
            # offset 是已提交水位；只有对应写入ACK成功才推进 confirmed。
            s['confirmed'] = s['pending_offset'] + s['pending_size']
        off, image = s['offset'], s['image']
        try:
            if off < len(image):
                block = image[off:off+192]
                s['offset'] += len(block)
                s.update(command=0x41, pending_offset=off, pending_size=len(block))
                self.request(b'\x41'+struct.pack('<I', off)+block,
                             lambda p,e: self._stage_next(gen,e), timeout=10 if s['target'] else 8)
                self.event('stage', f'已确认 {off}/{len(image)} 字节；正在发送 {len(block)} 字节')
            else:
                s.update(command=0x42, pending_offset=off, pending_size=0)
                self.request(b'\x42', lambda p,e: self._stage_done(gen,e), timeout=15 if s['target'] else 60)
                self.event('stage', '全部分块已确认，等待全镜像 CRC 校验')
        except (RuntimeError, ValueError) as exc:
            self._stage_failed(str(exc))

    def _stage_failed(self, error, notify=True):
        s = self.stage
        if s is None: return
        command = s['command']
        self.stage_failure = dict(generation=s['generation'], target=s['target'],
                                  version=s['version'], command=command,
                                  phase={0x40: 'BEGIN', 0x41: 'WRITE', 0x42: 'VERIFY'}[command],
                                  offset=s['pending_offset'], confirmed=s['confirmed'],
                                  total=len(s['image']), error=str(error))
        self.stage = None
        label = {0x40: '进入升级程序/准备候选区', 0x41: '分块写入', 0x42: '完整镜像CRC校验'}[command]
        detail = (f"{label}失败（子命令0x{command:02X}，offset={self.stage_failure['offset']}，"
                  f"已确认{self.stage_failure['confirmed']}/{self.stage_failure['total']}字节）：{error}")
        prefix = '暂存失败' if command == 0x42 else '暂存终止'
        if notify: self.event('stage', f'{prefix}：{detail}')

    def _stage_done(self, gen, error):
        if self.stage is None or gen != self.stage_generation: return
        if error:
            self.verified_image = None
            self._stage_failed(error); return
        self.verified_image = dict(self.stage)
        self.stage = None
        self.event('stage', 'CRC 与目标校验完成；请显式激活。F103 会话闲置 10 秒后释放，超时请重新暂存。')

    def release_update(self):
        self.cancel_stage()
        return self.request(b'\x44',timeout=8)

    def activate(self):
        status=self.ready(2)
        image=self.verified_image
        if image is None or self.stage is not None: raise ValueError('先完成本次镜像暂存与校验')
        if not status['caps'] & (0x40 if image['target']==0 else 0x80): raise ValueError('固件升级能力不匹配')
        generation=self.stage_generation
        def checked(p,error):
            # STOP/取消/断线后到达的候选状态回包不得续发安装命令。
            if generation!=self.stage_generation or self.verified_image is not image or self.stage is not None:return
            if error:
                self.event('stage',error);return
            try:
                current=self.ready(2)
                if not current['caps'] & (0x40 if image['target']==0 else 0x80):raise ValueError('固件升级能力已改变，未提交安装。')
                if current['fatal'] or current['lease']:raise ValueError('设备未停止或存在故障，未提交安装。')
            except ValueError as exc:
                self.event('stage',str(exc));return
            flash=decode_flash(p)
            if not flash['verified'] or flash['backend']!=1+image['target'] or flash['image_size']!=len(image['image']):
                self.verified_image=None
                self.event('stage','候选状态已改变或节点会话已超时；请重新暂存');return
            self.verified_image=None
            def activated(p,error):
                self.event('stage', '激活结果未知：'+error if error else '已接受激活。等待节点启动/确认；F407 会断开 USB，请重新连接并查询启动状态。ACK 不是升级验收。')
            self.request(b'\x43',activated,timeout=15 if image['target'] else 8)
        return self.request(b'\x30',checked)
