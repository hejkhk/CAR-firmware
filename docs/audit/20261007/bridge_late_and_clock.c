#include "arm_link.c"
#include "vehicle_wire.c"
#include "pps_core.c"
UART_HandleTypeDef huart2;
volatile uint32_t tests_run,failures;
static uint64_t simulated;
static uint32_t tick_step;
static PpsOutputSnapshot output;
static ArmTelemetry sent;
static unsigned sends;static int queue_full;
uint64_t VehicleTime_NowUs(void){uint64_t now=simulated;simulated+=tick_step;return now;}
void PpsOutput_Get(PpsOutputSnapshot *p){*p=output;}
uint8_t OtaNode_Owns(uint8_t n){return 0;}
uint8_t VehicleApp_LeaseActive(void){return 0;}
QueueHandle_t xQueueGenericCreateStatic(UBaseType_t l,UBaseType_t z,uint8_t *b,StaticQueue_t *s,uint8_t t){return (QueueHandle_t)s;}
BaseType_t xQueueGenericReset(QueueHandle_t q,BaseType_t n){return pdPASS;}
BaseType_t xQueueGenericSend(QueueHandle_t q,const void *p,TickType_t t,BaseType_t pos){if(queue_full)return errQUEUE_FULL;if(q==telemetry_queue){memcpy(&sent,p,sizeof(sent));sends++;}return pdPASS;}
BaseType_t xQueueReceive(QueueHandle_t q,void *p,TickType_t t){return pdFALSE;}
HAL_StatusTypeDef HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,const uint8_t *p,uint16_t n){return HAL_OK;}
HAL_StatusTypeDef HAL_UART_AbortTransmit(UART_HandleTypeDef *h){return HAL_OK;}
HAL_StatusTypeDef HAL_UART_AbortReceive(UART_HandleTypeDef *h){return HAL_OK;}
HAL_StatusTypeDef HAL_UARTEx_ReceiveToIdle_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n){return HAL_OK;}
HAL_UART_RxEventTypeTypeDef HAL_UARTEx_GetRxEventType(UART_HandleTypeDef *h){return HAL_UART_RXEVENT_HT;}
#define CHECK(x) do{tests_run++;if(!(x))failures++;}while(0)
static void make_record(VW_Message *m,uint32_t seq,uint64_t local){
 uint8_t *p;m->cmd=0xD1;m->len=40;p=m->data;memset(p,0,40);p[0]=1;p[1]=1;p[2]=0x20;p[3]=8;
 VW_P32(p+4,seq);VW_P64(p+8,local);VW_P64(p+16,42);VW_P32(p+24,1);
 p[32]=0xC5;p[33]=1;p[34]=0x20;p[35]=1;p[36]=16;p[37]=10;p[38]=(uint8_t)(0xC5+1+0x20+1+16+10);p[39]=0x5C;
}

volatile uint32_t observed[6];
int main(void) {
 VW_Message m;
 ArmLink_Init();memset(&status,0,sizeof(status));
 recover=0;tx_busy=0;stop_requested=0;head=tail=0;pending=1;pending_seq=7;started_us=1000000;
 simulated=1104500;next_discover=next_sync=next_poll=next_mode=2000000;
 memset(&m,0,sizeof(m));m.cmd=0xD0;m.seq=7;m.len=16;m.data[1]=1;m.data[2]=1;m.data[3]=6;
 VW_P64(m.data+4,42);VW_P32(m.data+12,7);status.boot_id=42;
 head=VW_Encode(rx_ring,m.cmd,m.seq,m.data,m.len);
 ArmLink_Process();
 observed[0]=status.online;observed[1]=status.timeouts;observed[2]=pending;
 CHECK(!status.online&&status.timeouts==1);
 /* TS-01: parsing updates last_sync_us using a later clock than entry now. */
 memset(&status,0,sizeof(status));memset(&parser,0,sizeof(parser));PpsFit_Reset(&arm_pps);
 status.online=1;status.boot_id=42;status.offset_us=5000;good_sync=2;
 last_sync_us=900000;last_local_sync=905000;recover=0;stop_requested=0;tx_busy=0;
 head=tail=0;simulated=1000100;pending=2;pending_seq=42;started_us=1000000;
 next_discover=next_sync=next_poll=next_mode=2000000;
 {uint8_t p[26];memset(p,0,sizeof(p));p[1]=2;VW_P64(p+2,started_us);
 VW_P64(p+10,1005045);VW_P64(p+18,1005055);head=VW_Encode(rx_ring,0xD0,42,p,26);}
 tick_step=10;ArmLink_Process();tick_step=0;
 observed[3]=(uint32_t)last_sync_us;observed[4]=status.synced;observed[5]=good_sync;
 CHECK(status.synced==1&&good_sync==3);
 return failures;
}
