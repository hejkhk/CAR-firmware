#include "imu_vqf.h"
#include "pps_capture.h"
#include "i2c_bus_clear.h"
#include "vqf.hpp"

#include <cmath>
#include <cstring>

extern "C" I2C_HandleTypeDef hi2c1;

#define JY_REG_AX                  0x34u
#define IMU_I2C_TIMEOUT_MS         4u
#define IMU_ASYNC_TIMEOUT_US       10000u
#define IMU_MAX_CATCHUP_STEPS      12u
#define IMU_RAW_BYTES              18u
#define IMU_MAG_PERIOD_MS          50u

#define ACC_SCALE_MPS2             (16.0f * 9.80665f / 32768.0f)
#define GYR_SCALE_RADS             (2000.0f * 0.01745329251994329577f / 32768.0f)
#define PI_F                       3.14159265358979323846f
#define TWO_PI_F                   (2.0f * PI_F)
#define MOTION_VX_THRESHOLD_MPS    0.01f
#define MOTION_WZ_THRESHOLD_RADS   0.0034906585f  /* 0.2 deg/s */
#define INTERNAL_MOTION_RADS        0.0087266463f  /* 0.5 deg/s */
#define INTERNAL_MOTION_HOLD_MS     1200u
#define MAX_YAW_DT_SECONDS          1.000f
#define REST_YAW_ZERO_RATE_RADS     0.0020943951f  /* 0.12 deg/s */
#define I2C_RETRY_DELAY_MS          1u
#define I2C_STARTUP_RETRY_MS        10u
#define IMU_STARTUP_TIMEOUT_MS      2000u
#define TILT_ALPHA_REST             0.04f
#define TILT_ALPHA_MOVING           0.35f

static VQFParams makeVqfParams(void)
{
    VQFParams p;

    /* AGV: reject short translational acceleration more strongly. */
    p.tauAcc = 4.0f;
    p.motionBiasEstEnabled = true;
    p.restBiasEstEnabled = true;
    p.magDistRejectionEnabled = true;

    /* Conservative rest detection; wheel motion hint is the final guard. */
    p.restMinT = 2.0f;
    p.restFilterTau = 0.5f;
    p.restThGyr = 0.35f;
    p.restThAcc = 0.15f;
    p.biasClip = 2.0f;
    return p;
}

static VQF g_vqf(makeVqfParams(),
                 (vqf_real_t)IMU_VQF_SAMPLE_PERIOD_MS / 1000.0f,
                 (vqf_real_t)IMU_VQF_SAMPLE_PERIOD_MS / 1000.0f,
                 (vqf_real_t)IMU_MAG_PERIOD_MS / 1000.0f);
static ImuVqfStatus g_status;
enum ImuIoState
{
    IMU_IO_IDLE = 0u,
    IMU_IO_IN_FLIGHT = 1u,
    IMU_IO_READY = 2u,
    IMU_IO_ERROR = 3u
};
static volatile uint8_t g_io_state;
static uint8_t g_async_raw[IMU_RAW_BYTES];
static volatile uint32_t g_i2c_start_cycles;
static volatile uint32_t g_i2c_end_cycles;
static uint32_t g_next_sample_cycles;
static uint32_t g_next_mag_update_cycles;
static uint32_t g_pending_missed;
static uint32_t g_schedule_late_cycles;
static uint32_t g_motion_hint_ms;
static uint16_t g_motion_validity_ms;
static uint8_t g_rest_bias_enabled = 1u;
static uint8_t g_have_last_gyr;
static uint32_t g_gap_prediction_steps;
static vqf_real_t g_last_gyr[3];
static float g_last_wrapped_yaw;
static uint8_t g_have_yaw;
static uint64_t g_last_yaw_sample_time_us;
static uint32_t g_internal_motion_until_ms;
static float g_precise_yaw_rad;
static float g_last_yaw_rate_rads;
static uint8_t g_have_yaw_rate;
static int16_t g_last_raw_mag[3];
static uint8_t g_have_last_mag;
static float g_integration_bias_rads[3];
static float g_mag_offset[3];
static float g_mag_matrix[9] = {
    1.0f, 0.0f, 0.0f,
    0.0f, 1.0f, 0.0f,
    0.0f, 0.0f, 1.0f
};
static volatile uint8_t g_sample_requests;
static volatile uint32_t g_sample_tick_cycles;
static uint8_t g_retry_pending;
static float g_filtered_roll_rad;
static float g_filtered_pitch_rad;
static uint8_t g_have_filtered_tilt;
static volatile uint8_t g_startup_acquiring;
static uint32_t g_startup_started_ms;
static uint32_t g_i2c_recovery_ms;
static uint8_t g_i2c_recovery_seen;
static void busScl(int release) { HAL_GPIO_WritePin(GPIOB,GPIO_PIN_6,release?GPIO_PIN_SET:GPIO_PIN_RESET); }
static void busSda(int release) { HAL_GPIO_WritePin(GPIOB,GPIO_PIN_7,release?GPIO_PIN_SET:GPIO_PIN_RESET); }
static int busReadScl(void) { return HAL_GPIO_ReadPin(GPIOB,GPIO_PIN_6)==GPIO_PIN_SET; }
static int busReadSda(void) { return HAL_GPIO_ReadPin(GPIOB,GPIO_PIN_7)==GPIO_PIN_SET; }
static void busDelay(void) {
 uint32_t start=DWT->CYCCNT,cycles=(SystemCoreClock/1000000u)*5u;
 /* DWT异常也有硬上限；正常使用已启用的DWT，IRQ保持开启。 */
 for(uint32_t i=0;i<10000u&&(uint32_t)(DWT->CYCCNT-start)<cycles;i++)__NOP();
}
static void recoverI2cBus(void) {
 GPIO_InitTypeDef pins={0};
 const I2cBusClearIO io={busScl,busSda,busReadScl,busReadSda,busDelay};
 /* ERROR态已隔离迟到回调；GPIO操作只在前台，不占用全局中断临界区。 */
 (void)HAL_I2C_DeInit(&hi2c1);__HAL_RCC_GPIOB_CLK_ENABLE();
 busScl(1);busSda(1);pins.Pin=GPIO_PIN_6|GPIO_PIN_7;
 pins.Mode=GPIO_MODE_OUTPUT_OD;pins.Speed=GPIO_SPEED_FREQ_HIGH;HAL_GPIO_Init(GPIOB,&pins);
 (void)I2cBusClear_Run(&io);
 __HAL_RCC_I2C1_CLK_ENABLE();__HAL_RCC_I2C1_FORCE_RESET();__HAL_RCC_I2C1_RELEASE_RESET();
 HAL_NVIC_ClearPendingIRQ(I2C1_EV_IRQn);HAL_NVIC_ClearPendingIRQ(I2C1_ER_IRQn);
 (void)HAL_I2C_Init(&hi2c1);
 /* 不把恢复尝试当成数据有效；只有新一轮真实采样成功才能解除故障。 */
}


/* TIM1 capture and all transmitted sample timestamps share one clock.
 * DWT remains the fine scheduling/duration counter; only recent sample ages
 * are translated, never a separately drifting absolute DWT epoch. */
static uint64_t moduleClockNowUs(void) { return PpsCapture_NowUs(); }
/* 最近一次采样的 DWT 相对年龄映射到 TIM1 微秒时基；不另建独立的绝对时间轴。 */
static uint64_t moduleClockRecentCycleUs(uint32_t sample_cycles)
{
    uint32_t key=__get_PRIMASK(), cycles;uint64_t now,age;
    __disable_irq();cycles=DWT->CYCCNT;now=PpsCapture_NowUs();
    age=((uint64_t)(cycles-sample_cycles)*1000000u)/SystemCoreClock;
    if(!key)__enable_irq();
    return now>=age?now-age:0u;
}

static void recordI2cError(uint32_t error)
{
    const uint32_t known = HAL_I2C_ERROR_BERR | HAL_I2C_ERROR_ARLO |
                           HAL_I2C_ERROR_AF | HAL_I2C_ERROR_TIMEOUT;
    /* The F103 reaches main() before a simultaneously powered JY901B has
     * finished booting. NACKs in that expected window are readiness probes,
     * not runtime bus faults. If no first sample arrives within two seconds,
     * leave startup mode and expose subsequent errors normally. */
    if (g_startup_acquiring &&
        (uint32_t)(HAL_GetTick() - g_startup_started_ms) <
            IMU_STARTUP_TIMEOUT_MS)
        return;
    if (g_startup_acquiring)
        g_startup_acquiring = 0u;

    g_status.last_i2c_error = error;
    if ((error & HAL_I2C_ERROR_BERR) != 0u)
        g_status.i2c_berr_count++;
    if ((error & HAL_I2C_ERROR_ARLO) != 0u)
        g_status.i2c_arlo_count++;
    if ((error & HAL_I2C_ERROR_AF) != 0u)
        g_status.i2c_af_count++;
    if ((error & HAL_I2C_ERROR_TIMEOUT) != 0u)
        g_status.i2c_timeout_count++;
    if (error == HAL_I2C_ERROR_NONE || (error & ~known) != 0u)
        g_status.i2c_other_error_count++;
}

static void quaternionToEuler(const vqf_real_t q[4], float *roll,
                              float *pitch, float *yaw)
{
    float w = (float)q[0];
    float x = (float)q[1];
    float y = (float)q[2];
    float z = (float)q[3];
    float sinp = 2.0f * (w * y - z * x);

    *roll = std::atan2(2.0f * (w * x + y * z),
                       1.0f - 2.0f * (x * x + y * y));
    if (sinp >= 1.0f)
        *pitch = PI_F * 0.5f;
    else if (sinp <= -1.0f)
        *pitch = -PI_F * 0.5f;
    else
        *pitch = std::asin(sinp);
    *yaw = std::atan2(2.0f * (w * z + x * y),
                      1.0f - 2.0f * (y * y + z * z));
}

static void eulerToQuaternion(float roll, float pitch, float yaw,
                              vqf_real_t q[4])
{
    float cr = std::cos(roll * 0.5f);
    float sr = std::sin(roll * 0.5f);
    float cp = std::cos(pitch * 0.5f);
    float sp = std::sin(pitch * 0.5f);
    float cy = std::cos(yaw * 0.5f);
    float sy = std::sin(yaw * 0.5f);

    q[0] = (vqf_real_t)(cr * cp * cy + sr * sp * sy);
    q[1] = (vqf_real_t)(sr * cp * cy - cr * sp * sy);
    q[2] = (vqf_real_t)(cr * sp * cy + sr * cp * sy);
    q[3] = (vqf_real_t)(cr * cp * sy - sr * sp * cy);
}

static int16_t readI16Le(const uint8_t *p)
{
    return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static float wrapPi(float angle)
{
    while (angle > PI_F) angle -= TWO_PI_F;
    while (angle < -PI_F) angle += TWO_PI_F;
    return angle;
}

static void stabilizeTilt(float raw_roll, float raw_pitch,
                          float *roll, float *pitch)
{
    float alpha;

    if (!g_have_filtered_tilt)
    {
        g_filtered_roll_rad = raw_roll;
        g_filtered_pitch_rad = raw_pitch;
        g_have_filtered_tilt = 1u;
    }
    else
    {
        /* The JY901B accelerometer and its own P1 attitude both move by a
         * few tenths of a degree at rest. Smooth that physical source noise
         * without slowing real motion: VQF rest uses a ~0.25 s time constant,
         * while moving tilt follows in only a few samples. */
        alpha = g_vqf.getRestDetected()
                ? TILT_ALPHA_REST : TILT_ALPHA_MOVING;
        g_filtered_roll_rad +=
            alpha * wrapPi(raw_roll - g_filtered_roll_rad);
        g_filtered_pitch_rad +=
            alpha * (raw_pitch - g_filtered_pitch_rad);
    }
    *roll = g_filtered_roll_rad;
    *pitch = g_filtered_pitch_rad;
}

static void updateOutput(void)
{
    vqf_real_t q[4];
    vqf_real_t bias[3];
    vqf_real_t sigma;
    float yaw;
    float roll;
    float pitch;
    float selected_yaw;
    uint8_t i;

    g_status.mag_disturbed = g_vqf.getMagDistDetected() ? 1u : 0u;
    if (g_status.use_magnetometer && !g_status.mag_disturbed)
    {
        g_vqf.getQuat9D(q);
        quaternionToEuler(q, &roll, &pitch, &selected_yaw);
        g_status.effective_fusion_mode = 9u;
    }
    else
    {
        vqf_real_t q6[4];
        float unused_yaw;
        g_vqf.getQuat6D(q6);
        quaternionToEuler(q6, &roll, &pitch, &unused_yaw);
        selected_yaw = g_precise_yaw_rad;
        g_status.effective_fusion_mode = 6u;
    }
    /* Navigation must not use display-smoothed tilt: it creates apparent
     * horizontal acceleration when gravity removal lags. X forward/Y left/Z up.
     * R_y(pitch) R_x(roll) removes tilt; yaw remains integrated by F407. */
    {
        float cr=std::cos(roll),sr=std::sin(roll),cp=std::cos(pitch),sp=std::sin(pitch);
        float ax=g_status.acc_mps2[0],ay=g_status.acc_mps2[1],az=g_status.acc_mps2[2];
        float vertical=sr*ay+cr*az;
        /* Euler yaw derivative, not the tilted sensor Z rate. Near-vertical
         * attitude is outside the planar chassis model: reject nav acceleration. */
        g_status.nav_yaw_rads=std::fabs(cp)>.7f?
            (sr*g_status.gyr_rads[1]+cr*g_status.gyr_rads[2])/cp:0;

        g_status.level_acc_mps2[0]=cp*ax+sp*vertical;
        g_status.level_acc_mps2[1]=cr*ay-sr*az;
        g_status.level_acc_mps2[2]=std::fabs(cp)>.7f?-sp*ax+cp*vertical-9.80665f:100.0f;
    }
    stabilizeTilt(roll, pitch, &roll, &pitch);
    eulerToQuaternion(roll, pitch, selected_yaw, q);
    sigma = g_vqf.getBiasEstimate(bias);

    for (i = 0; i < 4; ++i)
        g_status.quat_wxyz[i] = (float)q[i];
    for (i = 0; i < 3; ++i)
        g_status.bias_rads[i] = (float)bias[i];
    g_status.bias_sigma_rads = (float)sigma;

    {
        vqf_real_t qout[4] = {
            (vqf_real_t)g_status.quat_wxyz[0],
            (vqf_real_t)g_status.quat_wxyz[1],
            (vqf_real_t)g_status.quat_wxyz[2],
            (vqf_real_t)g_status.quat_wxyz[3]
        };
        quaternionToEuler(qout, &g_status.roll_rad,
                          &g_status.pitch_rad, &yaw);
    }
    g_status.yaw_rad = yaw;

    if (g_status.effective_fusion_mode == 6u)
    {
        g_status.yaw_unwrapped_rad = g_precise_yaw_rad;
        g_last_wrapped_yaw = yaw;
        g_have_yaw = 1u;
    }
    else if (!g_have_yaw)
    {
        g_status.yaw_unwrapped_rad = yaw;
        g_have_yaw = 1u;
    }
    else
    {
        g_status.yaw_unwrapped_rad += wrapPi(yaw - g_last_wrapped_yaw);
    }
    if (g_status.effective_fusion_mode == 9u)
        g_last_wrapped_yaw = yaw;
    g_status.rest_detected = g_vqf.getRestDetected() ? 1u : 0u;
}

static void updatePreciseYaw(const vqf_real_t gyr[3],
                             uint64_t sample_time_us)
{
    vqf_real_t bias[3];
    vqf_real_t q6[4];
    float roll;
    float pitch;
    float unused_yaw;
    float corrected_y;
    float corrected_z;
    float corrected_norm;
    float cos_pitch;
    float yaw_rate;

    (void)g_vqf.getBiasEstimate(bias);
    /* Motion bias estimation is useful for roll/pitch, but yaw bias is not
     * observable from accelerometer data while moving.  Only transfer VQF's
     * estimate into the yaw integrator after genuine rest is detected. */
    if (g_vqf.getRestDetected() && !g_status.rest_bias_locked)
    {
        g_integration_bias_rads[0] = (float)bias[0];
        g_integration_bias_rads[1] = (float)bias[1];
        g_integration_bias_rads[2] = (float)bias[2];
        g_status.integration_bias_ready = 1u;
    }
    g_vqf.getQuat6D(q6);
    quaternionToEuler(q6, &roll, &pitch, &unused_yaw);
    corrected_y = (float)gyr[1] - g_integration_bias_rads[1];
    corrected_z = (float)gyr[2] - g_integration_bias_rads[2];
    cos_pitch = std::cos(pitch);
    if (std::fabs(cos_pitch) < 0.2f)
        cos_pitch = (cos_pitch < 0.0f) ? -0.2f : 0.2f;
    yaw_rate = (corrected_y * std::sin(roll) +
                corrected_z * std::cos(roll)) / cos_pitch;

    /* One raw gyro count is about 0.061 deg/s at the JY901B's reported
     * +/-2000 deg/s scale. Once VQF has positively detected rest, do not
     * integrate the residual quantisation count as real yaw. A fresh wheel
     * motion hint still prevents slow real vehicle rotation from entering
     * this rest path. */
    corrected_norm = std::sqrt(
        ((float)gyr[0] - g_integration_bias_rads[0]) *
        ((float)gyr[0] - g_integration_bias_rads[0]) +
        corrected_y * corrected_y + corrected_z * corrected_z);
    if (g_status.integration_bias_ready && g_vqf.getRestDetected() &&
        !g_status.rest_bias_locked &&
        corrected_norm <= REST_YAW_ZERO_RATE_RADS)
        yaw_rate = 0.0f;

    if (g_have_yaw_rate)
    {
        /* 积分采用成功读取之间的实际时间差；倒退或过大间隔走后续拒绝分支。 */
        uint64_t elapsed_us = sample_time_us >= g_last_yaw_sample_time_us
                            ? sample_time_us - g_last_yaw_sample_time_us : 0u;
        float dt = (float)elapsed_us / 1000000.0f;
        if (dt * 1000.0f > g_status.max_sample_gap_ms)
            g_status.max_sample_gap_ms = dt * 1000.0f;
        if (dt > 0.0f && dt <= MAX_YAW_DT_SECONDS)
        {
            g_precise_yaw_rad += 0.5f * (g_last_yaw_rate_rads + yaw_rate) * dt;
            if (g_status.measured_sample_period_ms == 0.0f)
                g_status.measured_sample_period_ms = dt * 1000.0f;
            else
                g_status.measured_sample_period_ms =
                    0.98f * g_status.measured_sample_period_ms + 0.02f * dt * 1000.0f;
        }
        else
        {
            g_status.timing_overrun = 1u;
            g_status.overrun_count++;
            g_status.yaw_gap_reject_count++;
        }
    }
    else
    {
        g_have_yaw_rate = 1u;
    }

    g_status.sample_time_us = sample_time_us;
    g_last_yaw_rate_rads = yaw_rate;
    g_last_yaw_sample_time_us = sample_time_us;
}

static void applyMotionGate(uint32_t now, const vqf_real_t gyr[3])
{
    uint8_t fresh = 0u;
    uint8_t moving = 0u;
    uint8_t allow_rest_bias;
    float dx;
    float dy;
    float dz;

    if (g_motion_validity_ms != 0u &&
        (uint32_t)(now - g_motion_hint_ms) <= g_motion_validity_ms)
    {
        fresh = 1u;
        if (std::fabs(g_status.vehicle_vx_mps) >= MOTION_VX_THRESHOLD_MPS ||
            std::fabs(g_status.vehicle_wz_rads) >= MOTION_WZ_THRESHOLD_RADS)
            moving = 1u;
    }

    if (!fresh)
    {
        dx = (float)gyr[0] - g_integration_bias_rads[0];
        dy = (float)gyr[1] - g_integration_bias_rads[1];
        dz = (float)gyr[2] - g_integration_bias_rads[2];
        if (std::sqrt(dx * dx + dy * dy + dz * dz) >= INTERNAL_MOTION_RADS)
            g_internal_motion_until_ms = now + INTERNAL_MOTION_HOLD_MS;
        if ((int32_t)(g_internal_motion_until_ms - now) > 0)
            moving = 1u;
    }

    g_status.motion_hint_fresh = fresh;
    g_status.vehicle_moving = moving;
    allow_rest_bias = moving ? 0u : 1u;
    g_status.rest_bias_locked = allow_rest_bias ? 0u : 1u;
    if (allow_rest_bias != g_rest_bias_enabled)
    {
        g_vqf.setRestBiasEstEnabled(allow_rest_bias != 0u);
        g_rest_bias_enabled = allow_rest_bias;
    }
}

extern "C" void ImuVqf_Init(uint8_t addr7)
{
    std::memset(&g_status, 0, sizeof(g_status));
    g_status.gyro_scale[0] = 1.0f;
    g_status.gyro_scale[1] = 1.0f;
    g_status.gyro_scale[2] = 1.0f;
    /* F103 always boots in magnetometer-free 6D mode. The F407 may request
     * 9D later according to its config.h or a runtime P3 command. */
    g_status.use_magnetometer = 0u;
    g_status.addr7 = (addr7 > 0u && addr7 <= 0x7Fu)
                     ? addr7 : IMU_VQF_DEFAULT_ADDR7;
    g_status.enabled = 1u;
    g_status.quat_wxyz[0] = 1.0f;
    /* HAL_GetTick() is only millisecond-resolution.  CYCCNT gives the yaw
     * integrator the real interval between successful IMU samples. */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0u;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    PpsCapture_Init();
    g_next_sample_cycles = DWT->CYCCNT;
    g_next_mag_update_cycles = g_next_sample_cycles;
    ImuVqf_Reset();
    g_startup_started_ms = HAL_GetTick();
    g_startup_acquiring = 1u;
}

extern "C" void ImuVqf_TimerTick(void)
{
    (void)PpsCapture_NowUs();
    if (!g_status.enabled)
        return;
    if (g_startup_acquiring)
    {
        /* Keep only one readiness request. Do not manufacture an overrun
         * backlog while the sensor is still booting. */
        g_sample_tick_cycles = DWT->CYCCNT;
        g_sample_requests = 1u;
        return;
    }
    g_status.timer_tick_count++;
    g_sample_tick_cycles = DWT->CYCCNT;
    if (g_sample_requests < (IMU_MAX_CATCHUP_STEPS + 1u))
        g_sample_requests++;
}

extern "C" void ImuVqf_SetEnabled(uint8_t enabled)
{
    g_status.enabled = enabled ? 1u : 0u;
    g_next_sample_cycles = DWT->CYCCNT;
    g_next_mag_update_cycles = g_next_sample_cycles;
    g_sample_requests = 0u;
    g_retry_pending = 0u;
    g_have_filtered_tilt = 0u;
}

extern "C" void ImuVqf_SetAddress(uint8_t addr7)
{
    if (addr7 > 0u && addr7 <= 0x7Fu && addr7 != g_status.addr7)
    {
        g_status.addr7 = addr7;
        ImuVqf_Reset();
    }
}

extern "C" void ImuVqf_Reset(void)
{
    uint8_t enabled = g_status.enabled;
    uint8_t addr7 = g_status.addr7;
    float vx = g_status.vehicle_vx_mps;
    float wz = g_status.vehicle_wz_rads;
    uint8_t use_magnetometer = g_status.use_magnetometer;
    float gyro_scale[3] = {
        g_status.gyro_scale[0],
        g_status.gyro_scale[1],
        g_status.gyro_scale[2]
    };

    g_vqf.resetState();
    std::memset(&g_status, 0, sizeof(g_status));
    g_status.enabled = enabled;
    g_status.addr7 = addr7;
    g_status.vehicle_vx_mps = vx;
    g_status.vehicle_wz_rads = wz;
    g_status.use_magnetometer = use_magnetometer;
    g_status.gyro_scale[0] = gyro_scale[0];
    g_status.gyro_scale[1] = gyro_scale[1];
    g_status.gyro_scale[2] = gyro_scale[2];
    g_status.quat_wxyz[0] = 1.0f;
    g_next_sample_cycles = DWT->CYCCNT;
    g_next_mag_update_cycles = g_next_sample_cycles;
    g_io_state = IMU_IO_IDLE;
    g_pending_missed = 0u;
    g_schedule_late_cycles = 0u;
    g_rest_bias_enabled = 1u;
    g_have_last_gyr = 0u;
    g_gap_prediction_steps = 0u;
    g_have_yaw = 0u;
    g_have_yaw_rate = 0u;
    g_last_yaw_sample_time_us = 0u;
    g_internal_motion_until_ms = 0u;
    g_precise_yaw_rad = 0.0f;
    g_last_yaw_rate_rads = 0.0f;
    g_have_last_mag = 0u;
    g_integration_bias_rads[0] = 0.0f;
    g_integration_bias_rads[1] = 0.0f;
    g_integration_bias_rads[2] = 0.0f;
    g_sample_requests = 0u;
    g_sample_tick_cycles = DWT->CYCCNT;
    g_retry_pending = 0u;
    g_have_filtered_tilt = 0u;
}

extern "C" void ImuVqf_ZeroOrientation(void)
{
    vqf_real_t bias[3];
    vqf_real_t sigma = g_vqf.getBiasEstimate(bias);
    uint8_t rest_bias_enabled = g_rest_bias_enabled;

    /* Reset attitude/filter history but retain the zero-rate bias learned
     * while the vehicle was genuinely stationary. */
    g_vqf.resetState();
    g_vqf.setBiasEstimate(bias, sigma);
    if (!rest_bias_enabled)
        g_vqf.setRestBiasEstEnabled(false);

    g_status.valid = 0u;
    g_status.rest_detected = 0u;
    g_status.mag_disturbed = 0u;
    g_status.effective_fusion_mode = 6u;
    g_status.quat_wxyz[0] = 1.0f;
    g_status.quat_wxyz[1] = 0.0f;
    g_status.quat_wxyz[2] = 0.0f;
    g_status.quat_wxyz[3] = 0.0f;
    g_status.roll_rad = 0.0f;
    g_status.pitch_rad = 0.0f;
    g_status.yaw_rad = 0.0f;
    g_status.yaw_unwrapped_rad = 0.0f;
    g_status.measured_sample_period_ms = 0.0f;
    g_next_sample_cycles = DWT->CYCCNT;
    g_next_mag_update_cycles = g_next_sample_cycles;
    g_io_state = IMU_IO_IDLE;
    g_pending_missed = 0u;
    g_schedule_late_cycles = 0u;
    g_have_last_gyr = 0u;
    g_gap_prediction_steps = 0u;
    g_have_yaw = 0u;
    g_have_yaw_rate = 0u;
    g_last_yaw_sample_time_us = 0u;
    g_precise_yaw_rad = 0.0f;
    g_last_yaw_rate_rads = 0.0f;
    g_have_last_mag = 0u;
    g_sample_requests = 0u;
    g_sample_tick_cycles = DWT->CYCCNT;
    g_retry_pending = 0u;
    g_have_filtered_tilt = 0u;
}

extern "C" uint8_t ImuVqf_SetGyroScale(const float scale[3])
{
    vqf_real_t bias[3];
    vqf_real_t sigma;
    float old_scale[3];
    uint8_t i;

    if (scale == 0)
        return 0u;
    for (i = 0u; i < 3u; ++i)
    {
        /* NaN fails both comparisons.  The deliberately narrow range also
         * catches corrupt USB packets without hiding a faulty IMU. */
        if (!(scale[i] >= 0.8f && scale[i] <= 1.2f))
            return 0u;
        old_scale[i] = g_status.gyro_scale[i];
        if (!(old_scale[i] >= 0.8f && old_scale[i] <= 1.2f))
            old_scale[i] = 1.0f;
    }

    sigma = g_vqf.getBiasEstimate(bias);
    for (i = 0u; i < 3u; ++i)
    {
        bias[i] = (vqf_real_t)((float)bias[i] * scale[i] / old_scale[i]);
        g_integration_bias_rads[i] =
            g_integration_bias_rads[i] * scale[i] / old_scale[i];
        g_status.gyro_scale[i] = scale[i];
    }
    g_vqf.setBiasEstimate(bias, sigma);
    return 1u;
}

extern "C" void ImuVqf_SetMagCalibration(const float offset[3],
                                            const float matrix[9])
{
    if (offset == 0 || matrix == 0)
        return;
    std::memcpy(g_mag_offset, offset, sizeof(g_mag_offset));
    std::memcpy(g_mag_matrix, matrix, sizeof(g_mag_matrix));
}

extern "C" void ImuVqf_SetFusionMode(uint8_t use_magnetometer)
{
    g_status.use_magnetometer = use_magnetometer ? 1u : 0u;
    updateOutput();
}

extern "C" void ImuVqf_SetVehicleMotion(float vx_mps, float wz_rads,
                                           uint16_t validity_ms)
{
    g_status.vehicle_vx_mps = vx_mps;
    g_status.vehicle_wz_rads = wz_rads;
    g_motion_validity_ms = validity_ms;
    g_motion_hint_ms = HAL_GetTick();
}

extern "C" void ImuVqf_Process(void)
{
    uint32_t now;
    uint32_t now_cycles;
    uint32_t sample_cycles;
    uint32_t read_cycles;
    uint32_t processing_start_cycles;
    uint32_t processing_cycles;
    uint32_t missed;
    uint64_t sample_time_us;
    vqf_real_t acc[3];
    vqf_real_t gyr[3];
    vqf_real_t mag[3];
    uint8_t mag_is_new;
    uint8_t i;
    HAL_StatusTypeDef start_status;

    if (!g_status.enabled)
        return;

    if (g_io_state == IMU_IO_IN_FLIGHT)
    {
        uint32_t key=__get_PRIMASK();
        uint8_t expired=0u;
        __disable_irq();
        if (g_io_state == IMU_IO_IN_FLIGHT &&
            (uint32_t)(DWT->CYCCNT-g_i2c_start_cycles) >=
                (SystemCoreClock/1000000u)*IMU_ASYNC_TIMEOUT_US)
        {
            /* Fence late callbacks before resetting the peripheral. Never
               keep a previous observation valid while acquisition is stuck. */
            g_io_state=IMU_IO_ERROR;g_status.valid=0u;
            __HAL_I2C_DISABLE_IT(&hi2c1,I2C_IT_EVT|I2C_IT_BUF|I2C_IT_ERR);
            expired=1u;
        }
        if(!key)__enable_irq();
        if(!expired)return;
        recordI2cError(HAL_I2C_ERROR_TIMEOUT);
        /* 与启动即HAL_BUSY的失败共用下面的有界总线恢复。 */
    }

    if (g_io_state == IMU_IO_ERROR)
    {
        uint32_t retry_ms,elapsed;
        g_status.valid = 0u;
        now=HAL_GetTick();elapsed=(uint32_t)(now-g_i2c_recovery_ms);
        if(!g_i2c_recovery_seen||elapsed>=100u){
            recoverI2cBus();g_i2c_recovery_ms=HAL_GetTick();g_i2c_recovery_seen=1u;
            retry_ms=g_startup_acquiring?I2C_STARTUP_RETRY_MS:I2C_RETRY_DELAY_MS;
        }else retry_ms=100u-elapsed; /* 持续短路/缺模块不在1ms循环中反复重置总线。 */
        if (!g_startup_acquiring)
        {
            g_status.i2c_fault = 1u;
            g_status.read_fail_count++;
            g_gap_prediction_steps += g_pending_missed + 1u;
            if (g_gap_prediction_steps > IMU_MAX_CATCHUP_STEPS)
                g_gap_prediction_steps = IMU_MAX_CATCHUP_STEPS;
        }
        /* 首次恢复后短退避；持续故障按100ms恢复节奏退避，不占满主循环。 */
        g_next_sample_cycles = DWT->CYCCNT +
            (SystemCoreClock / 1000u) * retry_ms;
        g_retry_pending = 1u;
        g_io_state = IMU_IO_IDLE;
        return;
    }

    if (g_io_state == IMU_IO_READY)
    {
        uint8_t first_sample = g_startup_acquiring;
        processing_start_cycles = DWT->CYCCNT;
        read_cycles = g_i2c_end_cycles - g_i2c_start_cycles;
        /* 总线读取或主循环取走结果太迟时，废弃该次观测，避免旧数据被标成当前样本。 */
        if (read_cycles >= (SystemCoreClock/1000000u)*IMU_ASYNC_TIMEOUT_US ||
            (uint32_t)(processing_start_cycles-g_i2c_end_cycles) >=
                (SystemCoreClock/1000000u)*IMU_ASYNC_TIMEOUT_US)
        {
            /* Do not timestamp a delayed or stalled I2C read as a current
               sensor observation, nor run the filter on this abandoned read. */
            g_status.valid=0u;g_io_state=IMU_IO_ERROR;
            recordI2cError(HAL_I2C_ERROR_TIMEOUT);
            return;
        }
        /* 该时间戳是本次 I2C 读取区间的中点估计，不是传感器芯片内部的采样时刻。 */
        sample_cycles = g_i2c_start_cycles + read_cycles / 2u;
        sample_time_us = moduleClockRecentCycleUs(sample_cycles);
        g_status.i2c_read_time_us =
            (float)read_cycles * 1000000.0f / (float)SystemCoreClock;
        g_status.schedule_late_us =
            (float)g_schedule_late_cycles * 1000000.0f /
            (float)SystemCoreClock;
        if (g_status.i2c_read_time_us > g_status.max_i2c_read_time_us)
            g_status.max_i2c_read_time_us = g_status.i2c_read_time_us;
        if (g_status.schedule_late_us > g_status.max_schedule_late_us)
            g_status.max_schedule_late_us = g_status.schedule_late_us;
        g_io_state = IMU_IO_IDLE;
        g_retry_pending = 0u;

        if (first_sample)
        {
            uint32_t primask = __get_PRIMASK();
            __disable_irq();
            g_startup_acquiring = 0u;
            g_sample_requests = 0u;
            g_sample_tick_cycles = DWT->CYCCNT;
            if (!primask) __enable_irq();
            g_pending_missed = 0u;
            g_gap_prediction_steps = 0u;
            g_status.timing_overrun = 0u;
        }

        now = HAL_GetTick();
        g_status.i2c_fault = 0u;
        for (i = 0u; i < 3u; ++i)
        {
            g_status.raw_acc[i] = readI16Le(&g_async_raw[i * 2u]);
            g_status.raw_gyr[i] = readI16Le(&g_async_raw[6u + i * 2u]);
            g_status.acc_mps2[i] =
                (float)g_status.raw_acc[i] * ACC_SCALE_MPS2;
            g_status.gyr_rads[i] =
                (float)g_status.raw_gyr[i] * GYR_SCALE_RADS *
                g_status.gyro_scale[i];
            g_status.raw_mag[i] = readI16Le(&g_async_raw[12u + i * 2u]);
            acc[i] = (vqf_real_t)g_status.acc_mps2[i];
            gyr[i] = (vqf_real_t)g_status.gyr_rads[i];
        }

        /* Apply the PC-fitted hard/soft-iron calibration before feeding the
         * magnetic vector into VQF. Raw values remain available for P4. */
        {
            float centered[3];
            uint8_t row;
            centered[0] = (float)g_status.raw_mag[0] - g_mag_offset[0];
            centered[1] = (float)g_status.raw_mag[1] - g_mag_offset[1];
            centered[2] = (float)g_status.raw_mag[2] - g_mag_offset[2];
            for (row = 0u; row < 3u; ++row)
            {
                mag[row] = (vqf_real_t)(
                    g_mag_matrix[row * 3u] * centered[0] +
                    g_mag_matrix[row * 3u + 1u] * centered[1] +
                    g_mag_matrix[row * 3u + 2u] * centered[2]);
            }
        }

        applyMotionGate(now, gyr);

        /* VQF itself runs on a uniform 100 Hz grid. If the main loop was
         * delayed, fill short gaps using the last measured angular rate. */
        /* 补步只延续滤波器状态，不代表新增实测样本，也不生成额外采样时间戳。 */
        if (g_have_last_gyr &&
            (g_pending_missed != 0u || g_gap_prediction_steps != 0u))
        {
            uint32_t catchup = g_pending_missed + g_gap_prediction_steps;
            if (catchup > IMU_MAX_CATCHUP_STEPS)
                catchup = IMU_MAX_CATCHUP_STEPS;
            while (catchup-- != 0u)
            {
                g_vqf.updateGyr(g_last_gyr);
                g_vqf.updateAcc(acc);
                g_status.filter_step_count++;
            }
        }
        g_gap_prediction_steps = 0u;

        mag_is_new = g_have_last_mag ? 0u : 1u;
        for (i = 0u; i < 3u; ++i)
        {
            if (!g_have_last_mag || g_status.raw_mag[i] != g_last_raw_mag[i])
                mag_is_new = 1u;
        }

        g_vqf.updateGyr(gyr);
        g_vqf.updateAcc(acc);
        if (mag_is_new)
        {
            for (i = 0u; i < 3u; ++i)
                g_last_raw_mag[i] = g_status.raw_mag[i];
            g_have_last_mag = 1u;
        }
        else
        {
            g_status.mag_duplicate_count++;
        }

        /* JY901B does not expose a documented DRDY/sequence counter. Feed
         * the latest magnetic observation on a conservative, uniform 20 Hz
         * grid instead of pretending every 100 Hz I2C read is a new sample. */
        if ((int32_t)(sample_cycles - g_next_mag_update_cycles) >= 0)
        {
            uint32_t mag_period_cycles =
                (SystemCoreClock / 1000u) * IMU_MAG_PERIOD_MS;
            g_vqf.updateMag(mag);
            g_status.mag_update_count++;
            g_next_mag_update_cycles = sample_cycles + mag_period_cycles;
        }
        g_status.filter_step_count++;
        updatePreciseYaw(gyr, sample_time_us);
        for (i = 0u; i < 3u; ++i)
            g_last_gyr[i] = gyr[i];
        g_have_last_gyr = 1u;

        g_status.sample_count++;
        g_status.last_update_ms = now;
        g_status.valid = 1u;
        updateOutput();
        processing_cycles = DWT->CYCCNT - processing_start_cycles;
        g_status.processing_time_us =
            (float)processing_cycles * 1000000.0f / (float)SystemCoreClock;
        if (g_status.processing_time_us > g_status.max_processing_time_us)
            g_status.max_processing_time_us = g_status.processing_time_us;
        return;
    }

    now_cycles = DWT->CYCCNT;
    if (g_retry_pending)
    {
        if ((int32_t)(now_cycles - g_next_sample_cycles) < 0)
            return;
        g_retry_pending = 0u;
        g_schedule_late_cycles = 0u;
        missed = 0u;
    }
    else
    {
        uint32_t primask;
        uint8_t requests;
        uint32_t tick_cycles;

        primask = __get_PRIMASK();
        __disable_irq();
        requests = g_sample_requests;
        tick_cycles = g_sample_tick_cycles;
        g_sample_requests = 0u;
        /* Read 'now' after latching the timer timestamp while TIM2 is
         * masked. Previously TIM2 could interrupt between an earlier
         * CYCCNT read and this snapshot, making tick_cycles newer than
         * now_cycles. Unsigned subtraction then looked like one complete
         * 2^32-cycle (59.65 s at 72 MHz) scheduling delay. */
        now_cycles = DWT->CYCCNT;
        if (!primask) __enable_irq();
        if (requests == 0u)
            return;
        g_schedule_late_cycles = now_cycles - tick_cycles;
        missed = (uint32_t)(requests - 1u);
    }
    if (missed != 0u)
    {
        g_status.timing_overrun = 1u;
        g_status.overrun_count += missed;
    }
    g_pending_missed = missed;
    g_i2c_start_cycles = now_cycles;
    g_io_state = IMU_IO_IN_FLIGHT;
    start_status = HAL_I2C_Mem_Read_IT(
        &hi2c1, (uint16_t)(g_status.addr7 << 1), JY_REG_AX,
        I2C_MEMADD_SIZE_8BIT, g_async_raw, IMU_RAW_BYTES);
    if (start_status != HAL_OK)
    {
        if (start_status == HAL_BUSY)
            g_status.i2c_start_busy_count++;
        recordI2cError(HAL_I2C_GetError(&hi2c1));
        g_io_state = IMU_IO_ERROR;
    }
}

extern "C" uint8_t ImuVqf_IsIoBusy(void)
{
    return (g_io_state == IMU_IO_IN_FLIGHT) ? 1u : 0u;
}

extern "C" void HAL_I2C_MemRxCpltCallback(I2C_HandleTypeDef *hi2c)
{
    if (hi2c != 0 && hi2c->Instance == I2C1 &&
        g_io_state == IMU_IO_IN_FLIGHT)
    {
        g_i2c_end_cycles = DWT->CYCCNT;
        g_io_state = IMU_IO_READY;
    }
}

extern "C" void HAL_I2C_ErrorCallback(I2C_HandleTypeDef *hi2c)
{
    if (hi2c != 0 && hi2c->Instance == I2C1 &&
        g_io_state == IMU_IO_IN_FLIGHT)
    {
        g_i2c_end_cycles = DWT->CYCCNT;
        recordI2cError(HAL_I2C_GetError(hi2c));
        g_io_state = IMU_IO_ERROR;
    }
}

extern "C" void ImuVqf_GetStatus(ImuVqfStatus *out)
{
    if (out != 0)
    {
        g_status.integration_bias_rads[0] = g_integration_bias_rads[0];
        g_status.integration_bias_rads[1] = g_integration_bias_rads[1];
        g_status.integration_bias_rads[2] = g_integration_bias_rads[2];
        *out = g_status;
    }
}

extern "C" uint64_t ImuVqf_GetTimeUs(void)
{
    return moduleClockNowUs();
}
