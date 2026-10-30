#ifndef __IMU_VQF_H
#define __IMU_VQF_H

#include "main.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define IMU_VQF_DEFAULT_ADDR7       0x50u
#define IMU_VQF_SAMPLE_PERIOD_MS    10u

typedef struct
{
    uint8_t enabled;
    uint8_t valid;
    uint8_t rest_detected;
    uint8_t motion_hint_fresh;
    uint8_t vehicle_moving;
    uint8_t i2c_fault;
    uint8_t timing_overrun;
    uint8_t addr7;
    uint8_t use_magnetometer;
    uint8_t mag_disturbed;
    uint8_t effective_fusion_mode;
    uint8_t rest_bias_locked;
    uint8_t integration_bias_ready;

    uint32_t last_update_ms;
    uint32_t sample_count;
    uint32_t read_fail_count;
    uint32_t overrun_count;
    uint32_t filter_step_count;
    uint32_t mag_update_count;
    uint32_t mag_duplicate_count;
    uint32_t yaw_gap_reject_count;
    uint32_t timer_tick_count;
    uint32_t last_i2c_error;
    uint32_t i2c_berr_count;
    uint32_t i2c_arlo_count;
    uint32_t i2c_af_count;
    uint32_t i2c_timeout_count;
    uint32_t i2c_other_error_count;
    uint32_t i2c_start_busy_count;
    uint64_t sample_time_us;

    int16_t raw_acc[3];
    int16_t raw_gyr[3];
    int16_t raw_mag[3];
    float acc_mps2[3];
    float nav_yaw_rads;
    float level_acc_mps2[3]; /* yaw-free, gravity-compensated navigation acceleration */
    float gyr_rads[3];
    float quat_wxyz[4];
    float roll_rad;
    float pitch_rad;
    float yaw_rad;
    float yaw_unwrapped_rad;
    float bias_rads[3];
    float bias_sigma_rads;
    float vehicle_vx_mps;
    float vehicle_wz_rads;
    float gyro_scale[3];
    float measured_sample_period_ms;
    float i2c_read_time_us;
    float schedule_late_us;
    float max_sample_gap_ms;
    float integration_bias_rads[3];
    float processing_time_us;
    float max_processing_time_us;
    float max_i2c_read_time_us;
    float max_schedule_late_us;
} ImuVqfStatus;

/* Call after I2C1 has been initialized. Sampling starts immediately. */
void ImuVqf_Init(uint8_t addr7);
void ImuVqf_TimerTick(void);
void ImuVqf_Process(void);
uint8_t ImuVqf_IsIoBusy(void);
void ImuVqf_SetEnabled(uint8_t enabled);
void ImuVqf_SetAddress(uint8_t addr7);
void ImuVqf_Reset(void);
void ImuVqf_ZeroOrientation(void);
void ImuVqf_SetFusionMode(uint8_t use_magnetometer);
uint8_t ImuVqf_SetGyroScale(const float scale[3]);
void ImuVqf_SetMagCalibration(const float offset[3], const float matrix[9]);

/*
 * Supply wheel odometry whenever it is available. A fresh non-zero motion
 * hint prevents very slow real rotation from being learned as gyro bias.
 */
void ImuVqf_SetVehicleMotion(float vx_mps, float wz_rads,
                             uint16_t validity_ms);

void ImuVqf_GetStatus(ImuVqfStatus *out);

/* Monotonic module time at the call instant. Unlike sample_time_us in the
 * status block, this advances between IMU samples and is used to align the
 * F103 clock with the F407 clock. */
uint64_t ImuVqf_GetTimeUs(void);

#ifdef __cplusplus
}
#endif

#endif
