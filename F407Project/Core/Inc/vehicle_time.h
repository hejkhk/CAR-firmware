#ifndef VEHICLE_TIME_H
#define VEHICLE_TIME_H
#include <stdint.h>
void VehicleTime_Init(void);
void VehicleTime_Overflow(void);
uint64_t VehicleTime_NowUs(void);
#endif
