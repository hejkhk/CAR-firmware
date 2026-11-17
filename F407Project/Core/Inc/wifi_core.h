#ifndef WIFI_CORE_H
#define WIFI_CORE_H
#include <stdint.h>
#define WIFI_FRAME_MAX 520
#define WIFI_TIMED_RX 1
typedef enum {
 WIFI_FAULT_EXTERNAL, WIFI_FAULT_AT_TIMEOUT, WIFI_FAULT_PROMPT_TIMEOUT,
 WIFI_FAULT_SEND_TIMEOUT, WIFI_FAULT_CLOSE_TIMEOUT, WIFI_FAULT_AT_ERROR,
 WIFI_FAULT_UNEXPECTED_READY, WIFI_FAULT_BUSY_CLOSE, WIFI_FAULT_IPD,
 WIFI_FAULT_LINE_OVERFLOW, WIFI_FAULT_UART, WIFI_FAULT_RX_OVERFLOW,
 WIFI_FAULT_RX_EVENTS, WIFI_FAULT_PAYLOAD_TIMEOUT, WIFI_FAULT_COUNT
} WifiFault;
/* Debugger-visible counters, not a new wire protocol. Times are HAL milliseconds. */
typedef struct {
 uint32_t faults[WIFI_FAULT_COUNT],last_fault_ms,soft_closes;
 uint32_t send_batches,send_bytes,send_started_ms,last_send_ms,max_send_ms;
 uint8_t last_fault,last_phase,last_step;
} WifiDiagnostics;
/* AT normal-length mode: arbitrary binary data (including +++) is never an escape. */
typedef struct {
 uint8_t (*write)(const uint8_t *,uint16_t);void (*reset)(uint8_t asserted);
 void (*received)(uint8_t);void (*session)(uint8_t up);void (*sent)(void);
} WifiOps;
typedef struct {
 WifiOps ops;uint32_t deadline,now,errors,sessions;uint16_t line_len,ipd_left,tx_len;
 uint8_t phase,step,owner,ipd_owner,connected,announced,tx_pending,drop_client;
 char line[128];uint8_t tx[WIFI_FRAME_MAX];
 WifiDiagnostics diag;
} WifiCore;
void WifiCore_Init(WifiCore *w,const WifiOps *ops,uint32_t now);
void WifiCore_Fault(WifiCore *w,uint32_t now);
void WifiCore_FaultReason(WifiCore *w,uint32_t now,WifiFault reason);
void WifiCore_Tick(WifiCore *w,uint32_t now);
void WifiCore_Byte(WifiCore *w,uint8_t byte);
/* received_ms is the UART RX callback time, never the later task-processing time. */
void WifiCore_Receive(WifiCore *w,uint8_t byte,uint32_t received_ms,uint32_t now);
uint8_t WifiCore_Send(WifiCore *w,const uint8_t *p,uint16_t n);
#endif
