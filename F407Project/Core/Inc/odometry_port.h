#ifndef ODOMETRY_PORT_H
#define ODOMETRY_PORT_H
#include <stdint.h>
void Odometry_Init(void);
void Odometry_Start(void);
uint8_t Odometry_Configure(const uint8_t *p,uint16_t n);
uint16_t Odometry_Telemetry(uint8_t *p);
void Odometry_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp);
void Odometry_CanTx(uint8_t address,uint32_t serial,uint64_t stamp);
void Odometry_CanCancelled(uint8_t address,uint32_t serial,uint64_t stamp);
void Odometry_Invalidate(void);
#endif
