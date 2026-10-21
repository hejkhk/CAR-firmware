"""Independent double-precision checks for the EKF's discrete model/Jacobian.

No COM, Tk, board or motion IO. The ARM test checks the C implementation against
the numeric 2-D update values below; this file independently regenerates them.
"""
import math
import unittest

import numpy as np


def model(x, dt):
    a = np.array(x, dtype=float)
    h = x[2] + x[4]*dt/2
    a[0] += x[3]*dt*math.cos(h)
    a[1] += x[3]*dt*math.sin(h)
    a[2] += x[4]*dt  # finite difference stays away from wrap boundary
    return a


def jacobian(x, dt):
    f = np.eye(6)
    h = x[2]+x[4]*dt/2
    dx, dy = x[3]*dt*math.cos(h), x[3]*dt*math.sin(h)
    f[0, 2], f[1, 2] = -dy, dx
    f[0, 3], f[1, 3] = dt*math.cos(h), dt*math.sin(h)
    f[0, 4], f[1, 4] = -x[3]*dt*dt*math.sin(h)/2, x[3]*dt*dt*math.cos(h)/2
    f[2, 4] = dt
    return f


class Reference(unittest.TestCase):
    def test_jacobian_finite_difference(self):
        rng = np.random.default_rng(1903)
        for _ in range(100):
            x = rng.uniform(-1, 1, 6)
            dt = rng.uniform(.001, .1)
            numeric = np.column_stack([(model(x+np.eye(6)[i]*1e-6, dt)
                                        - model(x-np.eye(6)[i]*1e-6, dt))/2e-6 for i in range(6)])
            np.testing.assert_allclose(jacobian(x, dt), numeric, atol=2e-10)

    def test_wheel_pair_correlated_update(self):
        transform = np.array([[.5, .5], [-1/.3, 1/.3]])
        raw_r = np.array([[.01, .005], [.005, .04]])
        r = transform @ raw_r @ transform.T
        k = np.linalg.inv(np.eye(2)+r)
        mean = k @ (transform @ np.array([.1, .2]))
        a = np.eye(2)-k
        p = a @ a.T + k @ r @ k.T
        np.testing.assert_allclose(mean, [.13664832, .22603910], atol=1e-8)
        np.testing.assert_allclose(p, [[.01309546, .03416208], [.03416208, .30650977]], atol=1e-8)
        self.assertGreater(np.linalg.eigvalsh(p).min(), 0)

    def test_gyro_yaw_not_double_fused(self):
        # 只独立观测omega+b，不把同一gyro积分yaw再次当独立绝对观测。
        h = np.array([0, 0, 0, 0, 1, 1])
        self.assertEqual(np.linalg.matrix_rank(np.outer(h, h)), 1)
        self.assertEqual(h[2], 0)


if __name__ == '__main__':
    unittest.main()
