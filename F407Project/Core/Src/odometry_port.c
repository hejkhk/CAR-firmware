#include "odometry_port.h"
#include "odometry_live.h"
#include "odometry_profile.h"
#include <math.h>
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
/* Retain publication identity; wire encoding happens only when requested. */
typedef struct {uint64_t boot,epoch,time;uint32_t errors;float speeds[4];uint8_t configured,mask,ready;} TelemetryMeta;
static TelemetryMeta telemetry;
static OdomSnapshot embedded_snapshot;static uint8_t embedded_reason=OL_UNCONFIGURED;
/* Publication and accepted configuration generations bind profile to pose. */
static uint32_t config_generation,applied_generation,embedded_generation;
static uint8_t embedded_route_profile;
static uint64_t embedded_wheel_us,embedded_gyro_us,embedded_accel_us;
static volatile uint8_t accepting,loss,reset_requested;
static uint8_t autonomous_startup=1;
static uint64_t next_startup;
static void profile(uint8_t *p){
 static const int8_t signs[4]=ODOM_PROFILE_SIGNS;
 memset(p,0,20);p[0]=0x60;p[1]=1;p[2]=15;p[3]=1;
 VW_PF32(p+4,ODOM_PROFILE_TRACK_M);VW_PF32(p+8,ODOM_PROFILE_DIAMETER_M);
 VW_PF32(p+12,ODOM_PROFILE_RATIO);memcpy(p+16,signs,4);
}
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
 taskENTER_CRITICAL();
 result=xQueueSend(config,p,0)==pdPASS?APP_OK:APP_BUSY;
 if(result==APP_OK)config_generation++;
 taskEXIT_CRITICAL();return result;
}
void Odometry_Init(void){
 input=xQueueCreateStatic(32,sizeof(Input),input_mem,&input_cb);config=xQueueCreateStatic(1,20,config_mem,&config_cb);
 config_generation=applied_generation=embedded_generation=0;embedded_route_profile=0;
 configASSERT(input&&config);memset(&telemetry,0,sizeof(telemetry));
}
static void publish(uint64_t now){
 static const int8_t signs[4]=ODOM_PROFILE_SIGNS;
 uint64_t boot=F103Link_BootId();
 uint8_t route_profile=(uint8_t)(live.configured&&live.ekf.config.track_m==ODOM_PROFILE_TRACK_M&&
  live.diameter==ODOM_PROFILE_DIAMETER_M&&live.ratio==ODOM_PROFILE_RATIO&&memcmp(live.signs,signs,4)==0);
 taskENTER_CRITICAL();
 embedded_generation=applied_generation;
 embedded_route_profile=route_profile;
 telemetry.boot=boot;telemetry.epoch=live.epoch;telemetry.time=now;telemetry.errors=live.errors;
 memcpy(telemetry.speeds,live.speeds,sizeof(telemetry.speeds));
 telemetry.configured=live.configured;telemetry.mask=live.mask;telemetry.ready=1;
 embedded_snapshot=live.snapshot;embedded_reason=live.reason;
 embedded_wheel_us=live.ekf.wheel_us;embedded_gyro_us=live.ekf.gyro_us;embedded_accel_us=live.ekf.accel_us;taskEXIT_CRITICAL();
}
uint16_t Odometry_Telemetry(uint8_t *p){
 TelemetryMeta m;OdomSnapshot s;uint64_t wheel,gyro;uint8_t reason;unsigned i;
 /* Copy one coherent publication, then encode with interrupts enabled.
  * Do not replace publication/source timestamps with the query time. */
 taskENTER_CRITICAL();m=telemetry;s=embedded_snapshot;reason=embedded_reason;
 wheel=embedded_wheel_us;gyro=embedded_gyro_us;taskEXIT_CRITICAL();
 memset(p,0,96);p[0]=8;p[1]=1;
 if(!m.ready){p[3]=OL_UNCONFIGURED;return 96;}
 p[2]=(uint8_t)((s.valid?1:0)|(s.continuity_lost?2:0)|(m.configured?4:0));p[3]=reason;
 VW_P64(p+4,m.boot);VW_P64(p+12,m.epoch);VW_P64(p+20,s.time_us);VW_P64(p+28,m.time);
 VW_PF32(p+36,s.x_m);VW_PF32(p+40,s.y_m);VW_PF32(p+44,s.yaw_rad);VW_PF32(p+48,s.path_m);
 VW_PF32(p+52,s.speed_mps);VW_PF32(p+56,s.rate_rads);VW_PF32(p+60,s.bias_rads);p[64]=m.mask;
 VW_P32(p+68,wheel&&m.time>=wheel?(uint32_t)(m.time-wheel):0xFFFFFFFFu);
 VW_P32(p+72,gyro&&m.time>=gyro?(uint32_t)(m.time-gyro):0xFFFFFFFFu);
 VW_P32(p+76,m.errors);for(i=0;i<4;i++)VW_PF32(p+80+i*4,m.speeds[i]);
 return 96;
}
uint8_t Odometry_GetSnapshot(OdomSnapshot *out,uint8_t *reason){
 uint64_t now,wheel,gyro,accel;if(!out)return 0;
 taskENTER_CRITICAL();*out=embedded_snapshot;if(reason)*reason=embedded_reason;
 wheel=embedded_wheel_us;gyro=embedded_gyro_us;accel=embedded_accel_us;taskEXIT_CRITICAL();
 now=VehicleTime_NowUs();
 if(out->valid&&(now<out->time_us||now-out->time_us>250000u||now<wheel||now<gyro||
    now-wheel>250000u||now-gyro>250000u||
    (out->inertial_active&&(now<accel||now-accel>250000u)))){out->valid=0;if(reason)*reason=OL_GAP;}
 return out->valid;
}
/* A pending/in-progress configuration must never authorize an old valid pose.
 * Equality is exact: these are the same wire float constants, not sensor values. */
uint8_t Odometry_RouteReady(uint64_t epoch){
 uint8_t ready;taskENTER_CRITICAL();
 ready=(uint8_t)(epoch&&embedded_snapshot.epoch==epoch&&embedded_snapshot.valid&&
  !embedded_snapshot.continuity_lost&&embedded_route_profile&&
  embedded_generation==config_generation&&!reset_requested&&!loss);
 taskEXIT_CRITICAL();return ready;
}
static void step(uint64_t now){
 Input e;uint8_t blob[20],address;uint32_t serial;uint64_t old_epoch;F103Pose pose;VehicleStorage_Status storage;unsigned budget=32;
 BaseType_t received;
 taskENTER_CRITICAL();received=xQueueReceive(config,blob,0);
 if(received==pdPASS)applied_generation=config_generation;
 taskEXIT_CRITICAL();
 if(received==pdPASS){
  autonomous_startup=0;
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
 /* Cold boot needs no USB/PC command. Retry only before ANY valid trajectory.
  * Once valid, sensor loss remains a latched segment break, never a silent bridge.
  * Explicit host configuration always wins and cancels autonomous warm-up retries. */
 if(autonomous_startup&&storage.ready&&now>=next_startup&&(!live.configured||live.fault_latched)){
  accepting=0;MotorCAN_CancelOdometry();xQueueReset(input);loss=0;reset_requested=0;
  profile(blob);(void)OdomLive_Configure(&live,blob,20,now);
  next_startup=now+4000000u;accepting=1;
 }
 while(budget--&&xQueueReceive(input,&e,0)==pdPASS){
  if(e.kind==2)OdomLive_Tx(&live,(uint8_t)e.id,e.serial,e.t);
  else if(e.kind==3)OdomLive_Cancel(&live,(uint8_t)e.id,e.serial,e.t);
  else OdomLive_Rx(&live,e.id,e.p,e.n,e.t);
 }
 /* F103的timing_overrun是历史锁存诊断，恢复后的新样本仍保留该位。
  * 用有效源时刻/单调性/采样间隔判定连续性，不永久拒收后续正常gyro。
  * 真实I2C故障、未同步、过期、来源重启与EKF断段门禁保持。 */
 if(F103Link_GetPose(&pose)&&pose.gyro_valid&&!pose.i2c_fault){
  if(pose.accel_valid)OdomLive_Inertial(&live,pose.f407_sample_time_us,pose.f103_boot_id,
       pose.gyro_rads,pose.level_acc_mps2,now,pose.rest_detected);
  else if(!live.ekf.have_accel)OdomLive_GyroRest(&live,pose.f407_sample_time_us,pose.f103_boot_id,pose.gyro_rads[2],now,
   (uint8_t)(pose.rest_detected&&isfinite(pose.gyro_rads[0])&&isfinite(pose.gyro_rads[1])&&
    fabsf(pose.gyro_rads[0])<.05f&&fabsf(pose.gyro_rads[1])<.05f));
 }
 OdomLive_Process(&live,now);
 if(live.snapshot.valid)autonomous_startup=0;
 if(!live.pending)MotorCAN_CancelOdometry();
 if(MotorCAN_GetQueueFree()>=28u){
  address=OdomLive_Query(&live,now,&serial);
  if(address&&MotorCAN_QueueOdometry(address,serial)==MOTOR_CAN_OK)OdomLive_QueryQueued(&live,address,serial,now);
 }
 publish(now);
}
static void task(void *arg){TickType_t wake=xTaskGetTickCount();(void)arg;for(;;){step(VehicleTime_NowUs());vTaskDelayUntil(&wake,pdMS_TO_TICKS(5));}}
void Odometry_Start(void){configASSERT(xTaskCreateStatic(task,"Odometry",2048,0,5,stack,&tcb));}
