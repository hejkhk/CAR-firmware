#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#undef taskENTER_CRITICAL
#undef taskEXIT_CRITICAL
#define taskENTER_CRITICAL() ((void)0)
#define taskEXIT_CRITICAL() ((void)0)
#include "odometry_port.c"
#include <math.h>
volatile unsigned tests_run,failure_line;
unsigned review_results[8];
uint8_t trace_payloads[64][96];unsigned trace_count;
static uint64_t test_now;static uint8_t test_mode;
static F103Pose fake_pose;
typedef struct{uint8_t *mem;unsigned size,limit,head,tail,count;} Q;
static Q queues[2];static unsigned queue_count;

#define CHECK(x) do{tests_run++;if(!(x)){failure_line=__LINE__;return 1;}}while(0)
QueueHandle_t xQueueGenericCreateStatic(const UBaseType_t n,const UBaseType_t size,uint8_t *mem,StaticQueue_t *cb,const uint8_t type){
 Q *q=&queues[queue_count++];(void)cb;(void)type;memset(q,0,sizeof(*q));q->mem=mem;q->size=size;q->limit=n;return (QueueHandle_t)q;
}
BaseType_t xQueueGenericSend(QueueHandle_t handle,const void *item,TickType_t wait,const BaseType_t pos){
 Q *q=(Q*)handle;(void)wait;(void)pos;if(q->count==q->limit)return pdFALSE;
 memcpy(q->mem+q->head*q->size,item,q->size);q->head=(q->head+1)%q->limit;q->count++;return pdPASS;
}
BaseType_t xQueueReceive(QueueHandle_t handle,void *item,TickType_t wait){
 Q *q=(Q*)handle;(void)wait;if(!q->count)return pdFALSE;memcpy(item,q->mem+q->tail*q->size,q->size);q->tail=(q->tail+1)%q->limit;q->count--;return pdPASS;
}
BaseType_t xQueueGenericReset(QueueHandle_t handle,BaseType_t create){Q *q=(Q*)handle;(void)create;q->head=q->tail=q->count=0;return pdPASS;}
void VehicleStorage_GetStatus(VehicleStorage_Status *s){memset(s,0,sizeof(*s));s->ready=1;}
uint8_t VehicleApp_Mode(void){return test_mode;}
uint8_t VehicleApp_OdometryEchoReady(void){return 1;}
uint64_t VehicleTime_NowUs(void){return test_now;}
uint64_t F103Link_BootId(void){return 42;}
uint8_t F103Link_GetPose(F103Pose *p){*p=fake_pose;return p->valid;}



TickType_t xTaskGetTickCount(void){return (TickType_t)(test_now/1000);}
void vTaskDelayUntil(TickType_t *const wake,const TickType_t ticks){(void)wake;(void)ticks;}
TaskHandle_t xTaskCreateStatic(TaskFunction_t f,const char *const n,const uint32_t d,void *const p,UBaseType_t priority,StackType_t *const s,StaticTask_t *const cb){(void)f;(void)n;(void)d;(void)p;(void)priority;(void)s;(void)cb;return (TaskHandle_t)1;}

static CAN_TypeDef instance;static CAN_HandleTypeDef handle;
HAL_StatusTypeDef HAL_CAN_ActivateNotification(CAN_HandleTypeDef *h,uint32_t n){(void)h;(void)n;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ConfigFilter(CAN_HandleTypeDef *h,const CAN_FilterTypeDef *f){(void)h;(void)f;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Start(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Stop(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_AddTxMessage(CAN_HandleTypeDef *h,const CAN_TxHeaderTypeDef *p,const uint8_t *d,uint32_t *m){(void)h;(void)p;(void)d;*m=0;return HAL_OK;}
uint32_t HAL_CAN_GetTxMailboxesFreeLevel(const CAN_HandleTypeDef *h){(void)h;return 3;}
uint32_t HAL_CAN_GetError(const CAN_HandleTypeDef *h){(void)h;return 0;}
HAL_CAN_StateTypeDef HAL_CAN_GetState(const CAN_HandleTypeDef *h){(void)h;return HAL_CAN_STATE_LISTENING;}
uint32_t HAL_CAN_GetRxFifoFillLevel(const CAN_HandleTypeDef *h,uint32_t f){(void)h;(void)f;return 0;}
HAL_StatusTypeDef HAL_CAN_GetRxMessage(CAN_HandleTypeDef *h,uint32_t f,CAN_RxHeaderTypeDef *p,uint8_t *d){(void)h;(void)f;(void)p;(void)d;return HAL_ERROR;}
HAL_StatusTypeDef HAL_CAN_AbortTxRequest(CAN_HandleTypeDef *h,uint32_t m){(void)h;(void)m;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ResetError(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
uint32_t HAL_GetTick(void){return (uint32_t)(test_now/1000);}
void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t t){Odometry_CanRx(id,p,n,t);}
static uint8_t cfg[20]={0x60,1,15,1};
static void setup(void){
 unsigned i;test_now=1000000;test_mode=APP_NORMAL;queue_count=0;
 memset(&live,0,sizeof(live));memset(&fake_pose,0,sizeof(fake_pose));accepting=loss=reset_requested=0;
 VW_PF32(cfg+4,.23429f);VW_PF32(cfg+8,.065f);VW_PF32(cfg+12,1);for(i=0;i<4;i++)cfg[16+i]=1;
 handle.Instance=&instance;(void)MotorCAN_Init(&handle);Odometry_Init();(void)Odometry_Configure(cfg,20);step(test_now);
 live.snapshot.valid=1;live.reason=OL_RUNNING;live.ekf.have_gyro=live.ekf.have_wheel=1;
 live.ekf.wheel_us=live.ekf.gyro_us=live.ekf.time_us=test_now;
}
static unsigned cancelled(int halt){
 uint8_t ids[1]={1};setup();if(live.pending!=1)return 1;
 if(halt)(void)MotorCAN_StopNow(ids,1,true);else (void)MotorCAN_YieldQueries();
 test_now+=110000;step(test_now);
 return live.ekf.continuity_lost||live.errors||live.quarantine[0]||!live.snapshot.valid;
}
static unsigned origin_fault(int numeric){
 OdomLive u;uint64_t t=1000000;memset(&u,0,sizeof(u));(void)OdomLive_Configure(&u,cfg,20,t);
 u.started=1;u.reason=OL_RUNNING;u.snapshot.valid=1;u.ekf.have_wheel=u.ekf.have_gyro=1;
 u.ekf.wheel_us=u.ekf.gyro_us=t;
 if(numeric)u.ekf.x[0]=NAN;
 t+=numeric?1000:150001;OdomLive_Gyro(&u,t,77,0,t);OdomLive_Process(&u,t+60000);
 if(u.reason!=(numeric?10:OL_GAP)||u.errors!=1||u.pending||u.count||u.snapshot.valid||!u.snapshot.continuity_lost)return 1;
 OdomLive_Fault(&u,OL_CAN_TIMEOUT);return u.errors!=1||u.reason!=(numeric?10:OL_GAP);
}
static void position(uint8_t *p,int32_t x){
 uint32_t v;unsigned i;memcpy(&v,&x,4);p[0]=0xc5;p[1]=1;p[2]=0x2a;p[3]=1;
 for(i=0;i<4;i++)p[4+i]=(uint8_t)(v>>(24-8*i));p[8]=0;for(i=0;i<8;i++)p[8]=(uint8_t)(p[8]+p[i]);p[9]=0x5c;
}
static unsigned reset_position_not_travel(void){
 OdomLive u;uint8_t p[10];unsigned i;memset(&u,0,sizeof(u));(void)OdomLive_Configure(&u,cfg,20,1000000);
 for(i=0;i<2;i++){
  uint64_t t=1000000+i*100000;OdomLive_QueryQueued(&u,1,i+1,t);OdomLive_Tx(&u,1,i+1,t);
  position(p,i?0:1000);OdomLive_Rx(&u,1,p,8,t+1000);OdomLive_Rx(&u,1,p+8,2,t+1100);
 }
 return u.mask!=0||u.speeds[0]!=0;
}
static unsigned rpm_feedback(void){
 OdomLive u;uint8_t p[8]={0xc5,1,0x29,1,0xff,0xe2,0,0x5c};unsigned i;memset(&u,0,sizeof(u));(void)OdomLive_Configure(&u,cfg,20,1000000);
 for(i=0;i<6;i++)p[6]=(uint8_t)(p[6]+p[i]);OdomLive_QueryQueued(&u,1,1,1000000);OdomLive_Tx(&u,1,1,1000001);
 OdomLive_Rx(&u,1,p,8,1001000);return u.pending||u.mask!=1||fabsf(u.speeds[0]-(-30*3.14159265f*.065f/60))>.00001f;
}
static unsigned serial_identity(void){
 OdomLive u;uint32_t s0,s1;memset(&u,0,sizeof(u));(void)OdomLive_Configure(&u,cfg,20,1000000);
 (void)OdomLive_Query(&u,1000000,&s0);(void)OdomLive_Configure(&u,cfg,20,1100000);(void)OdomLive_Query(&u,1100000,&s1);return s0==s1;
}
static unsigned cancellation_not_freshness(void){
 unsigned i;setup();live.started=1;fake_pose.valid=fake_pose.gyro_valid=1;fake_pose.f103_boot_id=77;
 for(i=0;i<70&&!live.ekf.continuity_lost;i++){
  (void)MotorCAN_YieldQueries();test_now+=5000;fake_pose.f407_sample_time_us=test_now-1000;step(test_now);
 }
 return !live.ekf.continuity_lost||live.reason!=OL_CAN_TIMEOUT||test_now<1250000;
}
int main(void){unsigned i,failed=0;setup();
 review_results[0]=cancelled(0);review_results[1]=cancelled(1);
 review_results[2]=origin_fault(0);review_results[3]=origin_fault(1);
 review_results[4]=reset_position_not_travel();review_results[5]=rpm_feedback();review_results[6]=serial_identity();review_results[7]=cancellation_not_freshness();
 for(i=0;i<8;i++){tests_run++;failed+=review_results[i]!=0;}return (int)failed;
}
