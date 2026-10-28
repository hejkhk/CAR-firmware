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
uint8_t trace_payloads[64][96];unsigned trace_count;
static uint64_t test_now;static uint8_t test_mode,request_node;static uint32_t request_serial;
static unsigned queries,cancelled;static F103Pose fake_pose;
typedef struct{uint8_t *mem;unsigned size,limit,head,tail,count;} Q;
static Q queues[2];static unsigned queue_count;
extern unsigned odometry_leaf_test(void);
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
uint64_t VehicleTime_NowUs(void){return test_now;}
uint64_t F103Link_BootId(void){return 42;}
uint8_t F103Link_GetPose(F103Pose *p){*p=fake_pose;return p->valid;}
uint16_t MotorCAN_GetQueueFree(void){return 32;}
MotorCAN_Result_t MotorCAN_QueueOdometry(uint8_t a,uint32_t s){request_node=a;request_serial=s;queries++;return MOTOR_CAN_OK;}
void MotorCAN_CancelOdometry(void){cancelled++;}
TickType_t xTaskGetTickCount(void){return (TickType_t)(test_now/1000);}
void vTaskDelayUntil(TickType_t *const wake,const TickType_t ticks){(void)wake;(void)ticks;}
TaskHandle_t xTaskCreateStatic(TaskFunction_t f,const char *const n,const uint32_t d,void *const p,UBaseType_t priority,StackType_t *const s,StaticTask_t *const cb){(void)f;(void)n;(void)d;(void)p;(void)priority;(void)s;(void)cb;return (TaskHandle_t)1;}
static void make_speed(uint8_t a,int16_t rpm,uint8_t *p){
 uint16_t b;unsigned i;memcpy(&b,&rpm,2);p[0]=0xC5;p[1]=a;p[2]=0x29;p[3]=1;
 p[4]=(uint8_t)(b>>8);p[5]=(uint8_t)b;p[6]=0;for(i=0;i<6;i++)p[6]=(uint8_t)(p[6]+p[i]);p[7]=0x5C;
}
int main(void){
 uint8_t cfg[20]={0x60,1,15,1},p[10],out[96];unsigned i;uint32_t serial;OdomLive unit;
 CHECK(odometry_leaf_test()==0);
 VW_PF32(cfg+4,.23429f);VW_PF32(cfg+8,.065f);VW_PF32(cfg+12,1);for(i=0;i<4;i++)cfg[16+i]=1;
 memset(&unit,0,sizeof(unit));CHECK(OdomLive_Configure(&unit,cfg,20,1000));
 CHECK(OdomLive_Query(&unit,1000,&serial)==1);OdomLive_QueryQueued(&unit,1,serial,1000);
 make_speed(1,44,p);OdomLive_Rx(&unit,1,p,8,2000);CHECK(unit.pending==1&&!unit.mask);
 OdomLive_Tx(&unit,1,serial+1,3000);CHECK(unit.pending==1);OdomLive_Tx(&unit,1,serial,3000);
 OdomLive_Rx(&unit,1,p,8,2000);CHECK(!unit.mask);
 OdomLive_Rx(&unit,1,p,4,4000);OdomLive_Rx(&unit,2,p+4,4,4500);CHECK(unit.pending==2);
 OdomLive_Rx(&unit,1,p+4,4,4500);CHECK(!unit.pending&&unit.mask==1&&unit.speeds[0]>.14f);
 CHECK(OdomLive_Query(&unit,10000,&serial)==2);OdomLive_QueryQueued(&unit,2,serial,10000);OdomLive_Tx(&unit,2,serial,12000);
 make_speed(2,0,p);OdomLive_Rx(&unit,1,p,8,52001);CHECK(unit.pending==2);
 OdomLive_Process(&unit,52001);CHECK(!unit.pending&&unit.quarantine[1]>52001);
 CHECK(OdomLive_Query(&unit,56000,&serial)==3); /* 离线2号不堵塞健康节点。 */
 /* NORMAL control preempts part of a four-wheel scan. Recollect an aligned
  * group instead of permanently latching GAP for this one rejected group. */
 CHECK(OdomLive_Configure(&unit,cfg,20,1000));
 for(i=0;i<4;i++){
  uint64_t stamp=i==3?91000u:2000u+i*6000u;
  OdomLive_QueryQueued(&unit,(uint8_t)(i+1),i+1,stamp-200);
  OdomLive_Tx(&unit,(uint8_t)(i+1),i+1,stamp-100);
  make_speed((uint8_t)(i+1),5,p);OdomLive_Rx(&unit,1,p,8,stamp);
 }
 CHECK(!unit.fault_latched&&!unit.ekf.continuity_lost&&unit.errors==1);
 CHECK(unit.ekf.wheel_us==0); /* rejected group never refreshes wheel freshness */
 CHECK(unit.updated==8&&unit.count==0); /* only the recent fourth wheel survives */
 for(i=0;i<3;i++){
  uint64_t stamp=97000u+i*6000u;
  OdomLive_QueryQueued(&unit,(uint8_t)(i+1),i+10,stamp-200);
  OdomLive_Tx(&unit,(uint8_t)(i+1),i+10,stamp-100);
  make_speed((uint8_t)(i+1),5,p);OdomLive_Rx(&unit,1,p,8,stamp);
 }
 CHECK(!unit.fault_latched&&unit.count==1&&unit.events[0].kind==2);
 CHECK(unit.events[0].t==109000u&&unit.updated==0);
 cfg[2]=7;CHECK(!OdomLive_Configure(&unit,cfg,20,1));cfg[2]=15;
 /* 真正生产RTOS端口step + 实际RPM CAN分片 + F103源角速度 + EKF + topic8序列化。 */
 Odometry_Init();test_now=1000000;CHECK(Odometry_Configure(cfg,20)==APP_OK);
 memset(&fake_pose,0,sizeof(fake_pose));fake_pose.valid=1;fake_pose.gyro_valid=1;fake_pose.f103_boot_id=77;
 /* F103 timing_overrun is a sticky historical diagnostic, not a verdict on
  * every subsequent timestamped gyro sample. A real source gap still faults. */
 fake_pose.timing_overrun=1;
 for(i=0;i<1000;i++){
  test_now+=5000;fake_pose.f407_sample_time_us=test_now-10000;
  if(request_node){
   make_speed(request_node,44,p);Odometry_CanTx(request_node,request_serial,test_now-3000);
   Odometry_CanRx(1,p,4,test_now-2000);Odometry_CanRx(1,p+4,4,test_now-1000);request_node=0;
  }
  step(test_now);
  if(i%20==19&&trace_count<64){Odometry_Telemetry(trace_payloads[trace_count]);trace_count++;}
 }
 CHECK(live.snapshot.valid);CHECK(live.snapshot.x_m>.65f&&live.snapshot.x_m<.76f);
 CHECK(live.snapshot.path_m>.65f&&fabsf(live.snapshot.y_m)<.001f);CHECK(queries>100&&queries<700);
 Odometry_Telemetry(out);CHECK(out[0]==8&&out[1]==1&&(out[2]&1)&&out[64]==15);CHECK(VW_F32(out+36)>.65f);
 fake_pose.f103_boot_id=78;test_now+=5000;fake_pose.f407_sample_time_us=test_now-10000;step(test_now);
 CHECK(live.ekf.continuity_lost&&!live.snapshot.valid&&live.reason==OL_SOURCE_RESET);
 CHECK(Odometry_Configure(cfg,20)==APP_OK);test_now+=5000;step(test_now);CHECK(live.epoch==2);
 /* Historical overrun is admissible, but active I2C failure still withholds gyro. */
 fake_pose.i2c_fault=1;
 for(i=0;i<400;i++){test_now+=5000;fake_pose.f407_sample_time_us=test_now-10000;step(test_now);}
 CHECK(!live.snapshot.valid&&live.fault_latched&&live.reason==OL_GYRO_MISSING);
 CHECK(Odometry_Configure(cfg,20)==APP_OK);test_now+=5000;step(test_now);
 test_mode=APP_MAINTENANCE;test_now+=5000;step(test_now);CHECK(!live.snapshot.valid&&live.reason==OL_PAUSED);
 return 0;
}
