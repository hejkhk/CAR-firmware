#ifndef WIFI_POLICY_H
#define WIFI_POLICY_H
#include <stdint.h>
/* Normal-mode wireless allow-list, independent of transport/UI. */
uint8_t WifiPolicy_Allowed(uint8_t cmd,const uint8_t *p,uint16_t n,uint8_t fresh);
uint8_t WifiPolicy_Envelope(const uint8_t *p,uint16_t n,uint64_t now);
#endif
