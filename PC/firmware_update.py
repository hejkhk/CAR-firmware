"""简洁升级入口；复用原会话，不另开串口，不绕过目标/版本/确认门禁。"""
import hashlib
import json
import struct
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
            self.show('upload', '3/4 正在进入目标升级程序并准备候选区…')
            self.stage_generation = self.session.stage_generation + 1
            self.session.begin_stage(package['image'], package['target'], package['version'])

        try: self.session.request(b'\x01', step(checked), timeout=2)
        except (ValueError, RuntimeError) as exc: self.fail(str(exc))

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


class FirmwareUpdateDialog(tk.Toplevel):
    def __init__(self, vehicle):
        super().__init__(vehicle.app)
        self.vehicle = vehicle
        self.title('固件升级'); self.geometry('700x550'); self.minsize(620, 520)
        self.target = tk.StringVar(value=TARGETS[1])
        self.package = None
        self.info = tk.StringVar(value='')
        self.progress = tk.StringVar(value='先选设备，再上传；版本由固件自动识别。')
        self.flow = UpgradeFlow(vehicle.session, self.render, self.clear_motion)
        ttk.Label(self, text='固件升级', font=('Microsoft YaHei UI', 18, 'bold')).pack(anchor='w', padx=20, pady=12)
        row = ttk.Frame(self); row.pack(fill='x', padx=20)
        ttk.Label(row, text='更新设备：').pack(side='left')
        self.selector = ttk.Combobox(row, textvariable=self.target, values=TARGETS, state='readonly', width=24)
        self.selector.pack(side='left'); self.selector.bind('<<ComboboxSelected>>', lambda _: self.load_default())
        self.default_button = ttk.Button(row, text='使用项目自带固件', command=self.load_default)
        self.default_button.pack(side='left', padx=8)
        self.browse_button = ttk.Button(row, text='选择其他固件', command=self.choose)
        self.browse_button.pack(side='left')
        ttk.Label(self, textvariable=vehicle.version_text, wraplength=650, justify='left').pack(fill='x', padx=20, pady=(10, 0))
        ttk.Label(self, textvariable=self.info, wraplength=650, justify='left').pack(fill='x', padx=20, pady=14)
        self.upload_button = ttk.Button(self, text='① 上传并校验', command=self.upload)
        self.upload_button.pack(anchor='w', padx=20, pady=6)
        self.install_button = ttk.Button(self, text='② 确认安装并重启', command=self.install, state='disabled')
        self.install_button.pack(anchor='w', padx=20, pady=6)
        ttk.Label(self, textvariable=self.progress, wraplength=650, justify='left').pack(fill='x', padx=20, pady=10)
        ttk.Button(self, text='取消升级', command=self.cancel).pack(anchor='w', padx=20)
        ttk.Label(self, text='自动停止设备、切换维护模式；不会自动恢复运动。\n首次安装或更换Bootloader仍使用ST-Link，不是此处的应用升级。', wraplength=650).pack(anchor='w', padx=20, pady=10)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.load_default()

    def clear_motion(self):
        self.vehicle.clear_legacy_motion()
        self.vehicle.unlocked.set(False); self.vehicle.app.motor_armed.set(False)

    def render(self, phase, text):
        self.progress.set(text)
        busy = self.flow.busy
        self.selector.configure(state='disabled' if busy or phase == 'ready' else 'readonly')
        for button in (self.default_button, self.browse_button, self.upload_button):
            button.configure(state='disabled' if busy or phase == 'ready' else 'normal')
        self.install_button.configure(state='normal' if phase == 'ready' else 'disabled')

    def load(self, path, expected=None, bundled=False):
        self.package = None
        try:
            package = read_image(path, expected, bundled)
            self.package = package; self.target.set(TARGETS[package['target']])
            self.info.set(f"固件：{Path(package['path']).name}\n设备：{TARGETS[package['target']]}　待安装包版本：{package['version']}　大小：{len(package['image'])} 字节")
            self.progress.set('已识别固件；无需手填版本。点击“上传并校验”。')
        except (ValueError, OSError, KeyError) as exc:
            self.info.set('尚无可用固件'); self.progress.set(str(exc))

    def load_default(self):
        target = TARGETS.index(self.target.get())
        self.load(RELEASE / PACKAGES[target], target, True)

    def choose(self):
        path = filedialog.askopenfilename(parent=self, initialdir=RELEASE, filetypes=[('OTA固件', '*.bin')])
        if path: self.load(path)

    def upload(self):
        if not self.package: self.progress.set('请先选择有效的OTA固件。'); return
        if not messagebox.askyesno('上传固件', f"上传至 {TARGETS[self.package['target']]}？\n设备将停止并进入维护模式。本步骤不安装新固件。", parent=self): return
        try: self.flow.begin(self.package)
        except (ValueError, RuntimeError) as exc: self.progress.set(str(exc))

    def install(self):
        if self.flow.phase != 'ready': return
        if not messagebox.askyesno('确认安装', '确认安装已校验固件并重启目标设备？不会自动恢复运动。', parent=self): return
        try:
            self.vehicle.session.ready(2)
            self.flow.show('activate', '正在再次核对候选状态并提交安装请求…')
            self.vehicle.session.activate()
        except (ValueError, RuntimeError) as exc: self.flow.fail(str(exc))

    def event(self, kind, value):
        if kind == 'halt' and '连接已断开' in str(value):
            if self.flow.phase == 'activate':
                self.flow.generation += 1
                self.flow.show('unknown', '连接已断开，安装结果待核验；重连后查询设备，不自动重试安装。')
            else:
                self.flow.cancel(release=False); self.progress.set('连接已断开；请重连并重新上传，不沿用旧校验结果。')
        elif kind == 'stage' and self.flow.phase == 'activate':
            self.progress.set(str(value))
            self.flow.show('done' if str(value).startswith('已接受激活') else 'error', str(value))
        else: self.flow.event(kind, value)

    def cancel(self):
        if self.flow.phase == 'activate':
            self.progress.set('安装请求已经提交，取消不代表硬件回退；请等待设备重启后核验。'); return
        try: self.flow.cancel()
        except (ValueError, RuntimeError) as exc: self.progress.set(str(exc))

    def close(self):
        if self.flow.phase in ('prepare', 'upload', 'ready'):
            if not messagebox.askyesno('关闭升级窗口', '关闭会取消尚未提交的上传，并释放候选会话。已提交的Flash操作仍会完成。', parent=self): return
            self.cancel()
        elif self.flow.phase == 'error' and self.flow.stage_generation is not None:
            self.cancel()  # 失败后仍释放可能保留的节点会话；不自动重试升级。
        elif self.flow.phase == 'activate':
            if not messagebox.askyesno('安装已确认', '已确认的安装可能仍会继续，关闭窗口不代表取消。确认关闭？', parent=self): return
        self.vehicle.upgrade_wizard = None
        self.destroy()
