#ifndef WIFI_CORE_H
#define WIFI_CORE_H
#include <stdint.h>
#define WIFI_FRAME_MAX 520
/* AT normal-length mode: arbitrary binary data (including +++) is never an escape. */
typedef struct {
 uint8_t (*write)(const uint8_t *,uint16_t);void (*reset)(uint8_t asserted);
 void (*received)(uint8_t);void (*session)(uint8_t up);void (*sent)(void);
} WifiOps;
typedef struct {
 WifiOps ops;uint32_t deadline,now,errors,sessions;uint16_t line_len,ipd_left,tx_len;
 uint8_t phase,step,owner,ipd_owner,connected,announced,tx_pending,drop_client;
 char line[128];uint8_t tx[WIFI_FRAME_MAX];
} WifiCore;
void WifiCore_Init(WifiCore *w,const WifiOps *ops,uint32_t now);
void WifiCore_Fault(WifiCore *w,uint32_t now);
void WifiCore_Tick(WifiCore *w,uint32_t now);
void WifiCore_Byte(WifiCore *w,uint8_t byte);
uint8_t WifiCore_Send(WifiCore *w,const uint8_t *p,uint16_t n);
#endif
