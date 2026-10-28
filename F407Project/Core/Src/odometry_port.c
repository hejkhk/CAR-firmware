#include "odometry_port.h"
#include "odometry_live.h"
#include "vehicle_app.h"
#include "vehicle_time.h"
#include "vehicle_wire.h"
#include "vehicle_storage.h"
#include "motor_can.h"
#include "f103_link.h"
#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#include <string.h>
typedef struct {uint64_t t;uint32_t id,serial;uint8_t kind,n,p[8];} Input;
static QueueHandle_t input,config;
static StaticQueue_t input_cb,config_cb;
static uint8_t input_mem[32*sizeof(Input)],config_mem[20];
static StaticTask_t tcb;static StackType_t stack[2048];
static OdomLive live;
static uint8_t published[96];
static volatile uint8_t accepting,loss,reset_requested;
static void offer(const Input *e){if(input&&accepting&&xQueueSend(input,e,0)!=pdPASS)loss=1;}
void Odometry_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp){
 Input e;if(n>8)return;memset(&e,0,sizeof(e));e.kind=1;e.id=id;e.n=n;e.t=stamp;memcpy(e.p,p,n);offer(&e);
}
void Odometry_CanTx(uint8_t address,uint32_t serial,uint64_t stamp){
 Input e;memset(&e,0,sizeof(e));e.kind=2;e.id=address;e.serial=serial;e.t=stamp;offer(&e);
}
void Odometry_CanCancelled(uint8_t address,uint32_t serial,uint64_t stamp){
 Input e;memset(&e,0,sizeof(e));e.kind=3;e.id=address;e.serial=serial;e.t=stamp;offer(&e);
}
/* 手动清位置/驱动重启或同功能读取会破坏无事务ID的回复归属，先使里程断段。 */
void Odometry_Invalidate(void){reset_requested=1;}
uint8_t Odometry_Configure(const uint8_t *p,uint16_t n){
 OdomLive probe;uint8_t result;if(!config)return APP_NOT_READY;
 memset(&probe,0,sizeof(probe));if(!OdomLive_Configure(&probe,p,n,1))return APP_INVALID;
 result=xQueueSend(config,p,0)==pdPASS?APP_OK:APP_BUSY;return result;
}
void Odometry_Init(void){
 input=xQueueCreateStatic(32,sizeof(Input),input_mem,&input_cb);config=xQueueCreateStatic(1,20,config_mem,&config_cb);
 configASSERT(input&&config);memset(published,0,sizeof(published));published[0]=8;published[1]=1;published[3]=OL_UNCONFIGURED;
}
static void publish(uint64_t now){
 uint8_t p[96];unsigned i;OdomSnapshot *s=&live.snapshot;
 memset(p,0,sizeof(p));p[0]=8;p[1]=1;
 p[2]=(uint8_t)((s->valid?1:0)|(s->continuity_lost?2:0)|(live.configured?4:0));p[3]=live.reason;
 VW_P64(p+4,F103Link_BootId());VW_P64(p+12,live.epoch);VW_P64(p+20,s->time_us);VW_P64(p+28,now);
 VW_PF32(p+36,s->x_m);VW_PF32(p+40,s->y_m);VW_PF32(p+44,s->yaw_rad);VW_PF32(p+48,s->path_m);
 VW_PF32(p+52,s->speed_mps);VW_PF32(p+56,s->rate_rads);VW_PF32(p+60,s->bias_rads);p[64]=live.mask;
 VW_P32(p+68,live.ekf.wheel_us&&now>=live.ekf.wheel_us?(uint32_t)(now-live.ekf.wheel_us):0xFFFFFFFFu);
 VW_P32(p+72,live.ekf.gyro_us&&now>=live.ekf.gyro_us?(uint32_t)(now-live.ekf.gyro_us):0xFFFFFFFFu);
 VW_P32(p+76,live.errors);for(i=0;i<4;i++)VW_PF32(p+80+i*4,live.speeds[i]);
 taskENTER_CRITICAL();memcpy(published,p,sizeof(p));taskEXIT_CRITICAL();
}
uint16_t Odometry_Telemetry(uint8_t *p){taskENTER_CRITICAL();memcpy(p,published,96);taskEXIT_CRITICAL();return 96;}
static void step(uint64_t now){
 Input e;uint8_t blob[20],address;uint32_t serial;uint64_t old_epoch;F103Pose pose;VehicleStorage_Status storage;unsigned budget=32;
 if(xQueueReceive(config,blob,0)==pdPASS){
  old_epoch=live.epoch;(void)OdomLive_Configure(&live,blob,20,now);
  if(live.epoch!=old_epoch){accepting=0;MotorCAN_CancelOdometry();xQueueReset(input);loss=0;reset_requested=0;}
  accepting=1;
 }
 if(reset_requested){reset_requested=0;OdomLive_Fault(&live,OL_SOURCE_RESET);}
 if(loss){loss=0;OdomLive_Fault(&live,OL_QUEUE_LOSS);}
 VehicleStorage_GetStatus(&storage);
 if(VehicleApp_Mode()==APP_MAINTENANCE||storage.busy||storage.backend>1){
  if(live.configured)OdomLive_Fault(&live,OL_PAUSED);
  MotorCAN_CancelOdometry();accepting=0;publish(now);return;
 }
 while(budget--&&xQueueReceive(input,&e,0)==pdPASS){
  if(e.kind==2)OdomLive_Tx(&live,(uint8_t)e.id,e.serial,e.t);
  else if(e.kind==3)OdomLive_Cancel(&live,(uint8_t)e.id,e.serial,e.t);
  else OdomLive_Rx(&live,e.id,e.p,e.n,e.t);
 }
 /* F103的timing_overrun是历史锁存诊断，恢复后的新样本仍保留该位。
  * 用有效源时刻/单调性/采样间隔判定连续性，不永久拒收后续正常gyro。
  * 真实I2C故障、未同步、过期、来源重启与EKF断段门禁保持。 */
 if(F103Link_GetPose(&pose)&&pose.gyro_valid&&!pose.i2c_fault)
  OdomLive_Gyro(&live,pose.f407_sample_time_us,pose.f103_boot_id,pose.gyro_rads[2],now);
 OdomLive_Process(&live,now);
 if(!live.pending)MotorCAN_CancelOdometry();
 if(MotorCAN_GetQueueFree()>=28u){
  address=OdomLive_Query(&live,now,&serial);
  if(address&&MotorCAN_QueueOdometry(address,serial)==MOTOR_CAN_OK)OdomLive_QueryQueued(&live,address,serial,now);
 }
 publish(now);
}
static void task(void *arg){TickType_t wake=xTaskGetTickCount();(void)arg;for(;;){step(VehicleTime_NowUs());vTaskDelayUntil(&wake,pdMS_TO_TICKS(5));}}
void Odometry_Start(void){configASSERT(xTaskCreateStatic(task,"Odometry",2048,0,5,stack,&tcb));}
