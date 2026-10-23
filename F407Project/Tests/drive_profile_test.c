#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#undef taskENTER_CRITICAL
#undef taskEXIT_CRITICAL
#define taskENTER_CRITICAL() ((void)0)
#define taskEXIT_CRITICAL() ((void)0)
#include "vehicle_app.c"
#include "vehicle_wire.c"
volatile unsigned tests_run;
static uint32_t test_ms=100;
static uint8_t response[256];static uint16_t response_size;
static unsigned start_calls;static uint8_t fail_start,stop_during_check;
static unsigned speed_calls,echo_calls,raw_count;static uint8_t echo_enabled;
static uint8_t fail_enable;static uint16_t queue_free=32;
static uint8_t raw[64][8],raw_size[64];static float last_speed[4];
#define CHECK(x) do{tests_run++;if(!(x))return __LINE__;}while(0)
uint32_t HAL_GetTick(void){return test_ms;}
uint64_t VehicleTime_NowUs(void){return (uint64_t)test_ms*1000;}
uint8_t VehicleStorage_BootConfirmed(void){return 1;}
void VehicleStorage_GetStatus(VehicleStorage_Status *s){memset(s,0,sizeof(*s));}
uint16_t VehicleStorage_GetConfig(uint8_t *p){(void)p;return 0;}
uint8_t VehicleStorage_Request(uint8_t s,const uint8_t *p,uint16_t n){(void)s;(void)p;(void)n;return 5;}
uint8_t F103Link_QueueUsb(uint8_t c,uint8_t s,const uint8_t *p,uint16_t n){(void)c;(void)s;memcpy(response,p,n);response_size=n;return 1;}
uint8_t F103Link_UsbFree(void){return 8;}
void F103Link_ResetUsb(void){}
void F103Link_SetVehicleMotion(float v,float w,uint16_t n){(void)v;(void)w;(void)n;}
void F103Link_SetDebugStream(uint8_t e){(void)e;}
uint8_t F103Link_GetPose(F103Pose *p){memset(p,0,sizeof(*p));return 0;}
uint16_t F103Link_CompactPose(uint8_t *p){memset(p,0,80);p[0]=7;p[1]=1;return 80;}
void ArmLink_Stop(void){}
void ArmLink_SetDebug(uint8_t e){(void)e;}
void ArmLink_GetStatus(ArmLink_Status *p){memset(p,0,sizeof(*p));}
void ArmLink_ClearLimits(void){}
uint8_t ArmLink_SetLimits(const float *l,const float *h){(void)l;(void)h;return 0;}
uint8_t ArmLink_Target(uint32_t t,uint64_t u,uint32_t d,const float *q){(void)t;(void)u;(void)d;(void)q;return 2;}
uint8_t ArmLink_Home(uint8_t m){(void)m;return 2;}
uint8_t ArmLink_Raw(uint8_t m,const uint8_t *p,uint8_t n){(void)m;(void)p;(void)n;return 2;}
uint16_t ArmLink_ReadRaw(uint8_t *p){(void)p;return 0;}
uint16_t ArmLink_Diagnostics(uint8_t *p){memset(p,0,46);return 46;}
uint16_t ArmLink_ReadTelemetry(uint8_t *p){(void)p;return 0;}
MotorCAN_Result_t Chassis_EmergencyStop(void){return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_SetCommandEcho(bool e){echo_calls++;echo_enabled=e;return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_Enable(bool e){(void)e;return fail_enable?MOTOR_CAN_QUEUE_FULL:MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_ClearFaults(void){return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_SetWheelRPM(const float *p,uint8_t a){(void)a;speed_calls++;memcpy(last_speed,p,16);return MOTOR_CAN_OK;}
MotorCAN_Result_t Chassis_StartWheelRPM(const float *p,uint8_t a){start_calls++;if(fail_start)return MOTOR_CAN_QUEUE_FULL;return Chassis_SetWheelRPM(p,a);}
MotorCAN_Result_t Chassis_SetDifferentialRPM(float l,float r,uint8_t a){(void)l;(void)r;(void)a;return MOTOR_CAN_OK;}
void MotorCAN_Process(void){}
uint16_t MotorCAN_YieldQueries(void){return MotorCAN_GetQueueFree();}
uint16_t MotorCAN_GetQueueFree(void){if(stop_during_check){stop_during_check=0;VehicleApp_Stop();}return queue_free;}
bool MotorCAN_RecoveryReady(void){return true;}
void MotorCAN_GetDiagnostics(MotorCAN_Diagnostics_t *p){memset(p,0,sizeof(*p));p->initialized=p->listening=1;}
MotorCAN_Result_t MotorCAN_QueueRawCommand(const uint8_t *p,uint8_t n){if(raw_count<64){memcpy(raw[raw_count],p,n);raw_size[raw_count]=n;raw_count++;}return MOTOR_CAN_OK;}
void HAL_GPIO_WritePin(GPIO_TypeDef *p,uint16_t pin,GPIO_PinState v){(void)p;(void)pin;(void)v;}
BaseType_t xQueueGenericSend(QueueHandle_t q,const void *p,TickType_t n,BaseType_t t){(void)q;(void)p;(void)n;(void)t;return pdPASS;}
BaseType_t xQueueGenericReceive(QueueHandle_t q,void *p,TickType_t n,BaseType_t peek){(void)q;(void)p;(void)n;(void)peek;return pdFALSE;}
BaseType_t xQueueGenericReset(QueueHandle_t q,BaseType_t n){(void)q;(void)n;return pdPASS;}
size_t xPortGetFreeHeapSize(void){return 4096;}
static void command(const uint8_t *p,uint16_t n){VehicleApp_Command(0x40,1,p,n);}
int main(void){
 uint8_t p[25]={0x13},change[2]={2,0},ping[1]={0x14},status[1]={0x15};unsigned i;
 motor_step(test_ms);CHECK(echo_calls==1&&!echo_enabled&&!echo_dirty);
 VW_P32(p+1,control_epoch);VW_P32(p+5,1);for(i=0;i<4;i++)VW_PF32(p+9+i*4,(float)(i+1)*10);
 command(p,25);CHECK(response[0]==0&&velocity_active&&last_token==1);motor_step(110);
 CHECK(speed_calls==1&&start_calls==1&&last_speed[0]==10&&last_speed[3]==40);
 for(i=0;i<20;i++)motor_step(120+i*10);CHECK(speed_calls==1); /* no redundant CAN speeds */
 command(p,25);CHECK(response[0]!=0&&last_token==1);
 VW_P32(p+5,2);VW_P32(p+9,0x7FC00000u);command(p,25);CHECK(response[0]!=0&&last_token==1);
 VW_PF32(p+9,20);command(p,24);CHECK(response[0]!=0&&last_token==1);
 VW_P32(p+1,99);command(p,25);CHECK(response[0]!=0);VW_P32(p+1,control_epoch);
 test_ms=400;command(p,25);CHECK(response[0]==0);VW_P32(p+5,3);VW_PF32(p+9,30);command(p,25);motor_step(400);
 CHECK(speed_calls==2&&start_calls==1&&last_speed[0]==30); /* latest target wins before motor task */
 VehicleApp_Stop();motor_step(410);motor_step(420);CHECK(!lease_active&&!velocity_active&&!echo_enabled);
 command(ping,1);CHECK(response[0]==0&&ping_active);
 for(i=0;i<12;i++){test_ms=500+i*60;motor_step(test_ms);}
 CHECK(!ping_active&&raw_count==12);
 for(i=0;i<4;i++){CHECK(raw_size[i*3]==6&&raw_size[i*3+1]==5&&raw_size[i*3+2]==6);CHECK(raw[i*3][1]==i+1&&raw[i*3][2]==0x6F&&raw[i*3][3]==0);CHECK(raw[i*3+1][2]==0x20);CHECK(raw[i*3+2][2]==0x6F&&raw[i*3+2][3]==1);}
 {uint8_t ver[8]={0xC5,1,0x20,1,16,10,0,0x5C};for(i=0;i<6;i++)ver[6]=(uint8_t)(ver[6]+ver[i]);VehicleApp_CanRx(1,ver,8,100);command(status,1);CHECK(response_size==40&&response[6]==1&&response[12]==16);ver[1]=2;VehicleApp_CanRx(1,ver,8,100);command(status,1);CHECK(response[6]==1);}
 command(change,2);CHECK(mode==0&&!lease_active&&telemetry_mask==1&&telemetry_period==20);
 change[1]=1;command(change,2);motor_step(test_ms+1);motor_step(test_ms+2);CHECK(mode==1&&echo_enabled&&telemetry_mask==7);
 /* 扫描让出四目标批量所需空间；使能排队失败撤销租约。 */
 {unsigned before=raw_count;scan_next=0;queue_free=7;motor_step(test_ms+20);CHECK(raw_count==before);queue_free=32;motor_step(test_ms+40);CHECK(raw_count==before+1);}
 {uint8_t en[6]={0x12};VW_P32(en+1,control_epoch);en[5]=1;command(en,6);CHECK(response[0]==APP_OK&&lease_active);fail_enable=1;motor_step(test_ms+60);CHECK(stop_latch&&!lease_active&&!velocity_active);fail_enable=0;motor_step(test_ms+61);motor_step(test_ms+62);}
 VW_P32(p+1,control_epoch);VW_P32(p+5,100);echo_dirty=1;command(p,25);CHECK(response[0]==APP_LOCKED);echo_dirty=0;
 ping_active=1;command(status,1);CHECK(response[4]==2);command(p,25);CHECK(response[0]==APP_LOCKED);ping_active=0;
 motion_inhibit=1;command(p,25);CHECK(response[0]==APP_LOCKED);motion_inhibit=0;
 fatal_reason=1;command(p,25);CHECK(response[0]==APP_LOCKED);fatal_reason=0;
 /* 新按键启动自动使能；STOP先于任务执行时不排队；过期目标不延后启动。 */
 {unsigned before=start_calls;test_ms=3000;VehicleApp_Stop();motor_step(test_ms);motor_step(test_ms+1);
  VW_P32(p+1,control_epoch);VW_P32(p+5,101);command(p,25);CHECK(response[0]==APP_OK&&drive_start_pending);
  VehicleApp_Stop();motor_step(test_ms+20);CHECK(start_calls==before&&!drive_start_pending&&!lease_active);
  motor_step(test_ms+21);VW_P32(p+1,control_epoch);VW_P32(p+5,102);command(p,25);CHECK(response[0]==APP_OK);test_ms+=150;motor_step(test_ms);
  CHECK(start_calls==before&&stop_latch&&!lease_active);motor_step(test_ms+1);motor_step(test_ms+2);
  test_ms+=200;VW_P32(p+1,control_epoch);VW_P32(p+5,103);command(p,25);CHECK(response[0]==APP_OK);fail_start=1;motor_step(test_ms+10);
  CHECK(start_calls==before+1&&stop_latch&&!lease_active);fail_start=0;motor_step(test_ms+11);motor_step(test_ms+12);
  queue_free=27;VW_P32(p+1,control_epoch);VW_P32(p+5,104);command(p,25);CHECK(response[0]==APP_BUSY&&!lease_active);queue_free=32;
  stop_during_check=1;command(p,25);CHECK(response[0]==APP_LOCKED&&!lease_active&&!velocity_active&&!drive_start_pending);
  {uint8_t st[1]={1};command(st,1);CHECK((VW_U32(response+76)&0x400u)!=0);}
 }
 change[1]=2;command(change,2);CHECK(mode==2&&telemetry_period==0);VW_P32(p+1,control_epoch);VW_P32(p+5,10);command(p,25);CHECK(response[0]==APP_LOCKED);
 return 0;
}

IWDG_HandleTypeDef hiwdg;
void ArmLink_Init(void){}
void ArmLink_Process(void){}
void F103Link_Init(void){}
void F103Link_Process(void){}
void VehicleTime_Init(void){}
void PpsOutput_Init(void){}
void VehicleStorage_Init(void){}
void VehicleStorage_Task(void *p){(void)p;}
HAL_StatusTypeDef HAL_IWDG_Refresh(IWDG_HandleTypeDef *h){(void)h;return HAL_OK;}
TickType_t xTaskGetTickCount(void){return test_ms;}
void vTaskDelay(TickType_t t){(void)t;}
void vTaskDelayUntil(TickType_t *const t,const TickType_t p){(void)t;(void)p;}
UBaseType_t uxTaskGetStackHighWaterMark(TaskHandle_t t){(void)t;return 512;}
TaskHandle_t xTaskCreateStatic(TaskFunction_t f,const char *const n,const uint32_t d,void *const p,UBaseType_t a,StackType_t *const s,StaticTask_t *const t){(void)f;(void)n;(void)d;(void)p;(void)a;(void)s;(void)t;return (TaskHandle_t)1;}
QueueHandle_t xQueueGenericCreateStatic(const UBaseType_t n,const UBaseType_t s,uint8_t *p,StaticQueue_t *q,const uint8_t t){(void)n;(void)s;(void)p;(void)q;(void)t;return (QueueHandle_t)1;}
BaseType_t xQueuePeek(QueueHandle_t q,void *p,TickType_t n){(void)q;(void)p;(void)n;return pdFALSE;}
BaseType_t xQueueReceive(QueueHandle_t q,void *p,TickType_t n){(void)q;(void)p;(void)n;return pdFALSE;}

UBaseType_t uxQueueSpacesAvailable(const QueueHandle_t q){(void)q;return 32;}
UBaseType_t uxQueueMessagesWaiting(const QueueHandle_t q){(void)q;return 0;}
