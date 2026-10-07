#ifndef ARM_MOTOR_H
#define ARM_MOTOR_H
#include <stdint.h>
#define ARM_QUERY_COUNT 21u
extern const uint8_t arm_queries[ARM_QUERY_COUNT];
uint8_t ArmMotor_Length(uint8_t function);
uint8_t ArmMotor_Valid(const uint8_t *p,uint16_t n);
uint8_t ArmMotor_ReadOnly(const uint8_t *p,uint16_t n);
uint8_t ArmMotor_Command(uint8_t *out,uint8_t node,uint8_t fn);
#endif
