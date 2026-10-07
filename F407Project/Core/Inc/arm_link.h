#ifndef ARM_LINK_H
#define ARM_LINK_H
#include "main.h"
#include <stdint.h>
typedef struct {
 uint64_t boot_id, received_us, sample_us;
 int64_t offset_us;
 uint32_t rtt_us, rx_errors, timeouts, rejected, last_token;
 float q[6], dq[6];
 uint8_t online, synced, homed, faults, result, limits_valid;
 uint8_t pps_source,fresh_mask,home_inputs,node_debug,configured;
 uint32_t pps_accepted,pps_rejected,node_errors,node_timeouts,node_drops,version;
 int32_t pps_rate,pps_residual;
} ArmLink_Status;
void ArmLink_Init(void);
void ArmLink_SetDebug(uint8_t enabled);
uint16_t ArmLink_ReadTelemetry(uint8_t *p);
uint16_t ArmLink_Diagnostics(uint8_t *p);
void ArmLink_Process(void);
void ArmLink_GetStatus(ArmLink_Status *out);
uint8_t ArmLink_SetLimits(const float *lo,const float *hi);
void ArmLink_ClearLimits(void);
uint8_t ArmLink_Target(uint32_t token,uint64_t execute_us,uint32_t duration_ms,const float *q);
uint8_t ArmLink_Home(uint8_t mask);
uint8_t ArmLink_Raw(uint8_t node,const uint8_t *p,uint8_t n);
uint16_t ArmLink_ReadRaw(uint8_t *out);
void ArmLink_Stop(void);
void ArmLink_RxEvent(UART_HandleTypeDef *h,uint16_t n);
void ArmLink_TxComplete(void);
void ArmLink_Error(void);
#endif
