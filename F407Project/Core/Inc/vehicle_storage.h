#ifndef VEHICLE_STORAGE_H
#define VEHICLE_STORAGE_H
#include <stdint.h>
typedef struct { uint32_t jedec, capacity, errors, generation, staged_bytes, image_size; uint8_t ready, busy, image_verified, backend; } VehicleStorage_Status;
uint8_t VehicleStorage_BootConfirmed(void);
void VehicleStorage_Init(void);
void VehicleStorage_Task(void *arg);
void VehicleStorage_GetStatus(VehicleStorage_Status *out);
uint16_t VehicleStorage_GetConfig(uint8_t *out);
uint8_t VehicleStorage_Request(uint8_t seq,const uint8_t *p,uint16_t n);
void VehicleStorage_SpiComplete(uint8_t error);
#endif
