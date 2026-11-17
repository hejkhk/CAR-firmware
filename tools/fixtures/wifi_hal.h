#ifndef WIFI_TEST_HAL_H
#define WIFI_TEST_HAL_H
#include <stdint.h>
#include <string.h>
#define GPIOB ((void*)1)
#define GPIO_PIN_0 1u
#define GPIO_PIN_1 2u
#define GPIO_PIN_SET 1
#define GPIO_PIN_RESET 0
#define USART1 ((void*)2)
#define HAL_OK 0
#define HAL_UART_RXEVENT_IDLE 1
typedef struct {void *Instance;} UART_HandleTypeDef;
extern UART_HandleTypeDef huart1;
extern uint32_t fake_ms;
extern unsigned resets,low,delivered,completed,writes,selector,tx_error,rx_error,rx_event;
extern uint8_t tx[600];
extern uint16_t tx_length;
uint32_t HAL_GetTick(void);
void HAL_Delay(unsigned ms);
int HAL_GPIO_ReadPin(void *gpio,unsigned pin);
void HAL_GPIO_WritePin(void *gpio,unsigned pin,int value);
int HAL_UART_DeInit(UART_HandleTypeDef *h);
int HAL_UART_Abort(UART_HandleTypeDef *h);
int HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n);
int HAL_UARTEx_ReceiveToIdle_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n);
int HAL_UARTEx_GetRxEventType(UART_HandleTypeDef *h);
void F103Link_UsbRxBytes(const uint8_t *p,uint32_t n);
void F103Link_UsbTxComplete(void);
void VehicleApp_UsbReset(void);
void WifiPort_TxComplete(void);
#define __HAL_RCC_DMA2_CLK_DISABLE() ((void)0)
/* Keep the production memory barrier in the ARM model. */
#define __DMB() __dmb(0xf)
#endif
