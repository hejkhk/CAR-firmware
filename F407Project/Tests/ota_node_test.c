/* Actual production OtaNode and VehicleWire, deterministic HAL/DMA model; no hardware I/O. */
#include "main.h"
#include "vehicle_app.h"
#include "vehicle_wire.h"
#include "FreeRTOS.h"
#include "task.h"
#include <string.h>
uint32_t tests_run,failure_line;
uint32_t baseline_late_hello_failed,baseline_begin_6001_failed;
extern unsigned boot_window_test(void);
#define CHECK(x) do {tests_run++;if(!(x)){failure_line=__LINE__;return (int)__LINE__;}}while(0)
UART_HandleTypeDef huart2,huart3;
static DMA_HandleTypeDef dma2,dma3;
static DMA_Stream_TypeDef stream2,stream3;
static uint32_t tick,boot_ready,due,boot_delay,write_delay,abort_calls,abort_receive_calls,rx_calls,tx_calls,hello_tx,write_tx,release_irq,heartbeats;
static uint8_t *rx_memory;
static uint16_t rx_capacity,frame_size;
static uint8_t frame[64],pending,active,scenario,target_node,fail_abort,fail_rx_abort,fail_rx_dma,fail_tx,remote_sub,remote_status;
static uint32_t critical_depth;
static void deliver(void){
 if(pending&&active&&(int32_t)(tick-due)>=0){
  memcpy(rx_memory,frame,frame_size);dma2.Instance->NDTR=dma3.Instance->NDTR=rx_capacity-frame_size;pending=0;
 }
}
uint32_t HAL_GetTick(void){deliver();return tick;}
void vTaskDelay(TickType_t n){tick+=n;deliver();}
void vPortEnterCritical(void){critical_depth++;}
void vPortExitCritical(void){critical_depth--;}
void VehicleApp_Heartbeat(unsigned id){(void)id;heartbeats++;}
HAL_StatusTypeDef HAL_UART_Abort(UART_HandleTypeDef *h){
 abort_calls++;active=0;pending=0;if(fail_abort&&abort_calls==1){h->ErrorCode=0xA1;return HAL_ERROR;}return HAL_OK;
}
HAL_StatusTypeDef HAL_UART_AbortReceive(UART_HandleTypeDef *h){
 abort_receive_calls++;active=0;if(fail_rx_abort){h->ErrorCode=0xA2;return HAL_BUSY;}return HAL_OK;
}
HAL_StatusTypeDef HAL_UART_Receive_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n){
 rx_calls++;if(fail_rx_dma){h->ErrorCode=0xA3;return HAL_ERROR;}
 rx_memory=p;rx_capacity=n;h->hdmarx->Instance->NDTR=n;active=1;return HAL_OK;
}
HAL_StatusTypeDef HAL_UART_Transmit(UART_HandleTypeDef *h,const uint8_t *p,uint16_t n,uint32_t timeout){
 uint8_t payload[24],sub=p[6],response_cmd=0xE1,response_seq=p[3];uint16_t length;
 (void)n;(void)timeout;tx_calls++;if(sub==1)hello_tx++;else write_tx++;
 if(fail_tx){h->ErrorCode=0xA4;return HAL_TIMEOUT;}
 if(pending)return HAL_OK;
 memset(payload,0,sizeof(payload));
 if(sub==1){
  if(scenario==1||(int32_t)(tick-boot_ready)<0)return HAL_OK;
  memset(payload,0,sizeof(payload));payload[1]=1;payload[2]=target_node;payload[3]=1;
  VW_P32(payload+4,0x08002000);VW_P32(payload+8,0xDC00);VW_P32(payload+20,0xEF4016);length=24;
  if(scenario==2)length=23;if(scenario==3)payload[2]^=3;if(scenario==4)payload[3]=2;
  if(scenario==5)VW_P32(payload+4,0x08004000);if(scenario==6)VW_P32(payload+8,0xDB00);
  if(scenario==7)VW_P32(payload+20,0xEF4017);if(scenario==8)payload[0]=3;
  if(scenario==9)response_cmd=0xE2;if(scenario==10)payload[1]=0x40;
  if(scenario==11)response_seq++;if(scenario==12)length=1;
 }else{
  payload[0]=sub==remote_sub?remote_status:0;payload[1]=sub;length=scenario==14?3:2;
  if(scenario==15)return HAL_OK;
 }
 frame_size=VW_Encode(frame,response_cmd,response_seq,payload,length);
 if(scenario==13)frame[frame_size-1]^=1;
 due=tick+(sub==1?0:write_delay);pending=1;deliver();return HAL_OK;
}
void HAL_NVIC_DisableIRQ(IRQn_Type irq){(void)irq;release_irq=0;}
void HAL_NVIC_ClearPendingIRQ(IRQn_Type irq){(void)irq;}
void HAL_NVIC_EnableIRQ(IRQn_Type irq){(void)irq;release_irq=1;}
void HAL_GPIO_WritePin(GPIO_TypeDef *gpio,uint16_t pin,GPIO_PinState state){
 (void)gpio;if((pin==IMU_NRST_Pin||pin==ARM_NRST_Pin)&&state==GPIO_PIN_SET)boot_ready=tick+boot_delay;
}
#include "../Core/Src/ota_node.c"
static void reset_fixture(void){
 if(owner)OtaNode_Release();memset(&huart2,0,sizeof(huart2));memset(&huart3,0,sizeof(huart3));
 memset(&dma2,0,sizeof(dma2));memset(&dma3,0,sizeof(dma3));memset(&stream2,0,sizeof(stream2));memset(&stream3,0,sizeof(stream3));
 huart2.Instance=USART2;huart3.Instance=USART3;dma2.Instance=&stream2;dma3.Instance=&stream3;huart2.hdmarx=&dma2;huart3.hdmarx=&dma3;
 tick=100;boot_ready=0;due=0;boot_delay=0;write_delay=0;abort_calls=abort_receive_calls=rx_calls=tx_calls=hello_tx=write_tx=0;
 release_irq=heartbeats=critical_depth=0;rx_memory=0;rx_capacity=frame_size=0;pending=active=scenario=0;target_node=1;
 fail_abort=fail_rx_abort=fail_rx_dma=fail_tx=remote_sub=remote_status=0;
}
static int begin(void){uint8_t metadata[12];VW_P32(metadata,512);VW_P32(metadata+4,0x12345678);VW_P32(metadata+8,2026102003);return OtaNode_Begin(target_node,metadata);}
#if OTA_NODE_DIAGNOSTICS_SUPPORTED
int main(void){
 uint8_t d[32],first[32],command=0x42;unsigned i;uint32_t detail_bits[6]={1,2,4,8,16,32},write_limits[4]={8000,12000,12000,6000};
 OtaNode_GetDiagnostics(d);CHECK(d[0]==0&&d[1]==0x46&&d[2]==1&&d[4]==0);
 reset_fixture();CHECK(begin());CHECK(OtaNode_Owns(1)&&hello_tx==1&&write_tx==1);
 OtaNode_GetDiagnostics(d);CHECK(d[3]==1&&d[4]==4&&d[5]==0&&d[6]==0x40&&d[7]==0&&VW_U16(d+14)==6);CHECK(d[8]==d[9]&&d[10]==0xE1&&d[11]==0x40&&VW_U16(d+12)==2&&VW_U32(d+16)==10);
 CHECK(OtaNode_Command(&command,1));OtaNode_GetDiagnostics(d);CHECK(d[4]==6&&d[5]==0&&d[6]==0x42);OtaNode_Release();OtaNode_GetDiagnostics(d);CHECK((VW_U16(d+14)&8)&&release_irq&&!OtaNode_Owns(1)&&critical_depth==0);
 reset_fixture();target_node=2;CHECK(begin());OtaNode_GetDiagnostics(d);CHECK(d[3]==2&&OtaNode_Owns(2));OtaNode_Release();
 reset_fixture();fail_abort=1;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==1&&d[5]==1&&d[6]==0x40&&VW_U32(d+28)==0xA1&&VW_U32(d+24)==HAL_ERROR&&(VW_U16(d+14)&9)==9);
 reset_fixture();fail_rx_abort=1;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==3&&d[5]==1&&d[6]==1&&VW_U32(d+28)==0xA2&&hello_tx==0);
 reset_fixture();fail_rx_dma=1;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==3&&d[5]==2&&VW_U32(d+28)==0xA3&&hello_tx==0);
 reset_fixture();fail_tx=1;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==3&&d[5]==3&&VW_U32(d+28)==0xA4&&hello_tx==1);
 reset_fixture();scenario=1;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==3&&d[5]==4&&VW_U32(d+20)==1000&&hello_tx==7&&VW_U32(d+16)==0&&heartbeats>=1000);
 for(i=0;i<6;i++){
  reset_fixture();scenario=(uint8_t)(i+2);CHECK(!begin());OtaNode_GetDiagnostics(d);
  CHECK(d[4]==3&&d[5]==5&&VW_U32(d+24)==detail_bits[i]&&(VW_U16(d+14)&15)==15&&write_tx==0);
 }
 reset_fixture();scenario=8;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==3&&d[5]==6&&d[7]==3&&VW_U32(d+24)==3);
 reset_fixture();scenario=10;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[5]==7&&d[11]==0x40&&VW_U16(d+12)==24);
 reset_fixture();scenario=12;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[5]==7&&d[11]==0xFF&&VW_U16(d+12)==1);
 for(i=0;i<3;i++){
  reset_fixture();scenario=(uint8_t)(i==0?9:(i==1?11:13));CHECK(!begin());OtaNode_GetDiagnostics(d);
  CHECK(d[5]==4&&VW_U32(d+16)>0&&hello_tx==7);CHECK(i==2?!(VW_U16(d+14)&2):(VW_U16(d+14)&2));
 }
 reset_fixture();boot_delay=680;CHECK(begin());CHECK(hello_tx==7&&write_tx==1);OtaNode_GetDiagnostics(d);CHECK(d[5]==0);OtaNode_Release();
 reset_fixture();boot_delay=681;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==3&&d[5]==4&&hello_tx==7&&write_tx==0);
 reset_fixture();remote_sub=0x40;remote_status=6;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==4&&d[5]==6&&d[7]==6&&d[6]==0x40&&write_tx==1);
 memcpy(first,d,32);OtaNode_Release();OtaNode_GetDiagnostics(d);CHECK(!memcmp(first,d,32));
 fail_abort=fail_rx_abort=fail_rx_dma=fail_tx=remote_sub=remote_status=scenario=0;CHECK(begin());OtaNode_GetDiagnostics(d);CHECK(d[5]==0&&!(VW_U16(d+14)&9)&&d[4]==4);
 remote_sub=0x42;remote_status=6;CHECK(!OtaNode_Command(&command,1));OtaNode_GetDiagnostics(first);CHECK(first[4]==6&&first[5]==6);
 command=0x44;remote_status=0;CHECK(OtaNode_Command(&command,1));OtaNode_GetDiagnostics(d);CHECK(!memcmp(first,d,32));OtaNode_Release();OtaNode_GetDiagnostics(d);CHECK(!memcmp(first,d,14)&&VW_U16(d+14)==(VW_U16(first+14)|8)&&!memcmp(first+16,d+16,16));
 reset_fixture();scenario=14;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==4&&d[5]==7&&VW_U32(d+24)==2&&write_tx==1);
 reset_fixture();write_delay=5999;CHECK(begin());OtaNode_GetDiagnostics(d);CHECK(d[5]==0&&VW_U32(d+20)==5999&&write_tx==1);OtaNode_Release();
 reset_fixture();write_delay=6001;CHECK(begin());OtaNode_GetDiagnostics(d);CHECK(d[5]==0&&VW_U32(d+20)==6001&&write_tx==1);OtaNode_Release();
 reset_fixture();write_delay=54999;CHECK(begin());OtaNode_GetDiagnostics(d);CHECK(d[5]==0&&VW_U32(d+20)==54999&&write_tx==1);OtaNode_Release();
 reset_fixture();write_delay=55000;CHECK(!begin());OtaNode_GetDiagnostics(d);CHECK(d[4]==4&&d[5]==4&&VW_U32(d+20)==55000&&write_tx==1);
 for(i=0;i<4;i++){
  reset_fixture();CHECK(begin());command=(uint8_t)(0x41+i);write_delay=write_limits[i]-1;
  CHECK(OtaNode_Command(&command,1));OtaNode_GetDiagnostics(d);
  CHECK(d[4]==5+i&&d[5]==0&&write_tx==2&&VW_U32(d+20)==write_limits[i]-1);OtaNode_Release();
  reset_fixture();CHECK(begin());command=(uint8_t)(0x41+i);write_delay=write_limits[i];
  CHECK(!OtaNode_Command(&command,1));OtaNode_GetDiagnostics(d);
  CHECK(d[4]==5+i&&d[5]==4&&write_tx==2&&VW_U32(d+20)==write_limits[i]);OtaNode_Release();
  reset_fixture();CHECK(begin());scenario=15;command=(uint8_t)(0x41+i);
  CHECK(!OtaNode_Command(&command,1));OtaNode_GetDiagnostics(d);
  CHECK(d[4]==5+i&&d[5]==4&&write_tx==2&&VW_U32(d+20)==write_limits[i]);OtaNode_Release();
 }
 reset_fixture();tick=0xFFFFFF80u;boot_delay=680;CHECK(begin());CHECK(hello_tx==7&&write_tx==1);OtaNode_Release();
 CHECK(!boot_window_test());CHECK(critical_depth==0);return 0;
}
#else
/* Old-source baseline runs the same HAL model and actual old exchange;
 * no new getter or simulated diagnostic result is injected. */
int main(void){
 int slow_ok,late_ok;
 reset_fixture();CHECK(begin());CHECK(hello_tx==1&&write_tx==1);OtaNode_Release();CHECK(release_irq);
 reset_fixture();write_delay=5999;CHECK(begin());CHECK(write_tx==1);OtaNode_Release();
 reset_fixture();write_delay=6001;slow_ok=begin();baseline_begin_6001_failed=(uint32_t)!slow_ok;OtaNode_Release();
 reset_fixture();boot_delay=680;late_ok=begin();baseline_late_hello_failed=(uint32_t)!late_ok;OtaNode_Release();
 (void)boot_window_test();
 CHECK(slow_ok&&late_ok);return 0;
}
#endif
