#ifndef ODOMETRY_PORT_H
#define ODOMETRY_PORT_H
#include <stdint.h>
#include "odometry_ekf.h"
void Odometry_Init(void);
void Odometry_Start(void);
uint8_t Odometry_Configure(const uint8_t *p,uint16_t n);
uint16_t Odometry_Telemetry(uint8_t *p);
/* Atomic, read-only task-context API; no USB/PC required. Check return and epoch.
 * An epoch change starts a new local frame; never join disjoint segments. */
uint8_t Odometry_GetSnapshot(OdomSnapshot *out,uint8_t *reason);
/* Check the published pose epoch against the commissioned route profile. */
uint8_t Odometry_RouteReady(uint64_t epoch);
void Odometry_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp);
void Odometry_CanTx(uint8_t address,uint32_t serial,uint64_t stamp);
void Odometry_CanCancelled(uint8_t address,uint32_t serial,uint64_t stamp);
void Odometry_Invalidate(void);
#endif
