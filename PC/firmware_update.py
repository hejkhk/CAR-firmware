"""简洁升级入口；复用原会话，不另开串口，不绕过目标/版本/确认门禁。"""
import hashlib
import binascii
import json
import struct
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from vehicle_protocol import validate_image

TARGETS = ('F407 主控', '103-1 惯导模块', '103-2 机械臂模块')
PACKAGES = ('F407_OTA.bin', 'F103_IMU_OTA.bin', 'F103_ARM_OTA.bin')
RELEASE = Path(__file__).resolve().parents[1] / '固件' / 'OTA'
OTA_STAGES = ('空闲', '中止UART', '硬件复位', 'Bootloader握手', '准备/擦除候选区',
              '写入固件分块', '校验完整镜像', '请求激活', '释放升级会话')
OTA_ERRORS = ('无错误', 'UART中止失败', '接收DMA启动失败', 'UART发送失败',
              '等待Bootloader回复超时', 'HELLO字段不匹配', 'Bootloader返回错误', 'Bootloader回复格式错误')


def decode_ota_diagnostics(payload):
    """CMD40/46只读最近失败快照；不把它解释成新的升级执行或接线结论。"""
    p = bytes(payload)
    if (len(p) != 32 or p[:3] != b'\0\x46\1' or p[3] > 2 or
            p[4] >= len(OTA_STAGES) or p[5] >= len(OTA_ERRORS)):
        raise ValueError('OTA诊断长度/schema/枚举不匹配')
    received_len, flags = struct.unpack_from('<HH', p, 12)
    if flags & ~0x0F:
        raise ValueError('OTA诊断保留位不为零')
    result = dict(zip(('node', 'stage', 'error', 'command', 'remote_status', 'expected_seq',
                       'received_seq', 'received_cmd', 'received_sub'), p[3:12]))
    result.update(received_len=received_len, flags=flags)
    result.update(zip(('rx_bytes', 'elapsed_ms', 'detail', 'last_hal_error'),
                      struct.unpack_from('<4I', p, 16)))
    return result


def ota_diagnostic_text(d):
    # 按实际失败阶段给检查项，不把所有IO_ERROR都归因RESET线。
    hint = ''
    if d['stage'] == 3 and d['error'] == 4:
        hint = ('\n握手未收到有效回复：核对目标供电、串口和公共地、F407 PC0→103-1 RESET'
                '（103-2为PC1），以及配套Bootloader。仅接PPS/串口不能进入远端升级。')
    elif d['stage'] == 3 and d['error'] == 6 and d['remote_status'] == 3:
        hint = ('\nBootloader已回复但存储未就绪：核对3.3V W25Q32（JEDEC EF4016）、SPI接线'
                '及元数据读取；当前版本未适配其他JEDEC型号。此状态不等于已经测出Flash型号错误。')
    elif d['stage'] in (4, 5, 6) and d['error'] == 6:
        hint = '\n握手已通过；检查远端Flash擦写/读回、供电和对应失败阶段，不先归因RESET线。'
    return (f"设备最近OTA诊断：103-{d['node']}；阶段={OTA_STAGES[d['stage']]}；"
            f"错误={OTA_ERRORS[d['error']]}（{d['error']}）；命令=0x{d['command']:02X}；"
            f"已收{d['rx_bytes']}字节；耗时{d['elapsed_ms']}ms。\n"
            f"远端状态=0x{d['remote_status']:02X}；SEQ期望/收到={d['expected_seq']}/{d['received_seq']}；"
            f"回包CMD/sub=0x{d['received_cmd']:02X}/0x{d['received_sub']:02X}；"
            f"回包长度={d['received_len']}；detail=0x{d['detail']:08X}；HAL=0x{d['last_hal_error']:08X}。" + hint)


def read_image(path, expected=None, bundled=False):
    """先校验普通文件/大小，再读内容；空路径不再变成目录读权限错误。"""
    if not str(path).strip():
        raise ValueError('先选择固件，或点击“使用项目自带固件”。')
    path = Path(path)
    if not path.is_file():
        raise ValueError('请选择存在的 OTA.bin 文件，不是文件夹。')
    if path.suffix.lower() != '.bin' or not 24 <= path.stat().st_size <= 0x20000:
        raise ValueError('请选择发布目录中的 OTA.bin；HEX/BOOT/完整首烧文件不用于这里。')
    try:
        image = path.read_bytes()
    except OSError as exc:
        raise ValueError('固件文件读取失败，请重新选择：' + str(exc)) from exc
    if not 24 <= len(image) <= 0x20000:
        raise ValueError('固件在读取期间发生变化，请重新选择。')
    _, target, _, version = struct.unpack_from('<4I', image, len(image)-16)
    validate_image(image, target, version)
    if expected is not None and target != expected:
        raise ValueError('固件目标与所选设备不一致，请重新选择设备或固件。')
    if bundled:
        entry = json.loads((path.parent / 'SHA256.json').read_text(encoding='utf-8'))[path.name]
        if entry['size'] != len(image) or entry['sha256'] != hashlib.sha256(image).hexdigest():
            raise ValueError('项目固件与发布清单不一致，请先修复发布文件。')
    return dict(path=str(path), image=image, target=target, version=version)


class UpgradeFlow:
    """ACK驱动的准备流程：新状态→停止→维护→再取状态→原分块暂存。"""
    def __init__(self, session, notify, clear_motion=lambda: None):
        self.session, self.notify, self.clear_motion = session, notify, clear_motion
        self.generation = 0
        self.phase = 'idle'
        self.package = None
        self.stage_generation = None
        self.owns_transition = False
        self.failure = None

    def release_transition(self):
        if self.owns_transition:
            self.session.transition = False
            self.owns_transition = False

    def own_ready(self):
        # 仅当前向导拥有准备锁时临时执行原freshness/capability检查。
        # 全部在Tk线程内完成；其他模式切换/运动入口仍受transition保护。
        self.session.transition = False
        try: return self.session.ready()
        finally: self.session.transition = True

    @property
    def busy(self):
        return self.phase in ('prepare', 'upload', 'activate')

    def show(self, phase, message):
        self.phase = phase
        self.notify(phase, message)

    def begin(self, package):
        if self.busy or self.session.stage is not None or self.session.transition:
            raise ValueError('已有升级或模式切换正在进行，请先等待或取消。')
        validate_image(package['image'], package['target'], package['version'])
        self.generation += 1
        gen = self.generation
        self.package = package
        self.stage_generation = None
        self.failure = None
        self.owns_transition = True
        self.session.transition = True
        self.show('prepare', '1/4 正在读取设备状态…')

        def step(fn):
            def callback(payload, error):
                if gen != self.generation or self.phase != 'prepare': return
                if error:
                    self.fail(error); return
                try: fn(payload)
                except (ValueError, RuntimeError, OSError) as exc: self.fail(str(exc))
            return callback

        def checked(_):
            status = self.own_ready()
            if status['fatal']:
                raise ValueError('设备报告故障，请先排查；本次尚未暂存固件。')
            self.clear_motion()
            self.session.halt('固件升级已撤销运动控制')
            self.show('prepare', '2/4 正在停止设备并准备维护模式…')
            self.session.request(b'\x03', step(stopped), timeout=2)

        def stopped(_):
            self.session.transition = True
            self.session.request(b'\x02\x02', step(mode_ack), timeout=2)

        def mode_ack(_):
            # 模式ACK不冒充新状态；收到维护模式的状态回复后才开始擦除/上传。
            self.session.request(b'\x01', step(prepared), timeout=2)

        def prepared(_):
            self.release_transition()
            status = self.session.ready(2)
            if status['fatal'] or status['lease']:
                raise ValueError('设备尚未停止或存在故障，本次升级已停止。')
            self.start_stage(package)

        try: self.session.request(b'\x01', step(checked), timeout=2)
        except (ValueError, RuntimeError) as exc: self.fail(str(exc))

    def start_stage(self, package):
        self.show('upload', '3/4 正在进入目标升级程序并准备候选区…')
        self.stage_generation = self.session.stage_generation + 1
        self.session.begin_stage(package['image'], package['target'], package['version'])

    def fail(self, error):
        self.release_transition()
        target = self.package['target'] if self.package else 0
        recorded = getattr(self.session, 'stage_failure', None)
        failure = dict(error=str(error), target=target, phase=self.phase,
                       command=None, offset=None, confirmed=None)
        if (isinstance(recorded, dict) and recorded['generation'] == self.stage_generation and
                recorded['target'] == target):
            failure.update(recorded)
        self.failure = failure
        base = '升级已停止，未激活新固件。\n详细原因：' + str(error)
        self.show('error', base)
        if target and failure['command'] is not None and 'IO_ERROR' in str(error):
            self.read_failure_diagnostics(failure, base)

    def read_failure_diagnostics(self, failure, base):
        generation = self.generation
        connection = getattr(self.session, 'connection_generation', 0)
        failure['connection_generation'] = connection

        def received(payload, error):
            # 失败后仅追加一条只读请求；旧代次/旧连接结果不能覆盖后续操作。
            if (self.generation != generation or self.phase != 'error' or self.failure is not failure or
                    getattr(self.session, 'connection_generation', 0) != connection): return
            if error:
                failure['diagnostic_error'] = str(error)
                return  # 老固件不支持46/查询失败时保留原始升级错误，不补发任何写入。
            try:
                d = decode_ota_diagnostics(payload)
            except (ValueError, TypeError, struct.error) as exc:
                failure['diagnostic_error'] = str(exc)
                return
            # PC的BEGIN(40)包含内部HELLO(01)，不能因子命令不同丢掉握手诊断。
            if failure['command'] == 0x40:
                matching = ((d['stage'] in (1, 2, 4) and d['command'] == 0x40) or
                            (d['stage'] == 3 and d['command'] == 1))
            else:
                matching = (d['command'] == failure['command'] and
                            d['stage'] == {0x41: 5, 0x42: 6}.get(failure['command']))
            if not d['flags'] & 1 or d['node'] != failure['target'] or not matching:
                failure['diagnostic_error'] = '设备没有与本次失败匹配的OTA失败快照'
                return
            failure['diagnostic'] = d
            self.show('error', base + '\n' + ota_diagnostic_text(d))
        try:
            self.session.request(b'\x46', received, timeout=2)
        except (ValueError, RuntimeError, OSError) as exc:
            failure['diagnostic_error'] = str(exc)

    def event(self, kind, value):
        if kind != 'stage' or self.phase != 'upload': return
        staged = self.session.stage
        if staged is not None:
            if staged['generation'] == self.stage_generation:
                self.notify('upload', '3/4 ' + str(value))
            return
        image = self.session.verified_image
        package = self.package
        if (image is not None and image['generation'] == self.stage_generation and
                image['target'] == package['target'] and image['version'] == package['version'] and
                image['image'] == package['image']):
            self.show('ready', '4/4 上传与校验完成。点击“确认安装并重启”完成更新。\nF103校验会话有效期较短，请及时确认；过期需重新上传。')
        else:
            self.fail(value)

    def cancel(self, release=True):
        active = self.phase in ('prepare', 'upload', 'ready') or (self.phase == 'error' and self.stage_generation is not None)
        self.generation += 1
        self.release_transition()
        self.show('idle', '已取消；不会自动继续上传或安装。本地解锁已撤销，设备状态请查看反馈。')
        if active:
            self.session.cancel_stage()
            if release:
                self.session.release_update()


class OneClickUpgrade(UpgradeFlow):
    """一次明确确认涵盖上传、CRC和安装；不是看到任意校验结果就自动激活。"""
    def __init__(self, *args, baseline_refresher=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.baseline_refresher = baseline_refresher
        self.install_authorization = None
        self.install_baseline = None
        self.wait_started = None
        self.activation_acknowledged = False
        self.usb_reconnect_deadline = None

    @property
    def awaiting_install(self):
        return self.phase in ('submitted', 'unknown')

    @property
    def transferring(self):
        return self.phase in ('prepare', 'upload', 'activate')

    @property
    def busy(self):
        # 接受0x43只是开始安装；结果未知也必须保留本进程的单事务锁。
        return self.transferring or self.awaiting_install

    def begin(self, package):
        raise ValueError('本流程需要先确认文件、目标及安装重启，再开始烧录。')

    def begin_confirmed(self, package):
        if self.busy or self.session.stage is not None or self.session.transition:
            raise ValueError('已有烧录或模式切换正在进行，请等待结果。')
        self.wait_started = None
        self.activation_acknowledged = False
        self.usb_reconnect_deadline = None
        self.install_baseline = None
        package = dict(package, image=bytes(package['image']))
        validate_image(package['image'], package['target'], package['version'])
        self.install_authorization = (self.generation+1, package['target'], package['version'], package['image'])
        try: super().begin(package)
        except Exception:
            self.install_authorization = None
            raise

    def fail(self, error):
        self.install_authorization = None
        super().fail(error)

    def cancel(self, release=True):
        self.install_authorization = None
        if self.awaiting_install:
            self.show(self.phase, '安装结果尚未核验；停止或断开不会解除烧录等待，请读取设备状态。')
            return
        super().cancel(release)

    def start_stage(self, package):
        # 用户已确认本次烧录，自动释放上次遗留候选会话，不再要求找“取消/释放”按钮。
        generation = self.generation
        self.owns_transition = True
        self.session.transition = True
        self.show('prepare', '正在释放旧升级会话并重新核对维护状态…')

        def current():
            return self.generation == generation and self.phase == 'prepare' and self.install_authorization is not None

        def baselined(info, error):
            if not current(): return
            if error: self.fail(error); return
            try:
                status = self.own_ready()
                if status['mode'] != 2 or status['fatal'] or status['lease']:
                    raise ValueError('读取启动身份后设备状态已变化。')
                if not info or not info.get('boot'):
                    raise ValueError('未读到有效的主控启动身份。')
                if package['target'] == 1 and not info.get('imu_valid'):
                    raise ValueError('103-1信息无效或协议不兼容，未开始暂存。')
                # 在进入节点Bootloader前绑定本次独立查询，绝不沿用选文件时的6秒缓存。
                self.install_baseline = dict(info)
                self.release_transition()
                super(OneClickUpgrade, self).start_stage(package)
            except (ValueError, RuntimeError, OSError) as exc: self.fail(str(exc))

        def refreshed(_, error):
            if not current(): return
            if error: self.fail(error); return
            try:
                status = self.own_ready()
                if status['mode'] != 2 or status['fatal'] or status['lease']:
                    raise ValueError('设备未停止或存在故障。')
                if self.baseline_refresher is None:
                    raise ValueError('尚未配置安装前启动身份查询，未开始暂存。')
                self.show('prepare', '正在独立读取安装前启动身份，不使用旧版本缓存…')
                self.baseline_refresher(baselined)
            except (ValueError, RuntimeError, OSError) as exc: self.fail(str(exc))

        def released(_, error):
            if not current(): return
            if error: self.fail(error); return
            self.session.cancel_stage()
            try: self.session.request(b'\1', refreshed, timeout=2)
            except (ValueError, RuntimeError) as exc: self.fail(str(exc))
        try: self.session.request(b'\x44', released, timeout=8)
        except (ValueError, RuntimeError) as exc: self.fail(str(exc))

    def show(self, phase, message):
        if phase == 'ready': message = '上传校验通过，正在准备安装…'
        if phase in ('submitted', 'unknown') and self.wait_started is None:
            self.wait_started = time.perf_counter()
        super().show(phase, message)

    def event(self, kind, value):
        if kind == 'halt' and '连接已断开' in str(value):
            if self.awaiting_install:
                self.show('unknown', '连接断开；安装结果仍待核验，重连只读查询，不重复烧录。')
            elif self.phase == 'activate':
                self.generation += 1
                self.install_authorization = None
                self.show('unknown', '连接已断开，安装结果待核验；重连后点击“读取已烧录固件”，不自动重试。')
            elif self.busy or self.phase == 'ready':
                self.cancel(release=False)
                self.show('idle', '连接已断开，烧录流程已停止；已提交的Flash操作仍可能完成，重连后读取设备。')
            return
        if kind != 'stage': return
        if self.phase == 'activate':
            self.install_authorization = None
            if str(value).startswith('已接受激活'):
                self.activation_acknowledged = True
                self.stage_generation = None
                self.show('submitted', '安装请求已接受，等待设备重启并自动刷新版本供核验；F407可能需要重连USB。此回执不是烧录验收。')
            else:
                self.show('unknown', '安装结果待核验：'+str(value)+'；不自动重试，请读取设备状态。')
            return
        super().event(kind, value)
        if self.phase != 'ready': return
        package = self.package
        expected = (self.generation, package['target'], package['version'], package['image'])
        if self.install_authorization != expected:
            self.fail('没有匹配本次文件与代次的安装确认。')
            return
        self.show('activate', '校验通过，正在读取新状态并安装固件…')
        generation = self.generation

        def checked(_, error):
            if (self.generation != generation or self.phase != 'activate' or
                    self.install_authorization != expected): return
            if error:
                self.fail(error); return
            try:
                status = self.session.ready(2)
                if status['fatal'] or status['lease']:
                    raise ValueError('设备未停止或存在故障，未提交安装。')
                candidate = self.session.verified_image
                if (candidate is None or candidate['generation'] != self.stage_generation or
                        candidate['target'] != package['target'] or candidate['version'] != package['version'] or
                        candidate['image'] != package['image']):
                    raise ValueError('候选已更换或取消，本次安装确认不再适用。')
                # 再比较授权对应候选，避免等待新状态时共享verified_image被另一包替换。
                # 原activate仍检查本次候选、目标后端、大小与能力，不跳过0x30复核。
                self.session.activate()
            except (ValueError, RuntimeError, OSError) as exc: self.fail(str(exc))
        try: self.session.request(b'\1', checked, timeout=2)
        except (ValueError, RuntimeError) as exc: self.fail(str(exc))


class FirmwareController:
    """全应用只有一份烧录事务；首页页签和原Flash页只是同一控制器的视图。"""
    def __init__(self, vehicle):
        import weakref
        self.vehicle = vehicle
        self.views = weakref.WeakSet()
        self.info = tk.StringVar(value='')
        self.progress = tk.StringVar(value='连接后自动读取版本；也可以点击“读取已烧录固件”刷新。')
        self.read_generation = None
        self.read_deadline = 0
        self.boot_status = None
        self.next_boot_query = 0
        self.baseline_request = None
        self.flow = OneClickUpgrade(vehicle.session, self.render, self.clear_motion,
                                    baseline_refresher=self.refresh_install_baseline)

    def clear_motion(self):
        self.vehicle.clear_legacy_motion()
        self.vehicle.unlocked.set(False)
        self.vehicle.app.motor_armed.set(False)

    def render(self, phase, text):
        self.progress.set(text)
        for view in tuple(self.views):
            if view.winfo_exists(): view.set_busy(self.flow.busy)

    def connected(self):
        return bool(self.vehicle.app.ser and self.vehicle.app.ser.is_open)

    def read(self):
        if self.flow.transferring: return
        if not self.connected():
            self.progress.set('请先选择串口并连接设备，再读取已烧录固件的版本。'); return
        self.vehicle.versions.reset(connected=True)
        self.vehicle.version_text.set(self.vehicle.versions.text())
        self.read_generation = self.vehicle.versions.generation
        self.read_deadline = time.perf_counter()+3
        self.progress.set('正在读取三块控制板的应用版本和构建号…')
        try:
            self.vehicle.online = True
            subs=(1,) if getattr(self.vehicle.app.ser,'_car_wifi',False) else (1,0x24,0x27)
            for sub in subs:
                if not self.vehicle.session.has(sub): self.vehicle.session.request(bytes([sub]))
        except (ValueError, RuntimeError) as exc: self.progress.set('读取请求未提交：'+str(exc))

    def burn(self):
        if getattr(self.vehicle.app.ser,'_car_wifi',False):
            self.progress.set('无线不开放固件烧录；PB0悬空并重启F407，改用USB连接。');return
        if self.flow.busy: return
        if not self.connected():
            self.progress.set('请先连接F407，再选择需要烧录的OTA.bin。'); return
        path = filedialog.askopenfilename(parent=self.vehicle.app, initialdir=RELEASE,
                                         title='选择要烧录的固件（自动识别设备与版本）',
                                         filetypes=[('应用升级固件', '*.bin')])
        if not path: return
        try:
            file = Path(path)
            bundled = file.resolve().parent == RELEASE.resolve() and file.name in PACKAGES
            package = read_image(path, bundled=bundled)
        except (ValueError, OSError, KeyError) as exc:
            self.progress.set(str(exc)); return
        self.info.set(f"所选文件：{file.name}\n目标：{TARGETS[package['target']]}　待安装包版本：{package['version']}")
        if not messagebox.askyesno('确认烧录固件',
                f"设备：{TARGETS[package['target']]}\n固件：{file.name}\n待安装包版本：{package['version']}\n\n"
                '确认后自动停止设备、进入维护、上传校验、安装并重启；不会自动恢复运动。继续？',
                parent=self.vehicle.app):
            self.progress.set('已取消，未提交烧录命令。'); return
        self.read_generation = None
        self.boot_status = None
        try: self.flow.begin_confirmed(package)
        except (ValueError, RuntimeError, OSError) as exc: self.progress.set(str(exc))

    def event(self, kind, value):
        self.flow.event(kind, value)
        if kind == 'halt' and '连接已断开' in str(value): self.read_generation = None

    def refresh_install_baseline(self, callback):
        if not self.connected():
            callback(None, '连接已断开，未查询安装前身份。'); return
        versions = self.vehicle.versions
        # 切换查询代次并忘记旧pending；后台已发送或缓存的回复不能满足本次准备流程。
        versions.reset(connected=True)
        started = time.perf_counter()
        self.baseline_request = (self.flow, self.flow.generation, versions.generation,
                                 started, started+1.25, callback)
        versions.tick(True, paused=False)  # 只读CMD21/01，准备期间明确执行一次。
        self.vehicle.version_text.set(versions.text())

    def service_baseline(self):
        request = self.baseline_request
        if request is None: return
        flow, generation, query_generation, started, deadline, callback = request
        if self.flow is not flow or flow.generation != generation or flow.phase != 'prepare':
            self.baseline_request = None; return
        versions = self.vehicle.versions
        now = time.perf_counter()
        if versions.generation != query_generation:
            self.baseline_request = None
            callback(None, '启动身份查询已被新连接或刷新替代。'); return
        info = versions.info
        if (info is not None and started <= info['at'] <= now and now-info['at'] <= .25):
            self.baseline_request = None
            callback(dict(info), None)
        elif now > deadline or versions.pending is None:
            self.baseline_request = None
            callback(None, '安装前启动身份查询超时或回复无效，未开始暂存。')

    def read_boot_state(self):
        if self.flow.transferring: return
        if not self.connected():
            self.progress.set('请先连接设备再读取F407启动状态。'); return
        session, flow = self.vehicle.session, self.flow
        if session.has(0x45): return
        connection, generation = session.connection_generation, flow.generation
        queried_at = time.perf_counter()
        info = self.vehicle.versions.info
        identity_boot = info.get('boot') if info and 0 <= queried_at-info['at'] <= 6 else None
        def received(payload, error):
            # 元数据只能证明本连接/本次向导/查询时主控的状态，旧回调不能污染重连核验。
            if (not self.connected() or session.connection_generation != connection or
                    self.flow is not flow or flow.generation != generation): return
            if error:
                self.vehicle.flash_text.set('启动状态读取失败：'+str(error)); return
            values = struct.unpack_from('<7I', payload, 2)
            self.boot_status = dict(at=time.perf_counter(), queried_at=queried_at,
                                    connection=connection, flow_generation=generation, identity_boot=identity_boot,
                                    state=values[0], current=values[1], pending=values[2], size=values[5], crc=values[6])
        session.request(b'\x45', received)

    def resolve_wait(self):
        if not self.flow.awaiting_install: return
        if messagebox.askyesno('人工解除烧录等待',
                '仅在已经人工核验设备安装结果后继续。此操作只解除本地等待，既不证明安装成功，也不重发升级或恢复运动。确认？',
                parent=self.vehicle.app):
            self.flow.generation += 1
            self.flow.show('idle', '已人工解除本次等待；安装结果由操作者核验，未自动判定成功。')

    def verify_install(self):
        flow = self.flow
        if not flow.awaiting_install or not flow.package or flow.wait_started is None: return
        info = self.vehicle.versions.info
        baseline = flow.install_baseline or {}
        now = time.perf_counter()
        if (not self.connected() or info is None or not flow.wait_started <= info['at'] <= now or
                now-info['at'] > 6): return
        target, version = flow.package['target'], flow.package['version']
        if target == 1:
            # 节点回滚旧镜像也会生成新boot；同构建号不能证明新字节已安装。
            # 在协议未提供IMU当前size/CRC前，同版本重装保持等待，绝不自动成功。
            distinct = (baseline.get('imu_build', 0) > 0 and baseline['imu_build'] != version)
            valid = (distinct and info['imu_valid'] and baseline.get('imu_boot', 0) and info['imu_boot'] and
                     info['imu_boot'] != baseline['imu_boot'] and info['imu_build'] == version)
            if (not distinct and flow.phase != 'unknown'):
                flow.show('unknown', '103-1安装前后构建号相同或基线构建号缺失；新启动身份不能排除回退旧镜像。保持等待，请独立核验镜像，未判定成功。')
        elif target == 0:
            boot, session = self.boot_status, self.vehicle.session
            status = session.status
            # 断电可能清除BKP计数，启动标识不是永不重复的安装凭证。
            # 改为独立只读核验当前已确认镜像：兼容信息+新鲜停止状态+同连接/身份元数据+精确size/CRC。
            # 这只恢复已核验当前镜像后的操作权限，不重放安装、不宣称观察到了新启动。
            reason = None
            if info.get('f407_compatible') is not True or not baseline.get('boot'):
                reason = '主控协议或安装前身份未确认'
            elif info['build'] != version:
                reason = '当前运行构建号与目标不同'
            elif (not status or not 0 <= session.clock()-session.status_at <= 1.5 or
                  status.get('build') != version or status.get('fatal') or status.get('lease')):
                reason = '等待新鲜、无故障且无运动租约的主控状态'
            elif (boot is None or not flow.wait_started <= boot['at'] <= now or now-boot['at'] > 3 or
                  not flow.wait_started <= boot.get('queried_at', -1) <= boot['at'] or
                  boot.get('connection') != session.connection_generation or
                  boot.get('flow_generation') != flow.generation or boot.get('identity_boot') != info['boot']):
                reason = '等待本连接、本次向导和当前启动身份的启动元数据'
            elif boot['state'] != 0:
                reason = '启动镜像尚未确认稳定'
            elif boot['current'] != version or boot['pending'] not in (0, version):
                reason = '启动元数据版本与目标不同'
            elif boot.get('size') != len(flow.package['image']) or boot.get('crc') != binascii.crc32(flow.package['image']):
                reason = '已确认镜像的长度/CRC与所选文件不同'
            valid = reason is None
            if reason:
                message = '安装结果待核验：'+reason+'；只读检查，不重复烧录。'
                if self.progress.get() != message: self.render(flow.phase, message)
        else:
            # 103-2旧诊断版本不绑定boot_id；不能拿网关旧缓存自动确认安装。
            valid = False
        if valid:
            if target == 0:
                identity = ('启动标识未变化，不据此判定本次重启；' if info['boot'] == baseline['boot'] else '已观察到启动标识变化；')
                flow.show('complete', '已核验F407当前运行构建号、稳定启动元数据及所选镜像长度/CRC；'+identity+
                          '已解除本地烧录等待，未恢复运动。不是Flash全字节读回验收。')
            else:
                flow.show('complete', '已核验设备的新启动身份和目标构建号；不是Flash全字节读回验收，未恢复运动。')

    def application_error(self, reason, activation_unsent=False):
        """Invalidate callbacks before rendering; keep submitted installation unknown."""
        flow = self.flow
        uncertain = flow.awaiting_install or flow.phase == 'activate' and not activation_unsent
        active = flow.busy or flow.phase == 'ready'
        flow.generation += 1; flow.install_authorization = None
        flow.owns_transition = False; self.vehicle.session.transition = False
        self.baseline_request = None; self.read_generation = None
        if active:
            flow.phase = 'unknown' if uncertain else 'error'
            if uncertain and flow.wait_started is None: flow.wait_started = time.perf_counter()
            return (flow.phase, '应用异常，安装结果仍待核验；仅允许只读查询，不重试烧录。' if uncertain else
                    '应用异常，已停止后续烧录步骤；已提交Flash操作仍可能完成：'+reason)

    def interrupt(self):
        """顶部STOP也撤销尚未提交的安装；已发0x43时只标结果未知，绝不假称回退。"""
        if self.flow.awaiting_install:
            self.flow.cancel(release=False)
        elif self.flow.phase == 'activate':
            self.flow.generation += 1
            self.flow.install_authorization = None
            self.vehicle.session.cancel_stage()
            self.flow.show('unknown', '已停止后续烧录步骤；若安装请求已发出，结果待读取设备核验。')
        elif self.flow.busy or self.flow.phase == 'ready':
            self.flow.cancel(release=False)

    def tick(self):
        self.service_baseline()
        self.verify_install()
        if (self.flow.awaiting_install and self.flow.package and self.flow.package['target'] == 0 and
                self.connected() and time.perf_counter() >= self.next_boot_query):
            self.next_boot_query = time.perf_counter()+2
            try: self.read_boot_state()
            except (ValueError, RuntimeError, OSError) as exc:
                self.vehicle.flash_text.set('启动状态等待重试：'+str(exc))
        if (self.read_generation is not None and self.read_generation == self.vehicle.versions.generation and
                self.vehicle.versions.info is not None):
            self.read_generation = None
            self.progress.set('已读取版本；安装核验尚未通过，保持烧录等待，请查看各设备行。' if self.flow.awaiting_install else
                              '已读取设备报告；离线或待核验项以各设备行的说明为准。')
        elif self.read_generation is not None and time.perf_counter() >= self.read_deadline:
            self.read_generation = None
            self.progress.set('本次尚未读到有效版本，请检查连接与设备状态；后台仍会低速重新读取。')


class FirmwarePanel(ttk.Frame):
    """日常固件页只保留读取与烧录两个按钮，没有路径/版本输入或手动暂存/激活。"""
    def __init__(self, vehicle, parent):
        super().__init__(parent)
        self.controller = vehicle.firmware
        self.pack(fill='both', expand=True, padx=16, pady=12)
        ttk.Label(self, text='固件', font=('Microsoft YaHei UI', 18, 'bold')).pack(anchor='w', pady=(0, 16))
        actions = ttk.Frame(self); actions.pack(fill='x', pady=(0, 20))
        self.read_button = ttk.Button(actions, text='读取已烧录固件', command=self.controller.read)
        self.read_button.pack(side='left', padx=(0, 16), ipady=8)
        self.burn_button = ttk.Button(actions, text='烧录固件', command=self.controller.burn)
        self.burn_button.pack(side='left', ipady=8)
        ttk.Label(self, textvariable=vehicle.version_text, justify='left', wraplength=850).pack(anchor='w', pady=8)
        ttk.Label(self, textvariable=self.controller.info, justify='left', wraplength=850).pack(anchor='w', pady=8)
        ttk.Label(self, textvariable=self.controller.progress, justify='left', wraplength=850).pack(anchor='w', pady=12)
        ttk.Label(self, text='读取：显示三块控制板的应用版本/构建号，不导出固件二进制。\n'
                  '烧录：选OTA.bin并确认一次，后续步骤自动完成；首次安装/更换Bootloader仍用ST-Link。',
                  justify='left', wraplength=850).pack(anchor='w', pady=12)
        self.controller.views.add(self)
        self.set_busy(self.controller.flow.busy)

    def set_busy(self, busy):
        from ui_updates import set_state
        set_state(self.read_button, 'disabled' if self.controller.flow.transferring else 'normal')
        set_state(self.burn_button, 'disabled' if busy or getattr(self.controller.vehicle.app.ser,'_car_wifi',False) else 'normal')
