#include "arm_link.c"
#include "vehicle_wire.c"
#include "pps_core.c"
UART_HandleTypeDef huart2;
volatile uint32_t tests_run,failures;
static uint64_t simulated;
static PpsOutputSnapshot output;
static ArmTelemetry sent;
static unsigned sends;static int queue_full;
uint64_t VehicleTime_NowUs(void){return simulated;}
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
int main(void){
 VW_Message m;uint64_t mapped=0;unsigned i;uint8_t p[8],diag[44];float q[6]={0};ArmLink_Status snap;
 ArmLink_Init();status.online=1;status.boot_id=42;status.synced=1;status.offset_us=5000;
 simulated=last_sync_us=1000000;
 CHECK(map_time(1004000,1000000,&mapped)==1&&mapped==999000);
 CHECK(map_time(1006000,1000000,&mapped)==0);
 CHECK(map_time(2000000,3000000,&mapped)==0);
 make_record(&m,1,1004000);motor_telemetry(&m,1000000);CHECK(sends==1&&sent.p[2]==1&&VW_U64(sent.p+28)==999000);
 motor_telemetry(&m,1000000);CHECK(sends==1); /* duplicate sequence */
 make_record(&m,2,1004000);VW_P64(m.data+16,43);motor_telemetry(&m,1000000);CHECK(sends==1);
 make_record(&m,2,1004000);m.data[38]^=1;motor_telemetry(&m,1000000);CHECK(sends==1);
 make_record(&m,2,1004000);queue_full=1;motor_telemetry(&m,1000000);CHECK(telemetry_drops==1);queue_full=0;
 for(i=0;i<4;i++)CHECK(PpsFit_Add(&arm_pps,1005000+i*1000000,1000000+i*1000000,1+i,1+i,1050000+i*1000000));
 last_sync_us=simulated=4050000;CHECK(PpsFit_Locked(&arm_pps,simulated));
 CHECK(map_time(4045000,simulated,&mapped)==2&&mapped==4040000);
 make_record(&m,3,4045000);motor_telemetry(&m,simulated);CHECK(sent.p[2]==2&&VW_U64(sent.p+28)==4040000);
 /* Known output faults invalidate precise mapping before new records. */
 output.valid=0;recover=0;pending=2;started_us=simulated;stop_requested=0;ArmLink_Process();CHECK(!PpsFit_Locked(&arm_pps,simulated));
 make_record(&m,4,4045000);motor_telemetry(&m,simulated);CHECK(sent.p[2]==1);
 /* Sync expires: retain raw/source time without claiming aligned sample. */
 simulated=6050000;make_record(&m,5,6054000);motor_telemetry(&m,simulated);CHECK(sent.p[2]==0&&VW_U64(sent.p+28)==0);
 status.configured=0;published_status=status;published_sync_us=last_sync_us;
 CHECK(ArmLink_Target(1,simulated+100000,1000,q)==APP_LOCKED);CHECK(ArmLink_Home(63)==APP_LOCKED);
 p[0]=0xC5;p[1]=1;p[2]=0xF8;p[3]=(uint8_t)(0xC5+1+0xF8);p[4]=0x5C;CHECK(ArmLink_Raw(1,p,5)==APP_LOCKED);
 p[2]=0x20;p[3]=(uint8_t)(0xC5+1+0x20);CHECK(ArmLink_Raw(1,p,5)==APP_OK);
 /* Reboot / backwards local clock clears UART and PPS before reacquisition. */
 memset(&m,0,sizeof(m));m.cmd=0xD0;m.seq=pending_seq=8;m.len=26;m.data[1]=pending=2;started_us=1000000;last_local_sync=9999999;
 VW_P64(m.data+2,started_us);VW_P64(m.data+10,1005000);VW_P64(m.data+18,1005010);receive(&m,1000100);CHECK(!status.synced&&!status.online&&!arm_pps.count);
 published_status.synced=1;published_status.homed=63;published_status.received_us=1;published_sync_us=1;simulated=3000000;ArmLink_GetStatus(&snap);CHECK(!snap.synced&&!snap.homed);
 /* Offline/expired diagnostics must not retain a PPS/freshness claim. */
 status.pps_source=2;status.fresh_mask=63;status.configured=1;offline();
 CHECK(status.pps_source==0&&status.fresh_mask==0&&status.configured==0);
 memset(&published_status,0,sizeof(published_status));published_status.pps_source=2;published_status.fresh_mask=63;
 published_status.online=published_status.synced=1;published_status.received_us=1;published_sync_us=1;
 ArmLink_Diagnostics(diag);CHECK(diag[1]==0&&diag[2]==0);
 return (int)failures;
}
