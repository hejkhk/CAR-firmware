#include "chassis.h"
#include "config.h"

static const uint8_t g_motor_addresses[4] =
{
    MOTOR_ID_LEFT_1,
    MOTOR_ID_LEFT_2,
    MOTOR_ID_RIGHT_1,
    MOTOR_ID_RIGHT_2
};

static bool Chassis_SignedRpmValid(float rpm)
{
    return (rpm == rpm) && (rpm >= -MOTOR_MAX_RPM) && (rpm <= MOTOR_MAX_RPM);
}

static float Chassis_Abs(float value)
{
    return (value < 0.0f) ? -value : value;
}

/* 顺序固定为左前1、左后2、右后3、右前4；符号是实际驱动DIR，不猜安装方向。 */
static MotorCAN_Result_t Chassis_WheelRPM(const float rpm[4],uint8_t acceleration,bool start)
{
 MotorCAN_SpeedTarget_t target[4];uint8_t i;
 if(!rpm||acceleration>200u)return MOTOR_CAN_INVALID_ARGUMENT;
 for(i=0;i<4;i++) {
  if(!Chassis_SignedRpmValid(rpm[i]))return MOTOR_CAN_INVALID_ARGUMENT;
  target[i].address=g_motor_addresses[i];target[i].direction=rpm[i]<0?1u:0u;
  target[i].acceleration=acceleration;target[i].rpm=Chassis_Abs(rpm[i]);
 }
 return start ? MotorCAN_StartSpeedTargets(target,4u) : MotorCAN_QueueSpeedTargets(target,4u);
}
MotorCAN_Result_t Chassis_SetWheelRPM(const float rpm[4],uint8_t acceleration)
{
 return Chassis_WheelRPM(rpm,acceleration,false);
}
MotorCAN_Result_t Chassis_StartWheelRPM(const float rpm[4],uint8_t acceleration)
{
 return Chassis_WheelRPM(rpm,acceleration,true);
}
void Chassis_Init(void)
{
    /* Deliberately sends no command: power-up is motion-safe. */
}

MotorCAN_Result_t Chassis_SetDifferentialRPM(float left_rpm,
                                              float right_rpm,
                                              uint8_t acceleration)
{
    MotorCAN_SpeedTarget_t targets[4];
    uint8_t left_direction;
    uint8_t right_direction;

    if (!Chassis_SignedRpmValid(left_rpm) || !Chassis_SignedRpmValid(right_rpm) ||
        (acceleration > 200u))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }

    left_direction = (left_rpm >= 0.0f) ? MOTOR_LEFT_FORWARD_DIR :
                     (uint8_t)(1u - MOTOR_LEFT_FORWARD_DIR);
    right_direction = (right_rpm >= 0.0f) ? MOTOR_RIGHT_FORWARD_DIR :
                      (uint8_t)(1u - MOTOR_RIGHT_FORWARD_DIR);

    targets[0].address = MOTOR_ID_LEFT_1;
    targets[0].direction = left_direction;
    targets[0].acceleration = acceleration;
    targets[0].rpm = Chassis_Abs(left_rpm);
    targets[1] = targets[0];
    targets[1].address = MOTOR_ID_LEFT_2;

    targets[2].address = MOTOR_ID_RIGHT_1;
    targets[2].direction = right_direction;
    targets[2].acceleration = acceleration;
    targets[2].rpm = Chassis_Abs(right_rpm);
    targets[3] = targets[2];
    targets[3].address = MOTOR_ID_RIGHT_2;

    return MotorCAN_QueueSpeedTargets(targets, 4u);
}

MotorCAN_Result_t Chassis_Forward(float rpm)
{
    return Chassis_SetDifferentialRPM(Chassis_Abs(rpm), Chassis_Abs(rpm),
                                      MOTOR_DEFAULT_ACCELERATION);
}

MotorCAN_Result_t Chassis_Backward(float rpm)
{
    return Chassis_SetDifferentialRPM(-Chassis_Abs(rpm), -Chassis_Abs(rpm),
                                      MOTOR_DEFAULT_ACCELERATION);
}

MotorCAN_Result_t Chassis_RotateLeft(float rpm)
{
    return Chassis_SetDifferentialRPM(-Chassis_Abs(rpm), Chassis_Abs(rpm),
                                      MOTOR_DEFAULT_ACCELERATION);
}

MotorCAN_Result_t Chassis_RotateRight(float rpm)
{
    return Chassis_SetDifferentialRPM(Chassis_Abs(rpm), -Chassis_Abs(rpm),
                                      MOTOR_DEFAULT_ACCELERATION);
}

MotorCAN_Result_t Chassis_Stop(void)
{
    return Chassis_SetDifferentialRPM(0.0f, 0.0f, MOTOR_DEFAULT_ACCELERATION);
}

MotorCAN_Result_t Chassis_EmergencyStop(void)
{
    return MotorCAN_DisableNow(g_motor_addresses, 4u, true);
}

MotorCAN_Result_t Chassis_Enable(bool enabled)
{
    return MotorCAN_EnableMotors(g_motor_addresses, 4u, enabled);
}

MotorCAN_Result_t Chassis_ClearFaults(void)
{
    return MotorCAN_ClearStates(g_motor_addresses, 4u);
}

MotorCAN_Result_t Chassis_SetCommandEcho(bool enabled)
{
    return MotorCAN_SetCommandEcho(g_motor_addresses, 4u, enabled);
}

MotorCAN_Result_t Chassis_MoveRelative(uint8_t acceleration,
                                       uint16_t rpm,
                                       uint32_t pulses,
                                       bool forward)
{
    MotorCAN_PositionTarget_t targets[4];
    uint8_t left_direction;
    uint8_t right_direction;
    uint8_t index;

    if ((acceleration > 200u) || (rpm > (uint16_t)MOTOR_MAX_RPM))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }

    left_direction = forward ? MOTOR_LEFT_FORWARD_DIR :
                     (uint8_t)(1u - MOTOR_LEFT_FORWARD_DIR);
    right_direction = forward ? MOTOR_RIGHT_FORWARD_DIR :
                      (uint8_t)(1u - MOTOR_RIGHT_FORWARD_DIR);

    for (index = 0u; index < 4u; ++index)
    {
        targets[index].address = g_motor_addresses[index];
        targets[index].direction = (index < 2u) ? left_direction : right_direction;
        targets[index].acceleration = acceleration;
        targets[index].rpm = rpm;
        targets[index].pulses = pulses;
    }
    return MotorCAN_QueueRelativePositions(targets, 4u);
}
