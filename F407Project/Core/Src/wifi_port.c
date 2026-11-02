#include "wifi_port.h"
#include "wifi_core.h"
#include "wifi_policy.h"
#include "vehicle_app.h"
#include "f103_link.h"
#include <string.h>
extern UART_HandleTypeDef huart1;
static WifiCore core;
static uint8_t selected,started,locked;static volatile uint8_t failed,tx_busy;
static uint8_t rx_dma[512],ring[2048],tx_dma[WIFI_FRAME_MAX];
static volatile uint16_t head,tail;static uint16_t rx_pos;
uint8_t WifiPort_Selected(void){return selected;}
void WifiPort_Select(void){
 /* Floating PB0 is deterministically USB through the configured pulldown.
  * Selection is boot-latched. No live transport migration/control carryover. */
 HAL_Delay(10);selected=HAL_GPIO_ReadPin(GPIOB,GPIO_PIN_0)==GPIO_PIN_SET;
 if(!selected){HAL_GPIO_WritePin(GPIOB,GPIO_PIN_1,GPIO_PIN_RESET);HAL_UART_DeInit(&huart1);__HAL_RCC_DMA2_CLK_DISABLE();}
}
static uint8_t write_uart(const uint8_t *p,uint16_t n){
 if(tx_busy||!n||n>sizeof(tx_dma))return 0;
 memcpy(tx_dma,p,n);tx_busy=1;
 if(HAL_UART_Transmit_DMA(&huart1,tx_dma,n)!=HAL_OK){tx_busy=0;failed=1;return 0;}return 1;
}
static void reset(uint8_t low){HAL_GPIO_WritePin(GPIOB,GPIO_PIN_1,low?GPIO_PIN_RESET:GPIO_PIN_SET);}
static void received(uint8_t b){F103Link_UsbRxBytes(&b,1);}
static void session(uint8_t up){(void)up;VehicleApp_UsbReset();}
static void sent(void){F103Link_UsbTxComplete();}
void WifiPort_Start(void){
 WifiOps ops={write_uart,reset,received,session,sent};if(!selected)return;
 head=tail=rx_pos=0;tx_busy=failed=locked=0;WifiCore_Init(&core,&ops,HAL_GetTick());
 if(HAL_UARTEx_ReceiveToIdle_DMA(&huart1,rx_dma,sizeof(rx_dma))!=HAL_OK)failed=1;
 started=1;
}
void WifiPort_Tick(void){
 unsigned budget=512;if(!selected||!started||locked)return;
 /* Runtime selector changes stop this session and require reboot; never open USB concurrently. */
 if(HAL_GPIO_ReadPin(GPIOB,GPIO_PIN_0)!=GPIO_PIN_SET){locked=1;reset(1);VehicleApp_UsbReset();return;}
 if(failed){
  failed=0;VehicleApp_UsbReset();HAL_UART_Abort(&huart1);tx_busy=0;head=tail=rx_pos=0;
  WifiCore_Fault(&core,HAL_GetTick());
  if(HAL_UARTEx_ReceiveToIdle_DMA(&huart1,rx_dma,sizeof(rx_dma))!=HAL_OK)failed=1;
 }
 WifiCore_Tick(&core,HAL_GetTick());
 while(budget--&&tail!=head){uint8_t b=ring[tail];tail=(uint16_t)((tail+1)%sizeof(ring));WifiCore_Byte(&core,b);}
}
uint8_t WifiPort_Send(const uint8_t *p,uint16_t n){return started&&!locked&&!failed&&WifiCore_Send(&core,p,n);}
uint8_t WifiPort_Allowed(uint8_t c,const uint8_t *p,uint16_t n,uint8_t f){return !locked&&WifiPolicy_Allowed(c,p,n,f);}
uint8_t WifiPort_Envelope(const uint8_t *p,uint16_t n,uint64_t now){return !locked&&WifiPolicy_Envelope(p,n,now);}
static void push(uint16_t from,uint16_t to){
 while(from<to){uint16_t next=(uint16_t)((head+1)%sizeof(ring));if(next==tail){failed=1;return;}ring[head]=rx_dma[from++];head=next;}
}
void WifiPort_RxEvent(UART_HandleTypeDef *h,uint16_t n){
 if(!started||!selected||h->Instance!=USART1||!n||n>sizeof(rx_dma))return;
 if(n==sizeof(rx_dma)&&rx_pos==0&&HAL_UARTEx_GetRxEventType(h)==HAL_UART_RXEVENT_IDLE)return;
 if(n>=rx_pos)push(rx_pos,n);else{push(rx_pos,sizeof(rx_dma));push(0,n);}
 rx_pos=n==sizeof(rx_dma)?0:n;
}
void WifiPort_TxComplete(void){tx_busy=0;}
void WifiPort_Error(void){failed=1;}
