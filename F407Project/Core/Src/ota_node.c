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
/* 诊断只由存储任务更新；网关查询用短临界区复制，首次失败保留到下一次 BEGIN。 */
static uint8_t diagnostics[32]={0,0x46,1};
static void diagnostic_publish(const uint8_t *d){
 taskENTER_CRITICAL();if(!(VW_U16(diagnostics+14)&1u))memcpy(diagnostics,d,32);taskEXIT_CRITICAL();
}
static void diagnostic_stage(uint8_t *d,uint8_t stage,uint8_t command){
 memset(d,0,32);d[1]=0x46;d[2]=1;d[3]=owner;d[4]=stage;d[6]=command;d[7]=0xFF;
 diagnostic_publish(d);
}
static int diagnostic_fail(uint8_t *d,uint8_t error,uint32_t detail,UART_HandleTypeDef *h,uint32_t start){
 d[5]=error;VW_P16(d+14,(uint16_t)(VW_U16(d+14)|1u));VW_P32(d+20,HAL_GetTick()-start);
 VW_P32(d+24,detail);VW_P32(d+28,h->ErrorCode);diagnostic_publish(d);return 0;
}
void OtaNode_GetDiagnostics(uint8_t out[32]){
 taskENTER_CRITICAL();memcpy(out,diagnostics,32);taskEXIT_CRITICAL();
}
uint8_t OtaNode_Owns(uint8_t node){return owner==node;}
static UART_HandleTypeDef *uart(void){return owner==1?&huart3:&huart2;}
static uint8_t command_stage(uint8_t command){
 switch(command){case 1:return 3;case 0x40:return 4;case 0x41:return 5;case 0x42:return 6;case 0x43:return 7;case 0x44:return 8;default:return 0;}
}
/* 远端允许每次 NOR 就绪等待 3s，不代表整个命令只能等待 3s：
 * BEGIN: 元数据换 bank 擦除+两次提交最多 9s，候选 14 扇区最多 42s；加余量 55s。
 * CHUNK: 最大 251B，跨页最多两次编程共 6s，留 8s；VERIFY/ACTIVATE 含 CRC 读取
 * 和最多 9s 元数据提交，留 12s。必须与 PC 事务及 Boot 完成后空闲窗口配套。
 * 这些只是等待预算；超时不取消芯片内部操作，也绝不重放写命令。 */
static uint32_t command_timeout(uint8_t command){
 switch(command){case 1:return 1000u;case 0x40:return 55000u;case 0x41:return 8000u;case 0x42:case 0x43:return 12000u;default:return 6000u;}
}
static int exchange(const uint8_t *p,uint16_t n,uint8_t *hello) {
 uint8_t tx[272],b,d[32];uint16_t bytes,pos=0,end,flags;uint32_t start,now,next_retry=100,detail;
 VW_Parser parser;VW_Message m;UART_HandleTypeDef *h=uart();HAL_StatusTypeDef hal;
 diagnostic_stage(d,command_stage(p[0]),p[0]);start=HAL_GetTick();
 memset(&parser,0,sizeof(parser));seq++;d[8]=seq;bytes=VW_Encode(tx,0x60,seq,p,n);diagnostic_publish(d);
 /* Preserve DMA reception while the low-priority storage task is preempted.
  * Byte-at-a-time polling at 1 Mbaud can overrun the one-byte UART data register. */
 hal=HAL_UART_AbortReceive(h);if(hal!=HAL_OK)return diagnostic_fail(d,1,(uint32_t)hal,h,start);
 __HAL_UART_CLEAR_OREFLAG(h);
 hal=HAL_UART_Receive_DMA(h,loader_rx,sizeof(loader_rx));if(hal!=HAL_OK)return diagnostic_fail(d,2,(uint32_t)hal,h,start);
 hal=HAL_UART_Transmit(h,tx,bytes,100);if(hal!=HAL_OK)return diagnostic_fail(d,3,(uint32_t)hal,h,start);
 start=HAL_GetTick();
 while((uint32_t)(HAL_GetTick()-start)<command_timeout(p[0])){
  VehicleApp_Heartbeat(HB_STORAGE);now=HAL_GetTick()-start;
  end=(uint16_t)((sizeof(loader_rx)-__HAL_DMA_GET_COUNTER(h->hdmarx))%sizeof(loader_rx));
  if(pos==end){
   /* 仅 HELLO 是可重放的只读请求：同序号、同 DMA，最多重发六次。
    * 兼容节点启动晚于固定 80ms；BEGIN/CHUNK/VERIFY/ACTIVATE 一律不重发。 */
   if(p[0]==1&&next_retry<=600u&&now>=next_retry){
    hal=HAL_UART_Transmit(h,tx,bytes,100);if(hal!=HAL_OK)return diagnostic_fail(d,3,(uint32_t)hal,h,start);
    next_retry+=100u;
   }
   vTaskDelay(1);continue;
  }
  b=loader_rx[pos];pos=(uint16_t)((pos+1)%sizeof(loader_rx));
  VW_P32(d+16,VW_U32(d+16)+1u);VW_P16(d+14,(uint16_t)(VW_U16(d+14)|4u));
  if(VW_Feed(&parser,b,&m)){
   flags=(uint16_t)(VW_U16(d+14)|2u);VW_P16(d+14,flags);d[9]=m.seq;d[10]=m.cmd;
   d[11]=m.len>=2?m.data[1]:0xFF;d[7]=m.len?m.data[0]:0xFF;VW_P16(d+12,m.len);
   if(m.cmd!=0xE1||m.seq!=seq)continue;
   if(m.len<2||m.data[1]!=p[0])return diagnostic_fail(d,7,1,h,start);
   if(m.data[0])return diagnostic_fail(d,6,m.data[0],h,start);
   if(p[0]==1){
    detail=m.len!=24?1u:0u;
    if(m.len==24){
     if(m.data[2]!=owner)detail|=2u;if(m.data[3]!=1)detail|=4u;
     if(VW_U32(m.data+4)!=0x08002000)detail|=8u;
     if(VW_U32(m.data+8)!=0xDC00)detail|=16u;
     if(VW_U32(m.data+20)!=0xEF4016)detail|=32u;
    }
    if(detail)return diagnostic_fail(d,5,detail,h,start);
    if(hello)memcpy(hello,m.data,24);
   }else if(m.len!=2)return diagnostic_fail(d,7,2,h,start);
   VW_P32(d+20,HAL_GetTick()-start);VW_P32(d+28,h->ErrorCode);diagnostic_publish(d);return 1;
  }
 }
 return diagnostic_fail(d,4,0,h,start);
}
void OtaNode_Release(void){
 IRQn_Type irq;if(!owner)return;irq=owner==1?USART3_IRQn:USART2_IRQn;
 (void)HAL_UART_Abort(uart());HAL_NVIC_ClearPendingIRQ(irq);HAL_NVIC_EnableIRQ(irq);owner=0;
 taskENTER_CRITICAL();VW_P16(diagnostics+14,(uint16_t)(VW_U16(diagnostics+14)|8u));taskEXIT_CRITICAL();
}
int OtaNode_Begin(uint8_t node,const uint8_t *metadata){
 uint8_t p[13],hello=1,d[32];uint32_t start;UART_HandleTypeDef *h;HAL_StatusTypeDef hal;
 if(node<1||node>2||owner)return 0;
 taskENTER_CRITICAL();memset(diagnostics,0,32);diagnostics[1]=0x46;diagnostics[2]=1;taskEXIT_CRITICAL();
 owner=node;diagnostic_stage(d,1,0x40);start=HAL_GetTick();vTaskDelay(pdMS_TO_TICKS(3));h=uart();
 hal=HAL_UART_Abort(h);if(hal!=HAL_OK){diagnostic_fail(d,1,(uint32_t)hal,h,start);OtaNode_Release();return 0;}
 diagnostic_stage(d,2,0x40);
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
