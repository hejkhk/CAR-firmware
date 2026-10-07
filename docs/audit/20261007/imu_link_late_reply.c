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

volatile uint32_t observed[4];
int main(void) {
 ProtocolMessage m;
 memset(&m,0,sizeof(m));m.cmd=RSP_JY901B;m.seq=7;m.len=12;
 m.payload[1]=SUB_VQF_MOTION;
 g_transaction=TXN_MOTION;g_transaction_seq=7;g_transaction_start_us=1000000;
 simulated_now=1000000+F103_TRANSACTION_TIMEOUT_US+4500;
 g_last_f103_response_us=123;g_diag.f103_request_timeouts=0;
 on_uart_message(&m);
 observed[0]=F103_TRANSACTION_TIMEOUT_US;observed[1]=g_transaction;
 observed[2]=(uint32_t)g_last_f103_response_us;observed[3]=g_diag.f103_request_timeouts;
 CHECK(g_last_f103_response_us==123);
 return failures;
}
