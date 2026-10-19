#ifndef CHASSIS_H
#define CHASSIS_H

#include "motor_can.h"
#include <stdbool.h>
#include <stdint.h>

void Chassis_Init(void);
MotorCAN_Result_t Chassis_StartWheelRPM(const float rpm[4],uint8_t acceleration);
MotorCAN_Result_t Chassis_SetWheelRPM(const float rpm[4],uint8_t acceleration);
MotorCAN_Result_t Chassis_SetDifferentialRPM(float left_rpm,
                                              float right_rpm,
                                              uint8_t acceleration);
MotorCAN_Result_t Chassis_Forward(float rpm);
MotorCAN_Result_t Chassis_Backward(float rpm);
MotorCAN_Result_t Chassis_RotateLeft(float rpm);
MotorCAN_Result_t Chassis_RotateRight(float rpm);
MotorCAN_Result_t Chassis_Stop(void);
MotorCAN_Result_t Chassis_EmergencyStop(void);
MotorCAN_Result_t Chassis_Enable(bool enabled);
MotorCAN_Result_t Chassis_ClearFaults(void);
MotorCAN_Result_t Chassis_SetCommandEcho(bool enabled);
MotorCAN_Result_t Chassis_MoveRelative(uint8_t acceleration,
                                       uint16_t rpm,
                                       uint32_t pulses,
                                       bool forward);

#endif
