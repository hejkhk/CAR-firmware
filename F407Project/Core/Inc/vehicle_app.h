#ifndef VEHICLE_APP_H
#define VEHICLE_APP_H
#include <stdint.h>
enum { APP_OK=0, APP_INVALID=1, APP_LOCKED=2, APP_OFFLINE=3, APP_BUSY=4,
 APP_UNSUPPORTED=5, APP_IO_ERROR=6, APP_NOT_READY=7 };
enum { APP_NORMAL=0, APP_DEBUG=1, APP_MAINTENANCE=2 };
enum { HB_MOTOR=0, HB_GATEWAY, HB_ARM, HB_STORAGE, HB_DIAG, HB_COUNT };
uint8_t VehicleApp_Healthy(void);
void VehicleApp_Init(void);
void VehicleApp_Start(void);
void VehicleApp_Heartbeat(unsigned id);
void VehicleApp_Fatal(uint32_t reason);
void VehicleApp_Stop(void);
void VehicleApp_UsbReset(void);
uint8_t VehicleApp_Mode(void);
/* DEBUG策略已经排在读请求之前；不表示驱动已回读确认。 */
uint8_t VehicleApp_OdometryEchoReady(void);
uint8_t VehicleApp_LeaseActive(void);
uint8_t VehicleApp_ValidateConfig(const uint8_t *p,uint16_t n);
uint8_t VehicleApp_LegacyAllowed(const uint8_t *p,uint16_t n);
/* Invoked ONLY by the legacy gateway task; return nonzero if consumed. */
uint8_t VehicleApp_Command(uint8_t cmd,uint8_t seq,const uint8_t *p,uint16_t n);
void VehicleApp_GatewayTick(void);
void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp);
void VehicleApp_Reply(uint8_t seq,const uint8_t *p,uint16_t n);
#endif
