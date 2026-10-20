#include "f103_link.c"
#include "pps_core.c"
static PpsOutputSnapshot simulated_output;
void PpsOutput_Get(PpsOutputSnapshot *s) { *s=simulated_output; }
volatile unsigned tests_run, unexpected_stub_calls;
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
uint8_t VehicleApp_Mode(void){return 0;}
void VehicleApp_Stop(void){unexpected_stub_calls++;}
static uint64_t test_us=1000000;
uint64_t VehicleTime_NowUs(void){return test_us;}

#define CHECK(x) do { tests_run++; if(!(x)) return __LINE__; } while(0)
int main(void){
 uint8_t p[48]={0},usb[80];ProtocolMessage m;unsigned i;
 g_f103_compatible=1;g_f103_boot_id=42;g_sync_valid=1;g_clock_offset_us=5000;g_last_sync_sample_us=990000;
 p[1]=0x11;p[2]=3;wr_u32(p+4,10);wr_u64(p+8,1004000);wr_f32(p+16,1);wr_f32(p+32,.1f);wr_f32(p+36,.2f);wr_f32(p+40,.3f);wr_f32(p+44,.4f);
 update_pose(p,48,1000000);CHECK(g_pose_payload_valid);CHECK(g_pose.sample_count==10);CHECK(g_pose.f103_sample_time_us==1004000);CHECK(g_pose.f407_sample_time_us==999000);
 CHECK(g_pose.quat_wxyz[0]==1&&g_pose.roll_rad==.1f&&g_pose.yaw_unwrapped_rad==.4f);
 for(i=20;i<32;i++)CHECK(g_pose_payload[i]==0); /* no fabricated raw sensor bytes */
 CHECK(g_pose_payload[1]==9&&g_pose_payload[94]==6);CHECK(rd_u64(g_pose_payload+120)==1004000);
 CHECK(F103Link_CompactPose(usb)==80);CHECK(usb[0]==7&&usb[1]==1&&usb[2]==1&&usb[3]==0&&usb[4]==6);
 CHECK(rd_u32(usb+8)==1000&&rd_u64(usb+16)==999000&&rd_u64(usb+64)==1004000&&rd_u64(usb+72)==42);
 CHECK(rd_f32(usb+32)==1&&rd_f32(usb+48)==.1f&&rd_f32(usb+60)==.4f);
 memset(&m,0,sizeof(m));m.cmd=RSP_JY901B;m.len=48;m.payload[1]=0x11;g_pose_query_sub=0x11;
 CHECK(uart_message_matches_transaction(TXN_POSE,&m));m.len=232;CHECK(!uart_message_matches_transaction(TXN_POSE,&m));m.len=48;m.payload[1]=9;CHECK(!uart_message_matches_transaction(TXN_POSE,&m));
 g_pose_query_sub=9;m.len=232;CHECK(uart_message_matches_transaction(TXN_POSE,&m));
 test_us=1300000;F103Link_CompactPose(usb);CHECK(usb[2]==0&&rd_u32(usb+8)==301000);
 test_us=1000000;g_sync_valid=0;F103Link_CompactPose(usb);CHECK(!usb[2]&&!usb[5]);g_sync_valid=1;
 wr_u32(p+4,9);wr_u64(p+8,1003000);update_pose(p,48,1000000);CHECK(!g_sync_valid&&!g_pose_payload_valid);
 {uint8_t gyro[52]={0};
  g_have_f103_epoch_sample=0;g_sync_valid=1;g_f103_compatible=1;g_pose_payload_valid=0;g_clock_offset_us=5000;
  gyro[1]=0x12;gyro[2]=3;wr_u32(gyro+4,12);wr_u64(gyro+8,1004500);wr_f32(gyro+16,1);wr_f32(gyro+48,.75f);
  g_pose_query_sub=0x12;m.len=52;m.payload[1]=0x12;CHECK(uart_message_matches_transaction(TXN_POSE,&m));
  m.len=48;CHECK(!uart_message_matches_transaction(TXN_POSE,&m));
  update_pose(gyro,52,1000000);CHECK(g_pose.gyro_valid&&g_pose.compact_only&&g_pose.gyro_rads[2]==.75f);
  CHECK(g_pose.f407_sample_time_us==999500&&g_pose.f103_boot_id==42);
 }
 CHECK(unexpected_stub_calls==0);return 0;
}
