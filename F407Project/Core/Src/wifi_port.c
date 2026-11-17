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
/* One timestamp per published UART span, not per byte (64 * 8 bytes).
 * UART/DMA RX IRQs are serialized at the same configured priority. */
#define RX_MARKS 64u
typedef struct {uint32_t ms;uint16_t end;} RxMark;
static RxMark marks[RX_MARKS];
static volatile uint8_t mark_head,mark_tail;
static volatile uint32_t rx_bytes,rx_peak,rx_mark_peak,rx_overflows,rx_mark_overflows;
static volatile uint32_t rx_max_process_delay_ms;
static volatile uint8_t failure_reason;
static void fail(WifiFault reason){if(!failed){failure_reason=(uint8_t)reason;failed=1;}}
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
 if(HAL_UART_Transmit_DMA(&huart1,tx_dma,n)!=HAL_OK){tx_busy=0;fail(WIFI_FAULT_UART);return 0;}return 1;
}
static void reset(uint8_t low){HAL_GPIO_WritePin(GPIOB,GPIO_PIN_1,low?GPIO_PIN_RESET:GPIO_PIN_SET);}
static void received(uint8_t b){F103Link_UsbRxBytes(&b,1);}
static void session(uint8_t up){(void)up;VehicleApp_UsbReset();}
static void sent(void){F103Link_UsbTxComplete();}
void WifiPort_Start(void){
 WifiOps ops={write_uart,reset,received,session,sent};if(!selected)return;
 head=tail=rx_pos=0;mark_head=mark_tail=0;tx_busy=failed=locked=0;
 rx_bytes=rx_peak=rx_mark_peak=rx_overflows=rx_mark_overflows=rx_max_process_delay_ms=0;
 WifiCore_Init(&core,&ops,HAL_GetTick());
 if(HAL_UARTEx_ReceiveToIdle_DMA(&huart1,rx_dma,sizeof(rx_dma))!=HAL_OK)fail(WIFI_FAULT_UART);
 started=1;
}
void WifiPort_Tick(void){
 unsigned budget=512;if(!selected||!started||locked)return;
 /* Runtime selector changes stop this session and require reboot; never open USB concurrently. */
 if(HAL_GPIO_ReadPin(GPIOB,GPIO_PIN_0)!=GPIO_PIN_SET){locked=1;reset(1);VehicleApp_UsbReset();return;}
 if(failed){
  WifiFault reason=(WifiFault)failure_reason;
  VehicleApp_UsbReset();HAL_UART_Abort(&huart1);tx_busy=0;
  head=tail=rx_pos=0;mark_head=mark_tail=0;failed=0;
  WifiCore_FaultReason(&core,HAL_GetTick(),reason);
  if(HAL_UARTEx_ReceiveToIdle_DMA(&huart1,rx_dma,sizeof(rx_dma))!=HAL_OK)fail(WIFI_FAULT_UART);
  return;
 }
 /* Drain received events BEFORE checking wall-clock timeout. A late event still
  * fails in WifiCore_Receive; backlog cannot silently extend the AT deadline.
  * Do not send a new AT command until old input is consumed. */
 while(budget--&&mark_tail!=mark_head&&!failed){
  uint32_t at,now,age;uint16_t end;uint8_t b;
  __DMB();at=marks[mark_tail].ms;end=marks[mark_tail].end;
  b=ring[tail];tail=(uint16_t)((tail+1)%sizeof(ring));
  if(tail==end){__DMB();mark_tail=(uint8_t)((mark_tail+1)%RX_MARKS);}
  now=HAL_GetTick();age=now-at;if(age>rx_max_process_delay_ms)rx_max_process_delay_ms=age;
  WifiCore_Receive(&core,b,at,now);
 }
 if(!failed&&mark_tail==mark_head)WifiCore_Tick(&core,HAL_GetTick());
}
uint8_t WifiPort_Send(const uint8_t *p,uint16_t n){return started&&!locked&&!failed&&WifiCore_Send(&core,p,n);}
uint8_t WifiPort_Allowed(uint8_t c,const uint8_t *p,uint16_t n,uint8_t f){return !locked&&WifiPolicy_Allowed(c,p,n,f);}
uint8_t WifiPort_Envelope(const uint8_t *p,uint16_t n,uint64_t now){return !locked&&WifiPolicy_Envelope(p,n,now);}
static void push(uint16_t from,uint16_t to,uint32_t at){
 uint16_t used=(uint16_t)((head+sizeof(ring)-tail)%sizeof(ring));
 uint16_t length=(uint16_t)(to-from);uint8_t next;
 if(!length||failed)return;
 if(length>=sizeof(ring)-used){rx_overflows++;fail(WIFI_FAULT_RX_OVERFLOW);return;}
 next=(uint8_t)((mark_head+1)%RX_MARKS);
 if(next==mark_tail){rx_mark_overflows++;fail(WIFI_FAULT_RX_EVENTS);return;}
 while(from<to){ring[head]=rx_dma[from++];head=(uint16_t)((head+1)%sizeof(ring));}
 marks[mark_head].ms=at;marks[mark_head].end=head;
 __DMB();mark_head=next;rx_bytes+=length;
 used=(uint16_t)(used+length);if(used>rx_peak)rx_peak=used;
 used=(uint16_t)((mark_head+RX_MARKS-mark_tail)%RX_MARKS);if(used>rx_mark_peak)rx_mark_peak=used;
}
void WifiPort_RxEvent(UART_HandleTypeDef *h,uint16_t n){
 uint32_t at=HAL_GetTick();
 if(!started||!selected||h->Instance!=USART1||!n||n>sizeof(rx_dma))return;
 if(n==sizeof(rx_dma)&&rx_pos==0&&HAL_UARTEx_GetRxEventType(h)==HAL_UART_RXEVENT_IDLE)return;
 if(n>=rx_pos)push(rx_pos,n,at);else{push(rx_pos,sizeof(rx_dma),at);push(0,n,at);}
 rx_pos=n==sizeof(rx_dma)?0:n;
}
void WifiPort_TxComplete(void){tx_busy=0;}
void WifiPort_Error(void){fail(WIFI_FAULT_UART);}
