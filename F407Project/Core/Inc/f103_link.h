#ifndef F103_LINK_H
#define F103_LINK_H

#include "main.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    uint8_t valid;
    uint8_t enabled;
    uint8_t fusion_mode;
    uint8_t mag_disturbed;
    uint8_t rest_detected;
    uint8_t timing_overrun;
    uint8_t i2c_fault;
    uint8_t gyro_valid;
    uint8_t accel_valid; /* Only 0x13: real source-time gravity-compensated data. */
    float level_acc_mps2[3];
    uint64_t f103_boot_id;
    uint8_t compact_only; /* 1=只含精简姿态，禁止发布为完整DEBUG缓存 */
    uint32_t sample_count;
    uint32_t read_fail_count;
    uint32_t overrun_count;
    uint64_t f103_sample_time_us;
    uint64_t f407_sample_time_us;
    uint64_t f407_rx_time_us;
    int64_t f103_minus_f407_us;
    uint32_t sync_rtt_us;
    uint32_t generation;
    float quat_wxyz[4];
    float roll_rad;
    float pitch_rad;
    float yaw_rad;
    float yaw_unwrapped_rad;
    float gyro_rads[3];
    float measured_period_ms;
} F103Pose;

uint8_t F103Link_QueueUsb(uint8_t cmd, uint8_t seq, const uint8_t *p, uint16_t n);
uint8_t F103Link_UsbFree(void);
uint8_t F103Link_Wireless(void);
void F103Link_ResetUsb(void);
void F103Link_SetDebugStream(uint8_t enabled);
void F103Link_Init(void);
uint64_t F103Link_BootId(void);
uint16_t F103Link_CompactPose(uint8_t *p);
void F103Link_Process(void);

/* Called by the USB CDC receive/complete callbacks. */
void F103Link_UsbRxBytes(const uint8_t *data, uint32_t length);
void F103Link_UsbTxComplete(void);

/* Thread-safe snapshot. Returns zero until the first valid VQF packet. */
uint8_t F103Link_GetPose(F103Pose *out);

/* Supply the latest chassis motion hint. vx is m/s and wz is rad/s.
 * source_validity_ms describes how long this source sample remains fresh.
 * Pass zero to actively clear the hint.  Command-derived wheel motion is a
 * weak anti-bias-learning hint only; it is not an encoder measurement. */
void F103Link_SetVehicleMotion(float vx_mps, float wz_rads,
                               uint16_t source_validity_ms);

uint64_t F103Link_NowUs(void);

#ifdef __cplusplus
}
#endif

#endif
