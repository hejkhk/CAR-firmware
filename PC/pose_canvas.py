"""Quaternion visualization only; fusion remains on the MCU."""
import math
import tkinter as tk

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
