#ifndef ODOMETRY_EKF_H
#define ODOMETRY_EKF_H
#define ODOM_INERTIAL_FUSION 1

#include <stdint.h>

/* 纯算法不依赖HAL/RTOS，由odometry_port任务串行调用；绝不发运动命令。
 * 坐标系：起点为原点，初始车头为+x，左为+y，上为+z，逆时针偏航为正。
 * 状态：[x,y,yaw,vx,omega,gyro_bias,vy,accel_bias_x,accel_bias_y]。
 * 无加速度源时保留旧六状态运动模型；额外状态不影响旧协议。
 * 所有调用由同一个任务串行执行；快照跨任务发布必须由接入层复制/加锁。 */
enum { ODOM_X, ODOM_Y, ODOM_YAW, ODOM_V, ODOM_W, ODOM_BIAS, ODOM_VY, ODOM_BAX, ODOM_BAY, ODOM_DIM };
typedef enum {
    ODOM_OK = 0, ODOM_INVALID, ODOM_TIME_ORDER, ODOM_GAP,
    ODOM_OUTLIER, ODOM_NUMERIC, ODOM_BASELINE
} OdomResult;

typedef struct {
    float track_m;                 /* 实测/标定的有效轮距，禁止替用户猜测 */
    float max_speed_mps, max_rate_rads;
    float accel_noise, angular_accel_noise, bias_noise; /* 连续白噪声谱密度 */
    float wheel_nis_limit, gyro_nis_limit;
    uint32_t max_step_us, sensor_timeout_us;
} OdomConfig;

typedef struct {
    OdomConfig config;
    float x[ODOM_DIM], p[ODOM_DIM][ODOM_DIM];
    float accel_x, accel_y, accel_variance;
    uint64_t accel_us, accel_input_us;
    uint32_t accepted_accel, wheel_downweighted;
    uint8_t have_accel, seen_accel, bias_learning, slip_mask;
    /* Inertial path is integrated only from accepted wheel-conditioned posterior speeds.
     * No per-prediction positive norm accumulation or separate display-rest gate. */
    uint64_t path_wheel_us;
    float path_speed_mps;
    float posterior_x_m,posterior_y_m,posterior_world_vx,posterior_world_vy;
    float path_m;                  /* 质心累计路程积分，不是轮胎各自走过的距离 */
    uint64_t time_us, wheel_us, gyro_us, epoch, wheel_input_us, gyro_input_us;
    uint32_t rejected, accepted_wheel, accepted_gyro;
    uint8_t initialized, continuity_lost, have_wheel, have_gyro, seen_wheel, seen_gyro;
} OdomEKF;

typedef struct {
    float x_m, y_m, yaw_rad, speed_mps, rate_rads, bias_rads;
    float path_m, displacement_m, variance[ODOM_DIM];
    float lateral_mps, accel_bias_x, accel_bias_y;
    uint8_t inertial_active, slip_mask;
    uint64_t time_us, epoch;
    uint8_t valid, continuity_lost;
} OdomSnapshot;

/* PD42S1手册4.3.11：实际位置0x2A每电机轴一圈51200，不是输入累计脉冲0x28。
 * driver_epoch必须随电机重启、清当前位置或参数重置而改变；首样本只建立基准。
 * 首次使用前将OdomEncoder结构清零。 */
typedef struct {
    int32_t position;
    uint64_t time_us, driver_epoch;
    uint8_t initialized;
} OdomEncoder;

/* 配置全部显式提供。Reset建立新的相对起点；epoch由接入层递增并对外公布。
 * 无效配置不会破坏现有滤波器。初始化不代表已有传感器数据。 */
OdomResult OdomEKF_Reset(OdomEKF *f, const OdomConfig *config,
                       uint64_t time_us, uint64_t epoch);
/* t是同一F407单调微秒域；输入应按时间排序，不允许把PC到达时刻当采样时刻。
 * 本核心不保存延迟回放历史；接入层必须先有界对齐，迟到/重放数据直接拒绝。
 * 超过步长/传感器缺失上限将锁存断段，必须显式Reset，绝不跨断电补积分。 */
OdomResult OdomEKF_Predict(OdomEKF *f, uint64_t time_us);
/* 左右值为实际反馈换算后的车体前向线速度，不能传指令RPM。
 * var_left/right单位(m/s)^2，cov_lr允许表达同源左右噪声相关性。
 * 2x2更新保留转换到(v,omega)后的互协方差，不把同一编码器重复当独立信息。 */
OdomResult OdomEKF_Wheels(OdomEKF *f, uint64_t time_us,
                         float left_mps, float right_mps,
                         float var_left, float var_right, float cov_lr);
/* 测量模型gz=omega+bias；只融合这一路角速度，不再把同源VQF yaw当独立绝对航向。 */
OdomResult OdomEKF_Gyro(OdomEKF *f, uint64_t time_us,
                       float gz_rads, float variance);
/* Only call after fresh four-wheel zero feedback AND sustained IMU rest evidence.
 * This is a low-variance zero v/omega observation, not a position reset.
 * It neither refreshes source timestamps nor restores lost continuity. */
OdomResult OdomEKF_ZeroMotion(OdomEKF *f);
/* Leveled body-frame linear acceleration, gravity removed upstream using
 * navigation tilt, NOT display-smoothed Euler angles. Source-time ordered.
 * 100ms hold horizon; after activation 250ms loss breaks the segment. */
OdomResult OdomEKF_Accel(OdomEKF *f,uint64_t t,float ax,float ay,float variance);
/* LF, LR, RR, RF signed actual wheel speeds, already bounded/aligned by live.
 * Independent residual weighting; shared uncertainties conservatively retained. */
OdomResult OdomEKF_FourWheels(OdomEKF *f,uint64_t t,const float speed[4],
                             const float variance[4]);
OdomResult OdomEKF_Snapshot(const OdomEKF *f, uint64_t now_us, OdomSnapshot *out);
/* 几何转换助手。sign必须是已确认的反馈正向，非未经验证的控制DIR默认值。 */
OdomResult OdomEKF_RpmToMps(float feedback_rpm, float diameter_m,
                           float gear_ratio, int sign, float *mps);
OdomResult OdomEncoder_Update(OdomEncoder *e, uint64_t time_us, uint64_t driver_epoch,
                              int32_t actual_position, float diameter_m, float gear_ratio,
                              int sign, float max_speed_mps, uint32_t max_interval_us,
                              float *delta_m, float *speed_mps);

#endif
