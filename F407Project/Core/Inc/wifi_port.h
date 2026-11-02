#ifndef WIFI_PORT_H
#define WIFI_PORT_H
#include "stm32f4xx_hal.h"
void WifiPort_Select(void);
void WifiPort_Start(void);
void WifiPort_Tick(void);
uint8_t WifiPort_Selected(void);
uint8_t WifiPort_Send(const uint8_t *,uint16_t);
uint8_t WifiPort_Allowed(uint8_t,const uint8_t *,uint16_t,uint8_t);
uint8_t WifiPort_Envelope(const uint8_t *,uint16_t,uint64_t);
void WifiPort_RxEvent(UART_HandleTypeDef *,uint16_t);
void WifiPort_TxComplete(void);
void WifiPort_Error(void);
#endif
