#ifndef BOOT_PORT_H
#define BOOT_PORT_H
#include "boot_engine.h"
#if defined(BOOT_F407)
#include "stm32f4xx.h"
#define B_APP_ADDRESS 0x08020000u
#define B_APP_CAPACITY 0x20000u
#else
#include "stm32f1xx.h"
#define B_APP_ADDRESS 0x08002000u
#define B_APP_CAPACITY 0xDC00u
#endif
extern const B_Layout B_LAYOUT;
int B_PortInit(void);
void B_Jump(void);
int B_UartRead(uint8_t *byte,uint32_t timeout_ms);
int B_UartWrite(const uint8_t *data,uint32_t length);
uint32_t B_Millis(void);
void B_Reset(void);
#endif
