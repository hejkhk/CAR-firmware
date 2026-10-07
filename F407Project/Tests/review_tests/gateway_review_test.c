#include "f103_link.c"
#include "pps_core.c"
static PpsOutputSnapshot simulated_output;
void PpsOutput_Get(PpsOutputSnapshot *s) { *s=simulated_output; }
volatile unsigned tests_run, unexpected_stub_calls, failures;
/* Link-only dependencies: no hardware path should execute in this unit test. */
UART_HandleTypeDef huart3;
void ArmLink_Error(void){unexpected_stub_calls++;}
void ArmLink_TxComplete(void){unexpected_stub_calls++;}
void ArmLink_RxEvent(UART_HandleTypeDef *h,uint16_t n){unexpected_stub_calls++;}
uint8_t CDC_Transmit_FS(uint8_t *p,uint16_t n){unexpected_stub_calls++;return 0;}
MotorCAN_Result_t Chassis_ClearFaults(void){unexpected_stub_calls++;return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_EmergencyStop(void){unexpected_stub_calls++;return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_Enable(bool x){unexpected_stub_calls++;return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_SetCommandEcho(bool x){unexpected_stub_calls++;return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_SetDifferentialRPM(float a,float b,uint8_t c){unexpected_stub_calls++;return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_Stop(void){unexpected_stub_calls++;return MOTOR_CAN_OK;}
void Error_Handler(void){unexpected_stub_calls++;}
uint32_t HAL_GetTick(void){unexpected_stub_calls++;return 0;}
void HAL_PWR_EnableBkUpAccess(void){unexpected_stub_calls++;}
HAL_UART_RxEventTypeTypeDef HAL_UARTEx_GetRxEventType(UART_HandleTypeDef *h){unexpected_stub_calls++;return HAL_UART_RXEVENT_IDLE;}
HAL_StatusTypeDef HAL_UARTEx_ReceiveToIdle_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n){unexpected_stub_calls++;return HAL_OK;}
HAL_StatusTypeDef HAL_UART_AbortReceive(UART_HandleTypeDef *h){unexpected_stub_calls++;return HAL_OK;}
HAL_StatusTypeDef HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,const uint8_t *p,uint16_t n){unexpected_stub_calls++;return HAL_OK;}
void MotorCAN_GetDiagnostics(MotorCAN_Diagnostics_t *d){unexpected_stub_calls++;}
uint16_t MotorCAN_GetQueueFree(void){unexpected_stub_calls++;return 0;}
bool MotorCAN_PopRxFrame(MotorCAN_RxFrame_t *f){unexpected_stub_calls++;return false;}
MotorCAN_Result_t MotorCAN_QueueRawCommand(const uint8_t *p,uint8_t n){unexpected_stub_calls++;return MOTOR_CAN_OK;}
MotorCAN_Result_t MotorCAN_QueueRawCommandOnId(const uint8_t *p,uint8_t n,uint32_t id){unexpected_stub_calls++;return MOTOR_CAN_OK;}
uint8_t OtaNode_Owns(uint8_t n){unexpected_stub_calls++;return 0;}
uint8_t VehicleApp_Command(uint8_t c,uint8_t s,const uint8_t *p,uint16_t n){unexpected_stub_calls++;return 0;}
uint8_t VehicleApp_LegacyAllowed(const uint8_t *p,uint16_t n){unexpected_stub_calls++;return 0;}
uint8_t VehicleApp_Mode(void){unexpected_stub_calls++;return 0;}
void VehicleApp_Stop(void){unexpected_stub_calls++;}
static uint64_t simulated_now;
uint64_t VehicleTime_NowUs(void){return simulated_now;}

#define CHECK(x) do { tests_run++; if(!(x)) failures++; } while(0)
int main(void) {
 uint8_t p[26]={0};uint8_t pose[232]={0};ProtocolMessage m;unsigned i;
 g_f103_compatible=1;g_f103_boot_id=42;p[1]=SUB_TIME_SYNC;wr_u64(p+18,42);
 for(i=0;i<3;i++) {
  uint64_t t0=1000000+i*100000;wr_u64(p+2,t0);wr_u64(p+10,t0+5100);
  handle_sync_response(p,26,t0+200);
  CHECK(g_sync_valid==(i==2));
 }
 CHECK(g_clock_offset_us==5000);CHECK(g_sync_rtt_us==200);
 g_pose_payload_valid=1;service_sync_lifetime(4200199,0);CHECK(g_sync_valid);
 service_sync_lifetime(4200200,0);CHECK(!g_sync_valid);CHECK(!g_pose_payload_valid);CHECK(g_sync_good_count==0);
 for(i=0;i<3;i++) {uint64_t t0=5000000+i*100000;wr_u64(p+2,t0);wr_u64(p+10,t0+5100);handle_sync_response(p,26,t0+200);}
 CHECK(g_sync_valid);g_pose_payload_valid=1;service_sync_lifetime(5200300,1);
 CHECK(!g_sync_valid);CHECK(!g_pose_payload_valid);
 g_sync_valid=1;g_sync_good_count=3;g_last_sync_sample_us=6000000;g_pose_payload_valid=1;
 service_sync_lifetime(5999999,0);CHECK(!g_sync_valid);CHECK(!g_pose_payload_valid);
 memset(&m,0,sizeof(m));m.cmd=RSP_JY901B;m.len=26;m.payload[1]=SUB_TIME_SYNC;
 g_transaction_start_us=12345;wr_u64(m.payload+2,12346);CHECK(!uart_message_matches_transaction(TXN_TIME_SYNC,&m));
 wr_u64(m.payload+2,12345);CHECK(uart_message_matches_transaction(TXN_TIME_SYNC,&m));
 m.len=25;CHECK(!uart_message_matches_transaction(TXN_TIME_SYNC,&m));
 g_sync_valid=1;g_sync_good_count=3;g_last_sync_sample_us=7000000;g_f103_boot_id=42;
 wr_u64(p+18,43);wr_u64(p+2,7000000);handle_sync_response(p,26,7000200);
 CHECK(!g_sync_valid);CHECK(!g_f103_compatible);CHECK(g_protocol_info_pending);
 g_f103_compatible=1;g_sync_valid=1;g_clock_offset_us=5000;g_have_f103_epoch_sample=0;
 pose[1]=SUB_VQF_GET;pose[2]=3;wr_u32(pose+8,1);wr_u64(pose+120,9000000);
 update_pose(pose,232,8000000);CHECK(!g_sync_valid);CHECK(!g_pose_payload_valid);
 g_f103_compatible=1;g_f103_boot_id=42;g_sync_valid=1;g_sync_good_count=3;g_last_sync_sample_us=9000000;
 wr_u64(p+18,42);wr_u64(p+2,9000000);wr_u64(p+10,9005000);
 for(i=0;i<3;i++)handle_sync_response(p,26,9010000);
 CHECK(!g_sync_valid);CHECK(g_last_sync_sample_us==0);
 /* New PPS snapshot transaction: echo/schema/length checked before consumption. */
 memset(&m,0,sizeof(m));m.cmd=RSP_JY901B;m.len=44;m.payload[1]=SUB_PPS_CAPTURE;m.payload[2]=1;
 g_transaction_start_us=12345;wr_u64(m.payload+4,12346);
 CHECK(!uart_message_matches_transaction(TXN_PPS_CAPTURE,&m));
 wr_u64(m.payload+4,12345);CHECK(uart_message_matches_transaction(TXN_PPS_CAPTURE,&m));
 m.payload[2]=2;CHECK(!uart_message_matches_transaction(TXN_PPS_CAPTURE,&m));
 m.payload[2]=1;m.len=43;CHECK(!uart_message_matches_transaction(TXN_PPS_CAPTURE,&m));m.len=44;
 PpsFit_Reset(&g_pps);g_f103_boot_id=42;g_f103_compatible=1;g_sync_valid=1;g_clock_offset_us=5000;
 m.payload[3]=1;wr_u64(m.payload+12,42);
 for(i=1;i<=3;i++) {
  uint64_t master=9000000+(uint64_t)i*1000000,local=master+5000+(i-1)*100;
  simulated_output.edge_us=master;simulated_output.sequence=i;simulated_output.valid=1;
  g_pps_query=simulated_output;wr_u32(m.payload+20,i);wr_u64(m.payload+28,local);wr_u64(m.payload+36,local+20000);
  handle_pps_response(m.payload,44,master+21000);
  CHECK(PpsFit_Locked(&g_pps,master+22000)==(i==3));
 }
 g_have_f103_epoch_sample=0;g_pose_payload_valid=0;
 memset(pose,0,sizeof(pose));pose[1]=SUB_VQF_GET;pose[2]=3;wr_u32(pose+8,1);wr_u64(pose+120,12010200);
 update_pose(pose,232,12025000);CHECK(g_pps_used);CHECK(g_pose_payload_valid);
 CHECK(g_pose.f407_sample_time_us>=12004999 && g_pose.f407_sample_time_us<=12005000);
 g_last_sync_sample_us=12021000;service_sync_lifetime(14521000,0);
 CHECK(g_sync_valid);CHECK(!g_pps_used);CHECK(!g_pose_payload_valid);
 /* Wrong boot, output fault or ambiguous capture can never establish a fit. */
 g_pps_query=simulated_output;wr_u64(m.payload+12,43);handle_pps_response(m.payload,44,12025000);
 CHECK(!g_sync_valid);CHECK(!g_pps.count);CHECK(g_protocol_info_pending);
 g_f103_compatible=1;g_f103_boot_id=42;g_sync_valid=1;wr_u64(m.payload+12,42);
 simulated_output.valid=0;handle_pps_response(m.payload,44,12025000);CHECK(!g_pps.count);
 simulated_output.valid=1;wr_u64(m.payload+28,9000000);handle_pps_response(m.payload,44,12025000);CHECK(!g_pps.count);
 PpsFit_Add(&g_pps,100,100,1,1,200);service_sync_lifetime(12025000,1);CHECK(!g_pps.count);

 /* Normal telemetry must obey the same freshness gate as P3 diagnostics. */
 { F103Pose out;
   memset(&g_pose,0,sizeof(g_pose));g_pose.valid=1;g_pose.enabled=1;g_pose.f407_sample_time_us=20000000;
   g_pose_payload_valid=1;g_pose_lock=0;g_sync_valid=1;g_f103_compatible=1;
   g_last_sync_sample_us=20000000;g_last_f103_response_us=20000000;g_pps_used=0;
   simulated_now=20010000;CHECK(F103Link_GetPose(&out)==1);
   simulated_now=20200001;CHECK(F103Link_GetPose(&out)==0);CHECK(!out.valid);
   simulated_now=19999999;CHECK(F103Link_GetPose(&out)==0);
   simulated_now=20010000;g_sync_valid=0;CHECK(F103Link_GetPose(&out)==0);
   g_sync_valid=1;g_pose_lock=1;CHECK(F103Link_GetPose(&out)==0);g_pose_lock=0;
 }
 /* An explicitly reported pulse output fault is not ordinary PPS holdover. */
 PpsFit_Reset(&g_pps);
 for(i=1;i<=3;i++)PpsFit_Add(&g_pps,30000000+i*1000000,30000000+i*1000000,i,i,30020000+i*1000000);
 g_sync_valid=1;g_last_sync_sample_us=33020000;g_pps_used=1;g_pose_payload_valid=1;
 g_pps_query.faults=4;simulated_output.faults=5;simulated_output.valid=0;
 service_sync_lifetime(33030000,0);CHECK(!PpsFit_Locked(&g_pps,33030000));CHECK(!g_pose_payload_valid);CHECK(g_sync_valid);

 /* A 32-bit sample sequence wrap is not a reboot if source time advances. */
 g_f103_compatible=1;g_sync_valid=1;g_clock_offset_us=5000;g_pps_used=0;PpsFit_Reset(&g_pps);
 g_have_f103_epoch_sample=1;g_last_f103_sample_count=0xffffffffu;g_last_f103_sample_time_us=40000000;
 g_pose_payload_valid=0;g_pose_lock=0;memset(pose,0,sizeof(pose));pose[1]=SUB_VQF_GET;pose[2]=3;
 wr_u32(pose+8,0);wr_u64(pose+120,40010000);update_pose(pose,232,40020000);
 CHECK(g_sync_valid);CHECK(g_f103_compatible);CHECK(g_pose_payload_valid);
 CHECK(unexpected_stub_calls==0);
 return failures;

}
