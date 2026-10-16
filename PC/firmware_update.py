"""简洁升级入口；复用原会话，不另开串口，不绕过目标/版本/确认门禁。"""
import hashlib
import json
import struct
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from vehicle_protocol import validate_image

TARGETS = ('F407 主控', '103-1 惯导模块', '103-2 机械臂模块')
PACKAGES = ('F407_OTA.bin', 'F103_IMU_OTA.bin', 'F103_ARM_OTA.bin')
RELEASE = Path(__file__).resolve().parents[1] / 'F407Project' / 'Bootloader' / 'release'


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
        hint = ''
        if 'IO_ERROR' in str(error) and target:
            pin = 'PC0' if target == 1 else 'PC1'
            hint = f'\n检查 F407 {pin} → {TARGETS[target]} RESET、公共地及 W25Q32。'
        self.show('error', '升级已停止，未激活新固件。' + hint + '\n详细原因：' + str(error))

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
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.install_authorization = None

    def begin(self, package):
        raise ValueError('本流程需要先确认文件、目标及安装重启，再开始烧录。')

    def begin_confirmed(self, package):
        if self.busy or self.session.stage is not None or self.session.transition:
            raise ValueError('已有烧录或模式切换正在进行，请等待结果。')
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
        super().cancel(release)

    def start_stage(self, package):
        # 用户已确认本次烧录，自动释放上次遗留候选会话，不再要求找“取消/释放”按钮。
        generation = self.generation
        self.owns_transition = True
        self.session.transition = True
        self.show('prepare', '正在释放旧升级会话并重新核对维护状态…')

        def current():
            return self.generation == generation and self.phase == 'prepare' and self.install_authorization is not None

        def refreshed(_, error):
            if not current(): return
            if error: self.fail(error); return
            self.release_transition()
            try:
                status = self.session.ready(2)
                if status['fatal'] or status['lease']: raise ValueError('设备未停止或存在故障。')
                super(OneClickUpgrade, self).start_stage(package)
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
        super().show(phase, message)

    def event(self, kind, value):
        if kind == 'halt' and '连接已断开' in str(value):
            if self.phase == 'activate':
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
        self.flow = OneClickUpgrade(vehicle.session, self.render, self.clear_motion)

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
        if self.flow.busy: return
        if not self.connected():
            self.progress.set('请先选择串口并连接设备，再读取已烧录固件的版本。'); return
        self.vehicle.versions.reset(connected=True)
        self.vehicle.version_text.set(self.vehicle.versions.text())
        self.read_generation = self.vehicle.versions.generation
        self.read_deadline = time.perf_counter()+3
        self.progress.set('正在读取三块控制板的应用版本和构建号…')
        try:
            self.vehicle.online = True
            for sub in (1, 0x24, 0x27):
                if not self.vehicle.session.has(sub): self.vehicle.session.request(bytes([sub]))
        except (ValueError, RuntimeError) as exc: self.progress.set('读取请求未提交：'+str(exc))

    def burn(self):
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
        try: self.flow.begin_confirmed(package)
        except (ValueError, RuntimeError, OSError) as exc: self.progress.set(str(exc))

    def event(self, kind, value):
        self.flow.event(kind, value)
        if kind == 'halt' and '连接已断开' in str(value): self.read_generation = None

    def interrupt(self):
        """顶部STOP也撤销尚未提交的安装；已发0x43时只标结果未知，绝不假称回退。"""
        if self.flow.phase == 'activate':
            self.flow.generation += 1
            self.flow.install_authorization = None
            self.vehicle.session.cancel_stage()
            self.flow.show('unknown', '已停止后续烧录步骤；若安装请求已发出，结果待读取设备核验。')
        elif self.flow.busy or self.flow.phase == 'ready':
            self.flow.cancel(release=False)

    def tick(self):
        if (self.read_generation is not None and self.read_generation == self.vehicle.versions.generation and
                self.vehicle.versions.info is not None and not self.flow.busy):
            self.read_generation = None
            self.progress.set('已读取设备报告；离线或待核验项以各设备行的说明为准。')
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
        for button in (self.read_button, self.burn_button):
            button.configure(state='disabled' if busy else 'normal')
