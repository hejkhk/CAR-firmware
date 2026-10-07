import csv
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

try:
    import numpy as np
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    PLOT_AVAILABLE = True
except Exception:
    np = None
    Figure = None
    FigureCanvasTkAgg = None
    PLOT_AVAILABLE = False


class AccelCalibrationDialog(tk.Toplevel):
    """
    JY901B 加速度校准向导。

    重要：
    维特公开 IIC 协议只给出了 CALSW=0x01 的“自动加计校准”命令，
    没有提供“校准进度百分比”寄存器。因此这里的进度条是上位机计时，
    用来模仿官方上位机的交互体验，不代表传感器真实返回 20%、40% 等进度。
    """

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("JY901B 加速度校准")
        self.geometry("560x330")
        self.resizable(False, False)
        self.running = False
        self.started_at = 0.0

        box = ttk.LabelFrame(self, text="操作说明")
        box.pack(fill="x", padx=12, pady=10)
        ttk.Label(
            box,
            text=(
                "1. 将 JY901B 水平、静止放置，不要碰动。\n"
                "2. 点击“开始校准”。STM32 会先解锁 KEY，再写 CALSW=0x01。\n"
                "3. 计时结束后，上位机会自动发送“正常模式 + 保存参数”。\n\n"
                "注意：协议文档没有提供真实校准进度寄存器。下面的百分比只是上位机计时进度，"
                "不是传感器内部返回的进度。"
            ),
            wraplength=510,
            justify="left",
        ).pack(anchor="w", padx=10, pady=8)

        row = ttk.Frame(self)
        row.pack(fill="x", padx=18, pady=4)
        ttk.Label(row, text="上位机计时时长：").pack(side="left")
        self.duration_var = tk.StringVar(value="5.0")
        ttk.Entry(row, textvariable=self.duration_var, width=8).pack(side="left")
        ttk.Label(row, text="秒（可修改；不是厂家公布的固定校准时长）").pack(side="left", padx=6)

        self.status = tk.StringVar(value="等待开始")
        ttk.Label(self, textvariable=self.status, font=("Microsoft YaHei UI", 11)).pack(pady=(12, 5))

        self.progress = ttk.Progressbar(self, maximum=100, mode="determinate", length=500)
        self.progress.pack(padx=20, pady=5)
        self.percent = tk.StringVar(value="0 %")
        ttk.Label(self, textvariable=self.percent).pack()

        btn = ttk.Frame(self)
        btn.pack(fill="x", padx=18, pady=14)
        self.btn_start = ttk.Button(btn, text="开始校准", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_end = ttk.Button(btn, text="立即结束并保存", command=self.finish_now, state="disabled")
        self.btn_end.pack(side="left", padx=8)
        ttk.Button(btn, text="关闭", command=self.on_close).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def start(self):
        if self.running:
            return
        if not self.app.ser or not self.app.ser.is_open:
            messagebox.showwarning("提示", "请先打开F103的USB-TTL串口", parent=self)
            return
        try:
            duration = float(self.duration_var.get())
            if not 1.0 <= duration <= 60.0:
                raise ValueError("计时时长建议 1~60 秒")
        except Exception as exc:
            messagebox.showerror("参数错误", str(exc), parent=self)
            return

        self.app.jy_action(self.app.JY_ACT_ACC_CALI_START if hasattr(self.app, "JY_ACT_ACC_CALI_START") else 4, silent=True)
        self.running = True
        self.started_at = time.monotonic()
        self.progress["value"] = 0
        self.percent.set("0 %")
        self.status.set("正在进行校准计时……请保持传感器水平静止")
        self.btn_start.config(state="disabled")
        self.btn_end.config(state="normal")
        self.after(100, self._tick)

    def _tick(self):
        if not self.running:
            return
        try:
            duration = max(1.0, float(self.duration_var.get()))
        except Exception:
            duration = 5.0

        elapsed = time.monotonic() - self.started_at
        pct = min(100.0, elapsed / duration * 100.0)
        self.progress["value"] = pct
        self.percent.set(f"{pct:.0f} %")

        if pct >= 100.0:
            self.finish_now(auto=True)
        else:
            self.after(100, self._tick)

    def finish_now(self, auto=False):
        if not self.running and not auto:
            return
        self.running = False
        self.app.jy_action(self.app.JY_ACT_ACC_CALI_STOP if hasattr(self.app, "JY_ACT_ACC_CALI_STOP") else 5, silent=True)
        self.progress["value"] = 100
        self.percent.set("100 %")
        self.status.set("计时完成，已发送“结束校准 + 保存参数”")
        self.btn_start.config(state="normal")
        self.btn_end.config(state="disabled")

    def on_close(self):
        if self.running:
            if not messagebox.askyesno(
                "校准仍在进行",
                "当前仍处于加速度校准计时。关闭前是否先发送“结束校准并保存”？",
                parent=self,
            ):
                self.destroy()
                return
            self.finish_now()
        self.destroy()


class MagCalibrationWindow(tk.Toplevel):
    """
    JY901B 磁场校准可视化。

    公开 IIC 协议给出了 HX/HY/HZ、HX/Y/ZOFFSET、MAGRANGX/Y/Z 和
    CALSW=0x07/0x09，但没有公开“设备内部 3x3 误差矩阵”寄存器。
    因此：
    - “读取设备参数”读取的是公开寄存器中的零偏/范围；
    - “上位机拟合矩阵”是本程序根据采样点估算的软铁修正矩阵，仅用于观察/离线修正。
    """

    def __init__(self, app, mode="sphere"):
        super().__init__(app)
        self.app = app
        self.mode = mode
        self.title("JY901B 磁场校准 - " + ("球型拟合" if mode == "sphere" else "双平面"))
        self.geometry("1280x850")
        self.minsize(1100, 720)

        self.samples = []
        self.running = False
        self.fit_offset = None
        self.fit_matrix = None
        self.plot_counter = 0

        outer = ttk.Frame(self)
        outer.pack(fill="both", expand=True)

        left = ttk.Frame(outer)
        left.pack(side="left", fill="both", expand=True, padx=(8, 4), pady=8)
        right = ttk.Frame(outer, width=300)
        right.pack(side="right", fill="y", padx=(4, 8), pady=8)

        self._build_plot(left)
        self._build_controls(right)

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_plot(self, parent):
        if not PLOT_AVAILABLE:
            ttk.Label(
                parent,
                text=(
                    "缺少 numpy / matplotlib，无法显示磁场散点图。\n"
                    "请执行：pip install numpy matplotlib"
                ),
                font=("Microsoft YaHei UI", 12),
            ).pack(expand=True)
            self.fig = None
            return

        self.fig = Figure(figsize=(9.8, 7.6), dpi=100)

        if self.mode == "sphere":
            self.ax_xy = self.fig.add_subplot(221)
            self.ax_xz = self.fig.add_subplot(222)
            self.ax_yz = self.fig.add_subplot(223)
            self.ax_3d = self.fig.add_subplot(224, projection="3d")
        else:
            gs = self.fig.add_gridspec(2, 2)
            self.ax_xy = self.fig.add_subplot(gs[0, :])
            self.ax_xz = self.fig.add_subplot(gs[1, 0])
            self.ax_yz = self.fig.add_subplot(gs[1, 1])
            self.ax_3d = None

        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self._redraw()

    def _build_controls(self, parent):
        cur = ttk.LabelFrame(parent, text="当前磁场")
        cur.pack(fill="x", pady=4)
        self.cur_vars = {k: tk.StringVar(value="--") for k in ("x", "y", "z", "n")}
        for i, (k, label) in enumerate((("x", "X"), ("y", "Y"), ("z", "Z"), ("n", "样本数"))):
            ttk.Label(cur, text=label + "：").grid(row=i, column=0, sticky="e", padx=6, pady=3)
            ttk.Label(cur, textvariable=self.cur_vars[k], font=("Consolas", 10), width=16).grid(
                row=i, column=1, sticky="w", padx=6
            )

        rng = ttk.LabelFrame(parent, text="采样范围")
        rng.pack(fill="x", pady=4)
        self.range_var = tk.StringVar(value="X: --\nY: --\nZ: --")
        ttk.Label(rng, textvariable=self.range_var, justify="left", font=("Consolas", 9)).pack(
            anchor="w", padx=8, pady=6
        )

        dev = ttk.LabelFrame(parent, text="设备公开校准参数")
        dev.pack(fill="x", pady=4)
        self.dev_param_var = tk.StringVar(
            value="HX/Y/Z OFFSET: --\nMAGRANG X/Y/Z: --"
        )
        ttk.Label(dev, textvariable=self.dev_param_var, justify="left", font=("Consolas", 9)).pack(
            anchor="w", padx=8, pady=6
        )
        ttk.Button(dev, text="读取设备参数", command=self.read_device_params).pack(fill="x", padx=8, pady=(0, 6))

        fit = ttk.LabelFrame(parent, text="上位机拟合结果")
        fit.pack(fill="x", pady=4)
        self.fit_offset_var = tk.StringVar(value="零偏：--")
        self.fit_quality_var = tk.StringVar(value="拟合质量：--")
        ttk.Label(fit, textvariable=self.fit_offset_var, justify="left", font=("Consolas", 9)).pack(
            anchor="w", padx=8, pady=(6, 2)
        )
        ttk.Label(fit, textvariable=self.fit_quality_var, justify="left").pack(
            anchor="w", padx=8, pady=2
        )

        self.matrix_vars = [[tk.StringVar(value="--") for _ in range(3)] for _ in range(3)]
        grid = ttk.Frame(fit)
        grid.pack(padx=8, pady=5)
        for r in range(3):
            for c in range(3):
                ttk.Entry(
                    grid,
                    textvariable=self.matrix_vars[r][c],
                    width=11,
                    state="readonly",
                    font=("Consolas", 9),
                ).grid(row=r, column=c, padx=1, pady=1)

        ttk.Button(fit, text="计算当前拟合矩阵", command=self.fit_current).pack(fill="x", padx=8, pady=(2, 6))
        ttk.Button(
            fit,
            text="应用到F103 VQF并保存",
            command=self.apply_to_module,
        ).pack(fill="x", padx=8, pady=(0, 6))

        ops = ttk.LabelFrame(parent, text="校准操作")
        ops.pack(fill="x", pady=4)
        self.status_var = tk.StringVar(value="等待开始")
        ttk.Label(ops, textvariable=self.status_var, wraplength=270, justify="left").pack(
            anchor="w", padx=8, pady=6
        )
        self.btn_start = ttk.Button(ops, text="开始校准", command=self.start_calibration)
        self.btn_start.pack(fill="x", padx=8, pady=3)
        self.btn_end = ttk.Button(ops, text="结束校准并保存", command=self.end_calibration, state="disabled")
        self.btn_end.pack(fill="x", padx=8, pady=3)
        ttk.Button(ops, text="清空采样点", command=self.clear_samples).pack(fill="x", padx=8, pady=3)
        ttk.Button(ops, text="导出采样 CSV", command=self.export_csv).pack(fill="x", padx=8, pady=3)

        note = ttk.LabelFrame(parent, text="说明")
        note.pack(fill="x", pady=4)
        if self.mode == "sphere":
            guide = (
                "球型拟合：校准期间尽量让传感器绕 X/Y/Z 三轴充分转动，"
                "XY/XZ/YZ 三个投影应逐渐形成接近圆形的覆盖，3D 点云应接近球/椭球壳。"
            )
        else:
            guide = (
                "双平面：先做水平面 360° 旋转，再把传感器竖起做垂直面 360° 旋转。"
                "上方观察 XY，下方观察 XZ/YZ 覆盖。"
            )
        ttk.Label(
            note,
            text=(
                guide
                + "\n\n公开 IIC 文档没有提供设备内部 3×3 磁场误差矩阵的寄存器。"
                  "因此本窗口能读取的是 HX/HY/HZ 零偏和 MAGRANGX/Y/Z；"
                  "右侧 3×3 矩阵是上位机根据当前采样点估算的软铁修正矩阵，"
                  "不会自动写回 JY901B。"
            ),
            wraplength=280,
            justify="left",
        ).pack(anchor="w", padx=8, pady=6)

    def start_calibration(self):
        if not self.app.ser or not self.app.ser.is_open:
            messagebox.showwarning("提示", "请先打开F103的USB-TTL串口", parent=self)
            return
        self.clear_samples()
        action = self.app.JY_ACT_MAG_SPHERE_START if self.mode == "sphere" else self.app.JY_ACT_MAG_DUAL_START
        self.app.jy_action(action, silent=True)
        self.running = True
        self.status_var.set(
            "正在采样磁场数据……"
            + ("请绕三个轴充分旋转。" if self.mode == "sphere"
               else "先水平旋转360°，再竖直旋转360°。")
        )
        self.btn_start.config(state="disabled")
        self.btn_end.config(state="normal")
        self.after(50, self._sample_tick)

    def end_calibration(self):
        if self.running:
            self.running = False
        self.app.jy_action(self.app.JY_ACT_MAG_STOP, silent=True)
        self.status_var.set("已发送“结束磁场校准 + 保存参数”。可以继续查看/拟合已采集点。")
        self.btn_start.config(state="normal")
        self.btn_end.config(state="disabled")
        if len(self.samples) >= 30:
            self.fit_current()

    def _sample_tick(self):
        if not self.running:
            return
        if not self.app.ser or not self.app.ser.is_open:
            self.running = False
            self.status_var.set("USB 已断开，停止采样")
            self.btn_start.config(state="normal")
            self.btn_end.config(state="disabled")
            return
        self.app.jy_read_regs(0x3A, 3, context=("mag_cal_sample",))
        self.after(50, self._sample_tick)

    def add_sample(self, data):
        if len(data) < 6:
            return

        def s16(v):
            return v - 65536 if v & 0x8000 else v

        vals = []
        for i in range(3):
            w = data[i * 2] | (data[i * 2 + 1] << 8)
            vals.append(s16(w))

        self.samples.append(tuple(vals))
        self.cur_vars["x"].set(str(vals[0]))
        self.cur_vars["y"].set(str(vals[1]))
        self.cur_vars["z"].set(str(vals[2]))
        self.cur_vars["n"].set(str(len(self.samples)))

        if PLOT_AVAILABLE and self.samples:
            arr = np.asarray(self.samples, dtype=float)
            mins = arr.min(axis=0)
            maxs = arr.max(axis=0)
            self.range_var.set(
                f"X: {mins[0]:.0f} .. {maxs[0]:.0f}\n"
                f"Y: {mins[1]:.0f} .. {maxs[1]:.0f}\n"
                f"Z: {mins[2]:.0f} .. {maxs[2]:.0f}"
            )

        self.plot_counter += 1
        if self.plot_counter % 4 == 0:
            self._redraw()

    def _redraw(self):
        if not PLOT_AVAILABLE or self.fig is None:
            return

        axes = [self.ax_xy, self.ax_xz, self.ax_yz]
        if self.ax_3d is not None:
            axes.append(self.ax_3d)
        for ax in axes:
            ax.clear()
            ax.grid(True, alpha=0.25)

        self.ax_xy.set_title("XY")
        self.ax_xy.set_xlabel("X")
        self.ax_xy.set_ylabel("Y")
        self.ax_xz.set_title("XZ")
        self.ax_xz.set_xlabel("X")
        self.ax_xz.set_ylabel("Z")
        self.ax_yz.set_title("YZ")
        self.ax_yz.set_xlabel("Y")
        self.ax_yz.set_ylabel("Z")

        if self.samples:
            arr = np.asarray(self.samples, dtype=float)
            self.ax_xy.scatter(arr[:, 0], arr[:, 1], s=8)
            self.ax_xz.scatter(arr[:, 0], arr[:, 2], s=8)
            self.ax_yz.scatter(arr[:, 1], arr[:, 2], s=8)

            if self.ax_3d is not None:
                self.ax_3d.set_title("XYZ 3D")
                self.ax_3d.set_xlabel("X")
                self.ax_3d.set_ylabel("Y")
                self.ax_3d.set_zlabel("Z")
                self.ax_3d.scatter(arr[:, 0], arr[:, 1], arr[:, 2], s=8)

                if self.fit_offset is not None and self.fit_matrix is not None:
                    corrected = (arr - self.fit_offset) @ self.fit_matrix.T
                    self.ax_3d.scatter(corrected[:, 0], corrected[:, 1], corrected[:, 2], s=6)

        self.fig.tight_layout()
        self.canvas.draw_idle()

    def fit_current(self):
        if not PLOT_AVAILABLE:
            messagebox.showwarning("缺少依赖", "请先安装 numpy 和 matplotlib", parent=self)
            return
        if len(self.samples) < 30:
            messagebox.showwarning("样本不足", "至少采集 30 个磁场点后再拟合；建议远多于 30 个。", parent=self)
            return

        arr = np.asarray(self.samples, dtype=float)
        mins = arr.min(axis=0)
        maxs = arr.max(axis=0)

        # 硬铁零偏：用每轴最大/最小中点估计。
        offset = (maxs + mins) / 2.0
        centered = arr - offset

        # 软铁误差：用协方差白化把椭球近似球化。
        # 这不是 JY901B 内部矩阵，只是上位机估算矩阵。
        cov = np.cov(centered, rowvar=False)
        vals, vecs = np.linalg.eigh(cov)
        if np.any(vals <= 1e-9):
            messagebox.showwarning(
                "拟合失败",
                "采样点覆盖不足，协方差矩阵退化。请继续从更多方向旋转传感器。",
                parent=self,
            )
            return

        root = np.sqrt(vals)
        target = float(np.mean(root))
        matrix = vecs @ np.diag(target / root) @ vecs.T

        corrected = centered @ matrix.T
        radii = np.linalg.norm(corrected, axis=1)
        mean_r = float(np.mean(radii))
        cv = float(np.std(radii) / mean_r) if mean_r > 1e-9 else float("inf")
        spans = maxs - mins
        coverage = float(np.min(spans) / np.max(spans)) if np.max(spans) > 0 else 0.0

        self.fit_offset = offset
        self.fit_matrix = matrix
        self.fit_offset_var.set(
            "零偏：\n"
            f"X={offset[0]:.3f}\nY={offset[1]:.3f}\nZ={offset[2]:.3f}"
        )
        self.fit_quality_var.set(
            f"径向离散 CV={cv:.4f}（越小越接近球）\n"
            f"三轴覆盖比={coverage:.3f}（越接近1越均匀）"
            + ("\n双平面数据对完整3D矩阵约束较弱，仅作参考。" if self.mode == "dual" else "")
        )
        for r in range(3):
            for c in range(3):
                self.matrix_vars[r][c].set(f"{matrix[r, c]:.6f}")

        self._redraw()

    def read_device_params(self):
        self.app.jy_read_mag_params()

    def apply_to_module(self):
        if self.fit_offset is None or self.fit_matrix is None:
            messagebox.showwarning(
                "尚未拟合",
                "请先完成磁场采样并点击“计算当前拟合矩阵”。",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "写入F103",
            "将当前Offset和3×3矩阵写入F103 Flash，并用于后续9轴VQF？",
            parent=self,
        ):
            return
        self.status_var.set("正在写入F103 Flash……")
        self.app.vqf_set_mag_calibration(self.fit_offset, self.fit_matrix)

    def on_module_calibration_saved(self, offset, matrix):
        self.status_var.set(
            "已保存到F103 Flash；拔掉USB-TTL并连接F407后仍会自动加载。"
        )

    def on_device_params(self, offsets, ranges):
        self.dev_param_var.set(
            "HX/Y/Z OFFSET: "
            + ", ".join(str(x) for x in offsets)
            + "\nMAGRANG X/Y/Z: "
            + ", ".join(str(x) for x in ranges)
        )

    def clear_samples(self):
        self.samples.clear()
        self.fit_offset = None
        self.fit_matrix = None
        self.cur_vars["x"].set("--")
        self.cur_vars["y"].set("--")
        self.cur_vars["z"].set("--")
        self.cur_vars["n"].set("0")
        self.range_var.set("X: --\nY: --\nZ: --")
        self.fit_offset_var.set("零偏：--")
        self.fit_quality_var.set("拟合质量：--")
        for row in self.matrix_vars:
            for v in row:
                v.set("--")
        self._redraw()

    def export_csv(self):
        if not self.samples:
            messagebox.showwarning("没有数据", "当前还没有磁场采样点。", parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出磁场采样",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["HX_raw", "HY_raw", "HZ_raw"])
            w.writerows(self.samples)
        self.status_var.set(f"已导出 {len(self.samples)} 个样本")

    def stop_sampling_only(self):
        self.running = False
        self.btn_start.config(state="normal")
        self.btn_end.config(state="disabled")

    def on_close(self):
        if self.running:
            if messagebox.askyesno(
                "校准仍在进行",
                "当前磁场校准仍在采样。关闭前是否发送“结束校准并保存”？",
                parent=self,
            ):
                self.end_calibration()
            else:
                self.running = False
        self.destroy()
