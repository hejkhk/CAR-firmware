#include "ota_node.h"
#include "main.h"
#include <string.h>
#include "vehicle_wire.h"
#include "vehicle_app.h"
#include "FreeRTOS.h"
#include "task.h"
extern UART_HandleTypeDef huart2,huart3;
static volatile uint8_t owner;
static uint8_t seq;
static uint8_t loader_rx[256];
uint8_t OtaNode_Owns(uint8_t node){return owner==node;}
static UART_HandleTypeDef *uart(void){return owner==1?&huart3:&huart2;}
static int exchange(const uint8_t *p,uint16_t n,uint8_t *hello) {
 uint8_t tx[272],b;uint16_t bytes,pos=0,end;uint32_t start;VW_Parser parser;VW_Message m;UART_HandleTypeDef *h=uart();
 memset(&parser,0,sizeof(parser));seq++;bytes=VW_Encode(tx,0x60,seq,p,n);
 /* Preserve DMA reception while the low-priority storage task is preempted.
  * Byte-at-a-time polling at 1 Mbaud can overrun the one-byte UART data register. */
 if(HAL_UART_AbortReceive(h)!=HAL_OK)return 0;
 __HAL_UART_CLEAR_OREFLAG(h);
 if(HAL_UART_Receive_DMA(h,loader_rx,sizeof(loader_rx))!=HAL_OK)return 0;
 if(HAL_UART_Transmit(h,tx,bytes,100)!=HAL_OK)return 0;
 start=HAL_GetTick();
 while((uint32_t)(HAL_GetTick()-start)<6000){
  VehicleApp_Heartbeat(HB_STORAGE);
  end=(uint16_t)((sizeof(loader_rx)-__HAL_DMA_GET_COUNTER(h->hdmarx))%sizeof(loader_rx));
  if(pos==end){vTaskDelay(1);continue;}
  b=loader_rx[pos];pos=(uint16_t)((pos+1)%sizeof(loader_rx));
  if(VW_Feed(&parser,b,&m)&&m.cmd==0xE1&&m.seq==seq&&m.len>=2&&m.data[1]==p[0]){
   if(p[0]==1){if(m.len!=24||m.data[0]||m.data[2]!=owner||m.data[3]!=1||VW_U32(m.data+4)!=0x08002000||VW_U32(m.data+8)!=0xDC00||VW_U32(m.data+20)!=0xEF4016)return 0;if(hello)memcpy(hello,m.data,24);return 1;}
   return m.len==2&&m.data[0]==0;
  }
 }
 return 0;
}
void OtaNode_Release(void){
 IRQn_Type irq;if(!owner)return;irq=owner==1?USART3_IRQn:USART2_IRQn;
 (void)HAL_UART_Abort(uart());HAL_NVIC_ClearPendingIRQ(irq);HAL_NVIC_EnableIRQ(irq);owner=0;
}
int OtaNode_Begin(uint8_t node,const uint8_t *metadata){
 uint8_t p[13],hello=1;UART_HandleTypeDef *h;
 if(node<1||node>2||owner)return 0;owner=node;vTaskDelay(pdMS_TO_TICKS(3));h=uart();
 if(HAL_UART_Abort(h)!=HAL_OK){OtaNode_Release();return 0;}
 HAL_NVIC_DisableIRQ(node==1?USART3_IRQn:USART2_IRQn);
 HAL_GPIO_WritePin(GPIOC,node==1?IMU_BOOT0_Pin:ARM_BOOT0_Pin,GPIO_PIN_RESET);
 HAL_GPIO_WritePin(GPIOC,node==1?IMU_NRST_Pin:ARM_NRST_Pin,GPIO_PIN_RESET);vTaskDelay(pdMS_TO_TICKS(20));
 HAL_GPIO_WritePin(GPIOC,node==1?IMU_NRST_Pin:ARM_NRST_Pin,GPIO_PIN_SET);vTaskDelay(pdMS_TO_TICKS(80));
 __HAL_UART_CLEAR_OREFLAG(h);
 if(!exchange(&hello,1,0)){OtaNode_Release();return 0;}
 p[0]=0x40;memcpy(p+1,metadata,12);
 if(!exchange(p,13,0)){OtaNode_Release();return 0;}return 1;
}
int OtaNode_Command(const uint8_t *p,uint16_t n){return owner&&exchange(p,n,0);}
