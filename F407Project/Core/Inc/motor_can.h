#ifndef MOTOR_CAN_H
#define MOTOR_CAN_H

#include "main.h"
#include <stdbool.h>
#include <stdint.h>

typedef enum
{
    MOTOR_CAN_OK = 0,
    MOTOR_CAN_NOT_INITIALIZED,
    MOTOR_CAN_INVALID_ARGUMENT,
    MOTOR_CAN_QUEUE_FULL,
    MOTOR_CAN_HAL_ERROR,
    MOTOR_CAN_BUSY /* 暂缓入队，未执行，不是HAL故障。 */
} MotorCAN_Result_t;

typedef struct
{
    uint8_t address;
    uint8_t direction;
    uint8_t acceleration;
    float rpm;
} MotorCAN_SpeedTarget_t;

typedef struct
{
    uint8_t address;
    uint8_t direction;
    uint8_t acceleration;
    uint16_t rpm;
    uint32_t pulses;
} MotorCAN_PositionTarget_t;

typedef struct
{
    uint32_t tx_commands_queued;
    uint32_t tx_frames_submitted;
    uint32_t tx_frames_completed;
    uint32_t tx_queue_full;
    uint32_t tx_hal_errors;
    uint32_t tx_abort_count;
    uint32_t rx_frames;
    uint32_t rx_dropped;
    uint32_t rx_fifo_full;
    uint32_t rx_fifo_overrun;
    uint32_t error_interrupts;
    uint32_t bus_off_count;
    uint32_t restart_count;
    uint32_t safety_stop_count;
    uint32_t last_hal_error;
    uint32_t tx_queries_yielded; /* 尚未发送的只读查询为控制让路 */
    uint16_t tx_queue_used;
    uint16_t tx_queue_peak;
    uint8_t initialized;
    uint8_t listening;
} MotorCAN_Diagnostics_t;

typedef struct
{
    uint32_t ext_id;
    uint8_t dlc;
    uint8_t data[8];
    uint32_t received_ms;
} MotorCAN_RxFrame_t;

MotorCAN_Result_t MotorCAN_Init(CAN_HandleTypeDef *hcan);
void MotorCAN_Process(void);
/* NORMAL临时开/读/关三条原子入队，DEBUG只读；不改变运动授权。 */
MotorCAN_Result_t MotorCAN_QueueOdometry(uint8_t address,uint32_t serial);
void MotorCAN_CancelOdometry(void);

MotorCAN_Result_t MotorCAN_QueueSpeed(uint8_t address, uint8_t direction,
                                      uint8_t acceleration, float rpm);
MotorCAN_Result_t MotorCAN_StartSpeedTargets(const MotorCAN_SpeedTarget_t *targets, uint8_t count);
MotorCAN_Result_t MotorCAN_DisableNow(const uint8_t *addresses, uint8_t count, bool prioritize);
MotorCAN_Result_t MotorCAN_QueueSpeedTargets(const MotorCAN_SpeedTarget_t *targets,
                                             uint8_t count);
MotorCAN_Result_t MotorCAN_QueueRelativePosition(uint8_t address,
                                                 uint8_t direction,
                                                 uint8_t acceleration,
                                                 uint16_t rpm,
                                                 uint32_t pulses);
MotorCAN_Result_t MotorCAN_QueueRelativePositions(const MotorCAN_PositionTarget_t *targets,
                                                  uint8_t count);
MotorCAN_Result_t MotorCAN_SetCommandEcho(const uint8_t *addresses,
                                          uint8_t count, bool enabled);
MotorCAN_Result_t MotorCAN_EnableMotors(const uint8_t *addresses,
                                        uint8_t count, bool enabled);
MotorCAN_Result_t MotorCAN_ClearStates(const uint8_t *addresses, uint8_t count);
MotorCAN_Result_t MotorCAN_StopNow(const uint8_t *addresses,
                                   uint8_t count, bool prioritize);
MotorCAN_Result_t MotorCAN_QueueRawCommand(const uint8_t *command,
                                           uint8_t length);
MotorCAN_Result_t MotorCAN_QueueRawCommandOnId(const uint8_t *command,
                                               uint8_t length,
                                               uint32_t ext_id);

uint16_t MotorCAN_GetQueueFree(void);
uint16_t MotorCAN_YieldQueries(void);
bool MotorCAN_GetLastRxFrame(MotorCAN_RxFrame_t *frame);
bool MotorCAN_PopRxFrame(MotorCAN_RxFrame_t *frame);
void MotorCAN_GetDiagnostics(MotorCAN_Diagnostics_t *diagnostics);
/* Only CAN transport recovery + completed disable transmissions, not physical standstill. */
bool MotorCAN_RecoveryReady(void);

#endif
