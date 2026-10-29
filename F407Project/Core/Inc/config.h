#ifndef APP_CONFIG_H
#define APP_CONFIG_H

/* ============================================================
 * F407 application configuration
 * Keep future vehicle/application choices in this file.
 * ============================================================ */

/* F103 VQF boot mode selected by the F407:
 *   0 = 6-axis VQF (default/recommended near motors)
 *   1 = 9-axis VQF (magnetometer enabled with disturbance rejection)
 */
#define VQF_config                         0u

#define F103_JY901B_ADDRESS                0x50u
#define F103_UART_BAUDRATE                 460800u
#define F103_POSE_QUERY_PERIOD_US          20000u
#define F103_TIME_SYNC_MAX_AGE_US          3000000u
#define F103_TIME_SYNC_PERIOD_US           1000000u
#define F103_TIME_SYNC_WARMUP_US           100000u
#define F103_TIME_SYNC_WARMUP_COUNT        3u
#define F103_TIME_SYNC_MAX_RTT_US           5000u
#define F103_TIME_SYNC_MAX_OFFSET_STEP_US   2000u
#define F103_TIME_SYNC_MAX_RTT_REJECTS      3u
#define F103_TRANSACTION_TIMEOUT_US        150000u
#define F103_POSE_STALE_US                 200000u
#define F103_OFFLINE_TIMEOUT_US            500000u

/* Vehicle-motion hint transport to F103.  The future chassis-control layer
 * calls F103Link_SetVehicleMotion() whenever its commanded/estimated vx,wz
 * changes.  F407 refreshes a still-fresh hint every 20 ms; F103 expires it
 * after 150 ms and therefore never treats a stale command as real motion. */
#define F103_MOTION_REFRESH_US               20000u
#define F103_MOTION_HINT_VALIDITY_MS           150u
#define F103_CAP_VEHICLE_MOTION          0x00000040u

/* Minimum F103 protocol contract accepted by this gateway:
 * bit0 = VQF status schema v2, bit1 = 6-axis VQF,
 * bit2 = runtime 9-axis selection, bit5 = time sync with boot_id. */
#define F103_REQUIRED_CAPABILITIES         0x00000027u

/* Four closed-loop stepper drivers on CAN1 (PD0 RX / PD1 TX). */
#define MOTOR_CAN_EXT_ID                   0x00001000u
#define MOTOR_CAN_TX_QUEUE_DEPTH           32u
#define MOTOR_CAN_APP_RX_QUEUE_DEPTH        32u
#define MOTOR_MAX_RPM                      6000.0f
#define MOTOR_DEFAULT_ACCELERATION         100u
#define MOTOR_PC_WATCHDOG_MS                350u

#define MOTOR_ID_LEFT_1                    0x01u
#define MOTOR_ID_LEFT_2                    0x02u
#define MOTOR_ID_RIGHT_1                   0x03u
#define MOTOR_ID_RIGHT_2                   0x04u

/* The right-side motors are mounted in the opposite physical direction. */
#define MOTOR_LEFT_FORWARD_DIR             0u
#define MOTOR_RIGHT_FORWARD_DIR            1u

#if (VQF_config != 0u) && (VQF_config != 1u)
#error "VQF_config must be 0 (6-axis) or 1 (9-axis)"
#endif

#if (MOTOR_CAN_TX_QUEUE_DEPTH < 8u)
#error "MOTOR_CAN_TX_QUEUE_DEPTH must hold two four-motor updates"
#endif

#if (MOTOR_CAN_APP_RX_QUEUE_DEPTH < 8u)
#error "MOTOR_CAN_APP_RX_QUEUE_DEPTH must hold fragmented motor replies"
#endif

#if (MOTOR_LEFT_FORWARD_DIR > 1u) || (MOTOR_RIGHT_FORWARD_DIR > 1u)
#error "Motor forward directions must be 0 or 1"
#endif

#endif

/* NEC remote, PB0 OUT, board output must be 3.3V. Defaults match commissioned PC dirs. */
#define IR_DRIVE_RPM 10.0f
#define IR_MAX_HOLD_US 10000000u

#ifndef APP_ARM_INTERFACE_ENABLED
#define APP_ARM_INTERFACE_ENABLED 0
#endif
