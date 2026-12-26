#include "firmware_version.h"
#include "vehicle_app.h"
#include "config.h"
#include "vehicle_wire.h"
#include "vehicle_time.h"
#include "odometry_port.h"
#include "wifi_port.h"
#include "route_control.h"
#include "odometry_profile.h"
__weak uint8_t F103Link_Wireless(void){return 0;}
__weak void WifiPort_Start(void){}
__weak void WifiPort_Tick(void){}
__weak uint8_t Odometry_RouteReady(uint64_t epoch){(void)epoch;return 0;}
__weak uint8_t Odometry_GetSnapshot(OdomSnapshot *o,uint8_t *why){(void)o;(void)why;return 0;}
__weak uint8_t Route_Configure(RouteControl *r,const uint8_t *p,uint16_t n){(void)r;(void)p;(void)n;return 0;}
__weak uint8_t Route_Start(RouteControl *r,const RoutePose *p,uint32_t t){(void)r;(void)p;(void)t;return 0;}
__weak void Route_Stop(RouteControl *r,uint8_t why){(void)r;(void)why;}
__weak void Route_Step(RouteControl *r,const RoutePose *p,uint32_t t,uint8_t a,float *v,float *w){(void)r;(void)p;(void)t;(void)a;*v=*w=0;}
static RouteControl route;
static uint32_t route_control_epoch,route_step_ms,route_output_ms;
/* Keep feedback/STOP checks at 20 ms; four fragmented F1 commands must not
 * consume every control step on the same FIFO used by the 0x29 feedback. */
#define ROUTE_STEP_MS 20u
#define ROUTE_OUTPUT_MS 50u
#define ROUTE_OUTPUT_LIMIT_MS 100u

__weak void Odometry_Init(void){}
__weak void Odometry_Start(void){}
__weak uint8_t Odometry_Configure(const uint8_t *p,uint16_t n){(void)p;(void)n;return APP_UNSUPPORTED;}
__weak uint16_t Odometry_Telemetry(uint8_t *p){(void)p;return 0;}
__weak void Odometry_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t t){(void)id;(void)p;(void)n;(void)t;}
__weak void Odometry_Invalidate(void){}
#include "pps_output.h"
#include "vehicle_storage.h"
#include "arm_link.h"
#include "f103_link.h"
#include "motor_can.h"
#include "chassis.h"
#include "usb_device.h"
#include "FreeRTOS.h"
#include "task.h"
#include "queue.h"
#include <string.h>
extern IWDG_HandleTypeDef hiwdg;
typedef struct { uint8_t seq; uint16_t n; uint8_t p[256]; } AppReply;
typedef struct { uint64_t us; uint32_t id; uint8_t n,p[8]; } CanSample;
static volatile uint32_t beats[HB_COUNT],fatal_reason,stop_latch,lease_ms,lease_active,usb_reset;
static volatile uint8_t mode;
static uint32_t previous_fault,last_token,reply_drops,telemetry_drops;
static volatile uint32_t control_epoch=1;
static volatile uint8_t motion_inhibit;
static volatile uint32_t stop_generation;
static uint32_t stack_min[6];
static uint32_t last_control_ms;
static uint8_t geometry_valid,velocity_active,enable_requested;
static float wheel_radius,track_width,gear_ratio=8,max_rpm=600;
static float target_left,target_right,wheel_target[4];
static uint32_t drive_received_ms;
static uint8_t drive_start_pending;
static uint8_t wheel_control,velocity_dirty,clear_requested,echo_dirty=1;
static volatile uint8_t ping_active;
/* Stop先排队，随后四轮回响策略原子入队；DEBUG读才能跟在其后。 */
uint8_t VehicleApp_OdometryEchoReady(void){return !stop_latch&&!echo_dirty;}
static uint8_t ping_node,ping_phase,scan_node,scan_fn=0x20u,scan_fast,scan_fast_node;
static uint32_t ping_next,scan_next,ping_deadline;
static uint8_t ping_result,can_packet_seq,can_gap;
static uint32_t motor_seen[4];static uint8_t motor_version[4][2],motor_seen_valid[4];
static uint8_t drive_native(uint8_t address,uint8_t fn,uint8_t has_param,uint8_t value) {
 uint8_t b[6]={0xC5u,0,0,0,0,0x5Cu},sum;uint8_t size=has_param?6u:5u;
 b[1]=address;b[2]=fn;if(has_param)b[3]=value;
 sum=(uint8_t)(b[0]+b[1]+b[2]+(has_param?b[3]:0));b[size-2]=sum;b[size-1]=0x5Cu;
 return MotorCAN_QueueRawCommand(b,size)==MOTOR_CAN_OK;
}
static QueueHandle_t replies,can_samples;
static StaticQueue_t replies_cb,can_cb;
static uint8_t replies_mem[8*sizeof(AppReply)],can_mem[32*sizeof(CanSample)];
static uint16_t telemetry_period;
static uint8_t telemetry_mask;
static uint64_t next_telemetry;
static uint32_t applied_config_generation;
static uint8_t reset_node,reset_seq;
static uint64_t reset_release_us;
static TaskHandle_t handles[6];
static StaticTask_t tcbs[6];
static StackType_t supervisor_stack[512],motor_stack[1024],gateway_stack[2048],arm_stack[1024],storage_stack[1536],diag_stack[512];
static int recent(uint32_t now,uint32_t then,uint32_t ms) { return (uint32_t)(now-then)<=ms; }
void VehicleApp_Heartbeat(unsigned id) { if(id<HB_COUNT) beats[id]=HAL_GetTick(); }
uint8_t VehicleApp_Healthy(void) { return fatal_reason==0; }
uint8_t VehicleApp_Mode(void) { return mode; }
/* 租约是运动授权的时间门禁，且仍须同时满足无故障、无运动锁定；通信在线本身不授予运动权限。 */
uint8_t VehicleApp_LeaseActive(void) { return lease_active&&!fatal_reason&&!motion_inhibit&&recent(HAL_GetTick(),lease_ms,350); }
uint8_t VehicleApp_ValidateConfig(const uint8_t *p,uint16_t n) {
 float l,r,lo[6],hi[6],q[6];unsigned i;
 if(n!=68||p[0]!=1||p[1]>3||p[2]||p[3]) return 0;
 if((p[1]&1)&&!VW_Differential(0,0,VW_F32(p+4),VW_F32(p+8),VW_F32(p+12),VW_F32(p+16),&l,&r)) return 0;
 if(p[1]&2) {
  for(i=0;i<6;i++) {lo[i]=VW_F32(p+20+i*4);hi[i]=VW_F32(p+44+i*4);q[i]=(lo[i]+hi[i])*0.5f;if(lo[i]<-12.566371f||hi[i]>12.566371f) return 0;}
  if(!VW_JointsValid(q,lo,hi)) return 0;
 }
 return 1;
}
/* 高优先级任务/中断只撤销授权并置停止标记，实际总线停止操作交给各业务任务执行。 */
void VehicleApp_Stop(void) {
 /* STOP代次不随停车完成清零，防止旧命令在stop_latch已处理后重新提交。 */
 uint32_t key=__get_PRIMASK();__disable_irq();stop_generation++;
 /* STOP同时废止线上旧控制纪元：尚未进入解析函数的旧帧也不再准入。
  * 纪元只由新状态查询取得；保留stop_generation保护已经进入函数的请求。 */
 if(++control_epoch==0u)control_epoch=1u;
 Route_Stop(&route,ROUTE_USER_STOP);stop_latch=1;drive_start_pending=0;lease_active=0;velocity_active=0;velocity_dirty=0;enable_requested=0;clear_requested=0;ping_active=0;echo_dirty=1;ArmLink_Stop();__set_PRIMASK(key);
}
void VehicleApp_UsbReset(void) { usb_reset=1;VehicleApp_Stop(); }
void VehicleApp_Fatal(uint32_t reason) {
 __disable_irq();fatal_reason=reason;RTC->BKP1R=reason;
 /* A damaged stack/heap is not a valid context for CAN, USB or RTOS calls.
    IWDG is intentionally not refreshed. Motor drivers need an independent
    hardware enable/estop for protection during this reset interval. */
 for(;;) __NOP();
}
void VehicleApp_Reply(uint8_t seq,const uint8_t *p,uint16_t n) {
 AppReply r;if(n>256) return;r.seq=seq;r.n=n;memcpy(r.p,p,n);
 if(xQueueSend(replies,&r,0)!=pdPASS) reply_drops++;
}
void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp) {
 CanSample s;
 Odometry_CanRx(id,p,n,stamp);
 /* MotorCAN_Process任务调用；只认带校验和的本次版本回复，不把USB ACK当电机在线。 */
 if(n==8u&&p[0]==0xC5u&&p[1]>=1u&&p[1]<=4u&&p[2]==0x20u&&p[3]==1u&&p[7]==0x5Cu) {
  uint8_t k,sum=0;for(k=0;k<6;k++)sum=(uint8_t)(sum+p[k]);
  if(sum==p[6]) {k=(uint8_t)(p[1]-1u);motor_seen[k]=HAL_GetTick();motor_seen_valid[k]=1;motor_version[k][0]=p[4];motor_version[k][1]=p[5];}
 }
 if(!(telemetry_mask&4)||mode!=APP_DEBUG) return;
 s.us=stamp;s.id=id;s.n=n>8?8:n;memset(s.p,0,8);memcpy(s.p,p,s.n);
 if(xQueueSend(can_samples,&s,0)!=pdPASS){
  /* 丢弃断流前尚未发送的前缀，确保序号跳变正好位于新数据之前。 */
  taskENTER_CRITICAL();telemetry_drops+=(uint32_t)uxQueueMessagesWaiting(can_samples)+1u;xQueueReset(can_samples);can_gap=1;taskEXIT_CRITICAL();
 }
}
static void refresh_lease(void) { lease_ms=HAL_GetTick();lease_active=1; }
/* 手册已定义的只读查询；未知扩展码不享有NORMAL免授权通道。 */
static uint8_t legacy_readonly(uint8_t fn) {
 switch(fn) {
 case 0x20:case 0x21:case 0x22:case 0x23:case 0x24:case 0x25:case 0x26:
 case 0x27:case 0x28:case 0x29:case 0x2A:case 0x2B:case 0x2C:case 0x2D:
 case 0x2E:case 0x2F:case 0x30:case 0x31:case 0x32:return 1;
 default:return 0;
 }
}
uint8_t VehicleApp_LegacyAllowed(const uint8_t *p,uint16_t n) {
 uint8_t fn=0;
 if(!n) return 0;
 if((p[0]==1||p[0]==5)&&n==1) return 1;
 if(p[0]==3&&n==2&&(p[1]==1||p[1]==2||p[1]==3)) { VehicleApp_Stop();return 1; }
 if((p[0]==4&&n>=7)||(p[0]==6&&n>=11)) {
  fn=p[(p[0]==4)?4:8];
  /* Original driver's read commands remain usable in NORMAL. */
  /* 只读累计位置不与RPM回复竞争；仅RPM查询/可能复位状态的操作断段。 */
  if(fn==0x29u||fn<0x10u)Odometry_Invalidate();
  if(legacy_readonly(fn)&&n==((p[0]==4)?7u:11u)&&p[(p[0]==4)?1:5]==5u) return 1;
  if(fn==0x6F) return mode==APP_DEBUG||p[(p[0]==4)?5:9]==1u; /* Legacy Ping opens echo before reading version. */
  if(fn==0xFC) { VehicleApp_Stop();return 1; }
 }
 if(!VehicleStorage_BootConfirmed()||mode!=APP_DEBUG||fatal_reason||motion_inhibit||stop_latch) return 0;
 refresh_lease();return 1;
}
/* 监督任务检查各任务心跳及 350 ms 租约；故障后撤销运动并停止喂狗，不掩盖任务卡死。 */
static void supervisor(void *arg) {
 TickType_t wake=xTaskGetTickCount();uint32_t start=HAL_GetTick(),now;unsigned i;uint32_t bad;(void)arg;
 for(;;) {
  now=HAL_GetTick();bad=0;
  if(now-start>1000) for(i=0;i<HB_COUNT;i++) if(!recent(now,beats[i],i==HB_STORAGE?500:(i==HB_DIAG?1000:100))) bad|=1u<<i;
  if(bad) { fatal_reason=0x10000|bad;RTC->BKP1R=fatal_reason;VehicleApp_Stop(); }
  if(lease_active&&!recent(now,lease_ms,350)) VehicleApp_Stop();
  if(!fatal_reason) (void)HAL_IWDG_Refresh(&hiwdg);
  vTaskDelayUntil(&wake,pdMS_TO_TICKS(5));
 }
}
static RoutePose route_pose(void){
 OdomSnapshot o;RoutePose p={0};uint8_t why;
 if(Odometry_GetSnapshot(&o,&why)){p.x=o.x_m;p.y=o.y_m;p.yaw=o.yaw_rad;p.stamp=o.time_us;p.epoch=o.epoch;p.valid=o.valid&&!o.continuity_lost&&Odometry_RouteReady(o.epoch);}
 return p;
}
static void route_step(uint32_t now){
 RouteControl next;RoutePose pose;float v,w,rpm[4],lr,rr;uint32_t admitted=stop_generation;uint8_t blocked=0;
 if(route.state!=ROUTE_RUNNING||now-route_step_ms<ROUTE_STEP_MS)return;route_step_ms=now;next=route;pose=route_pose();
 Route_Step(&next,&pose,now,VehicleApp_LeaseActive()&&mode==APP_NORMAL&&!stop_latch,&v,&w);
 if(next.state!=ROUTE_RUNNING){
  taskENTER_CRITICAL();if(admitted==stop_generation&&route.state==ROUTE_RUNNING)route=next;taskEXIT_CRITICAL();
  VehicleApp_Stop();return;
 }
 lr=(v-.5f*ODOM_PROFILE_TRACK_M*w)*60.0f/(3.14159265358979323846f*ODOM_PROFILE_DIAMETER_M);
 rr=(v+.5f*ODOM_PROFILE_TRACK_M*w)*60.0f/(3.14159265358979323846f*ODOM_PROFILE_DIAMETER_M);
 for(unsigned i=0;i<4;i++)rpm[i]=(i<2?lr:rr)*(next.dirs[i]?-1.0f:1.0f);
 taskENTER_CRITICAL();
 if(admitted==stop_generation&&route.state==ROUTE_RUNNING&&route_control_epoch==control_epoch&&VehicleApp_LeaseActive()&&!stop_latch&&Odometry_RouteReady(pose.epoch)){
  uint8_t first=(uint8_t)(!velocity_active||!wheel_control);
  route=next;
  if(first||now-route_output_ms>=ROUTE_OUTPUT_MS) {
   /* Wait behind current CAN work rather than burying the wheel read under
    * another batch. A healthy lease is not permission to hold stale output. */
   if(!velocity_dirty&&!ping_active&&!echo_dirty&&MotorCAN_GetQueueFree()>=28u) {
    if(first)drive_start_pending=1;
    memcpy(wheel_target,rpm,sizeof(rpm));wheel_control=1;velocity_active=velocity_dirty=1;
    drive_received_ms=route_output_ms=now;
   }else if(now-route_output_ms>=ROUTE_OUTPUT_LIMIT_MS) {
    Route_Stop(&route,ROUTE_AUTH_LOSS);blocked=1;
   }
  }
 }
 taskEXIT_CRITICAL();
 if(blocked)VehicleApp_Stop();
}
/* 单次有界控制步可独立验证；电机控制不等待USB、Flash或诊断消费者。 */
static void motor_step(uint32_t now) {
 static uint32_t last_bus_off;MotorCAN_Diagnostics_t can;
 route_step(now);
  MotorCAN_GetDiagnostics(&can);
  /* 总线故障后置运动锁定；总线恢复不应自动恢复上一条速度命令。 */
  if(can.bus_off_count!=last_bus_off) { last_bus_off=can.bus_off_count;motion_inhibit=1;VehicleApp_Stop(); }
  if(stop_latch) {
   if(Chassis_EmergencyStop()==MOTOR_CAN_OK) stop_latch=0;
   F103Link_SetVehicleMotion(0,0,0);
  } else if(!fatal_reason&&!motion_inhibit) {
   if(echo_dirty) {if(Chassis_SetCommandEcho(mode==APP_DEBUG)==MOTOR_CAN_OK)echo_dirty=0;}
   if(clear_requested&&!echo_dirty) {
    taskENTER_CRITICAL();
    if(clear_requested&&!stop_latch&&!echo_dirty&&!fatal_reason&&!motion_inhibit)
     if(Chassis_ClearFaults()==MOTOR_CAN_OK)clear_requested=0;
    taskEXIT_CRITICAL();
   }
   if(ping_active&&(!can.initialized||!can.listening||(int32_t)(now-ping_deadline)>=0)) {
    ping_result=(!can.initialized||!can.listening)?APP_NOT_READY:APP_IO_ERROR;
    ping_active=0;echo_dirty=1; /* 终止探测，持续尝试恢复模式回响；不自动重开探测。 */
   }
   if(ping_active) {
    if((int32_t)(now-ping_next)>=0) {
     uint8_t ok=drive_native((uint8_t)(ping_node+1u),ping_phase==1?0x20u:0x6Fu,ping_phase!=1,ping_phase==0?0u:(mode==APP_DEBUG?0u:1u));
     if(ok){ping_next=now+60u;if(++ping_phase==3u){ping_phase=0;if(++ping_node==4u){ping_active=0;echo_dirty=1;}}}
    }
   }
   if(mode==APP_DEBUG&&!velocity_dirty&&!ping_active&&(int32_t)(now-scan_next)>=0&&MotorCAN_GetQueueFree()>=30u&&telemetry_period&&(telemetry_mask&4)&&uxQueueSpacesAvailable(can_samples)>=16u&&F103Link_UsbFree()>=6u) {
    /* 低优先级DEBUG查询只占少量空闲槽；入队后仍至少29槽可用，
     * 为要求28空槽的轮速采样保留准入机会，避免高优先级扫描长期饿死里程计。 */
    uint8_t address=(uint8_t)((scan_fast?scan_fast_node:scan_node)+1u),fn=scan_fast?0x31u:scan_fn;
    if(fn==0x29u)fn=0x2Cu; /* 0x29由独立里程事务所有，不能与DEBUG扫描争抢无ID回复。 */
    if(drive_native(address,fn,0,0)) {
     scan_next=now+20u;
     if(scan_fast)scan_fast_node=(uint8_t)((scan_fast_node+1u)%4u);
     else if(++scan_node==4u){scan_node=0;if(++scan_fn>0x32u)scan_fn=0x20u;}
     scan_fast^=1u;
    }
   }
   /* 排队失败必须撤销租约，不能回ACK后默默丢弃使能/失能。 */
   if(enable_requested&&!echo_dirty&&!ping_active) {
    MotorCAN_Result_t sent=MOTOR_CAN_OK;
    /* 独立使能也必须在最后入队处检查撤权，不只保护速度批次。 */
    taskENTER_CRITICAL();
    if(enable_requested&&lease_active&&!stop_latch&&!fatal_reason&&!motion_inhibit) {
     sent=Chassis_Enable(enable_requested==1);enable_requested=0;
    }
    taskEXIT_CRITICAL();if(sent!=MOTOR_CAN_OK)VehicleApp_Stop();
   }
   if(velocity_active&&!echo_dirty&&!ping_active&&now-last_control_ms>=10) {
    MotorCAN_Result_t sent=MOTOR_CAN_OK;
    /* 短临界区把最后撤权检查与整批入队绑定；STOP不能夹在检查和入队之间。
     * 100ms以上的旧按键目标直接丢弃，不在任务恢复后突然启动。 */
    taskENTER_CRITICAL();
    if(!stop_latch&&lease_active&&velocity_active) {
     if(wheel_control&&velocity_dirty) {
      if((uint32_t)(HAL_GetTick()-drive_received_ms)>100u)sent=MOTOR_CAN_QUEUE_FULL;
      else sent=drive_start_pending?Chassis_StartWheelRPM(wheel_target,100):Chassis_SetWheelRPM(wheel_target,100);
      velocity_dirty=0;drive_start_pending=0;
     } else if(!wheel_control&&velocity_dirty){
      /* 新目标只提交一次，保留最新目标合并；不每10ms重复四帧挤占里程查询。 */
      if((uint32_t)(HAL_GetTick()-drive_received_ms)>100u)sent=MOTOR_CAN_QUEUE_FULL;
      else sent=Chassis_SetDifferentialRPM(target_left,target_right,100);
      velocity_dirty=0;
     }
    }
    taskEXIT_CRITICAL();
    if(sent!=MOTOR_CAN_OK)VehicleApp_Stop();
    if(wheel_control&&lease_active)F103Link_SetVehicleMotion(0.01f,0,150);
    last_control_ms=now;
   }
  }
  MotorCAN_Process();VehicleApp_Heartbeat(HB_MOTOR);
}
static void motor_task(void *arg) {
 TickType_t wake=xTaskGetTickCount();(void)arg;
 for(;;){motor_step(HAL_GetTick());vTaskDelayUntil(&wake,pdMS_TO_TICKS(1));}
}
static void gateway_task(void *arg) {
 TickType_t wake=xTaskGetTickCount();(void)arg;
 for(;;) { WifiPort_Tick();VehicleApp_GatewayTick();F103Link_Process();VehicleApp_Heartbeat(HB_GATEWAY);vTaskDelayUntil(&wake,pdMS_TO_TICKS(1)); }
}
static void arm_task(void *arg) {
 TickType_t wake=xTaskGetTickCount();(void)arg;
 for(;;) {
  uint8_t active=APP_ARM_INTERFACE_ENABLED;
  if(!active) { VehicleStorage_Status storage;VehicleStorage_GetStatus(&storage);active=storage.backend==3; }
  if(active) ArmLink_Process();
  /* Uncommissioned idle arm: keep its heartbeat and bounded OTA discovery,
     but do not wake at 1 kHz just because chassis DEBUG is selected. */
  VehicleApp_Heartbeat(HB_ARM);
  vTaskDelayUntil(&wake,pdMS_TO_TICKS(active&&mode==APP_DEBUG?1:10));
 }
}
static void diagnostics(void *arg) {
 unsigned i;(void)arg;
 for(;;) {
  for(i=0;i<6;i++) if(handles[i]) stack_min[i]=(uint32_t)uxTaskGetStackHighWaterMark(handles[i]);
  VehicleApp_Heartbeat(HB_DIAG);vTaskDelay(pdMS_TO_TICKS(mode==APP_DEBUG?250:500));
 }
}
void VehicleApp_Init(void) {
 unsigned i;telemetry_mask=1;telemetry_period=20;VehicleTime_Init();PpsOutput_Init();F103Link_Init();previous_fault=RTC->BKP1R;RTC->BKP1R=0;
 replies=xQueueCreateStatic(8,sizeof(AppReply),replies_mem,&replies_cb);
 can_samples=xQueueCreateStatic(32,sizeof(CanSample),can_mem,&can_cb);configASSERT(replies&&can_samples);
 Odometry_Init();ArmLink_Init();VehicleStorage_Init();for(i=0;i<HB_COUNT;i++) beats[i]=HAL_GetTick();
}
/* 栈数组单位是 StackType_t，不是字节；任务和队列静态分配，优先级高的监督任务不做长耗时总线事务。 */
void VehicleApp_Start(void) {
 /* defaultTask is only a bootstrap. All application allocations are static. */
 Odometry_Start();WifiPort_Start();
 handles[0]=xTaskCreateStatic(supervisor,"Supervisor",512,0,11,supervisor_stack,&tcbs[0]);
 handles[1]=xTaskCreateStatic(motor_task,"MotorControl",1024,0,10,motor_stack,&tcbs[1]);
 handles[2]=xTaskCreateStatic(gateway_task,"ImuUsbGateway",2048,0,9,gateway_stack,&tcbs[2]);
 handles[3]=xTaskCreateStatic(arm_task,"ArmLink",1024,0,9,arm_stack,&tcbs[3]);
 handles[4]=xTaskCreateStatic(VehicleStorage_Task,"StorageUpdate",1536,0,4,storage_stack,&tcbs[4]);
 handles[5]=xTaskCreateStatic(diagnostics,"Diagnostics",512,0,2,diag_stack,&tcbs[5]);
 configASSERT(handles[0]&&handles[1]&&handles[2]&&handles[3]&&handles[4]&&handles[5]);
}
uint8_t VehicleApp_Command(uint8_t cmd,uint8_t seq,const uint8_t *p,uint16_t n) {
 uint8_t r[256],result=APP_INVALID;uint16_t rn=2;unsigned i;float q[6],lo[6],hi[6],l,rr;
 ArmLink_Status arm;VehicleStorage_Status store;uint32_t token;
 const uint32_t admitted_stop=stop_generation;
 if(cmd!=0x40) return 0;
 r[1]=n?p[0]:0;
 if(!n) goto reply;
 switch(p[0]) {
 case 1:
  if(n!=1) break;
  memset(r,0,96);r[1]=1;r[2]=1;r[3]=mode;VW_P32(r+4,CAR_FIRMWARE_BUILD_ID);VW_P64(r+8,VehicleTime_NowUs());
  VW_P32(r+16,control_epoch);VW_P32(r+20,fatal_reason);VW_P32(r+24,previous_fault);
  VW_P32(r+28,reply_drops);VW_P32(r+32,telemetry_drops);VW_P32(r+36,(uint32_t)xPortGetFreeHeapSize());
  for(i=0;i<6;i++) VW_P32(r+40+i*4,stack_min[i]);
  r[64]=geometry_valid;r[65]=(uint8_t)lease_active;r[66]=(uint8_t)(velocity_active|(motion_inhibit<<1));
  ArmLink_GetStatus(&arm);r[67]=arm.online;r[68]=arm.synced;r[69]=arm.homed;
  VehicleStorage_GetStatus(&store);r[70]=store.ready;r[71]=store.image_verified;
  VW_P32(r+72,last_token);VW_P32(r+76,0x00005FFFu|(F103Link_Wireless()?0x2000u:0)); /* bit6 internal OTA, bit7 node W25Q32 loader */
  rn=80;result=APP_OK;break;
 case 2:
  if(n!=2||p[1]>APP_MAINTENANCE) break;
  if(F103Link_Wireless()&&p[1]!=APP_NORMAL){result=APP_LOCKED;break;}
  VehicleStorage_GetStatus(&store);if(store.busy||reset_node||store.backend>1) { result=APP_BUSY;break; }
  xQueueReset(can_samples);can_gap=1;
  VehicleApp_Stop();mode=p[1];last_token=0;telemetry_mask=mode==APP_DEBUG?7:1;telemetry_period=mode==APP_MAINTENANCE?0:(F103Link_Wireless()?100:20);echo_dirty=1;
  result=APP_OK;break;
 case 3:
  if(n!=1) break;VehicleApp_Stop();result=APP_OK;break;
 case 4:
  /* bit12: epoch-bound recovery acknowledgement; reject legacy one-byte unlock. */
  if(n!=5||VW_U32(p+1)!=control_epoch) break;
  if(fatal_reason||lease_active||stop_latch) { result=APP_LOCKED;break; }
  { MotorCAN_Diagnostics_t d;MotorCAN_GetDiagnostics(&d);
    if(!d.initialized||!d.listening) {result=APP_NOT_READY;break;} }
  { uint32_t key=__get_PRIMASK();__disable_irq();
    /* CAN诊断期间若已STOP，不再解除其保留的运动锁。 */
    if(admitted_stop!=stop_generation||VW_U32(p+1)!=control_epoch||fatal_reason||lease_active||stop_latch) {
     __set_PRIMASK(key);result=APP_LOCKED;break;
    }
    /* 最后恢复检查与解除锁同属短原子区，不复用此前HAL快照。 */
    if(!MotorCAN_RecoveryReady()) {__set_PRIMASK(key);result=APP_NOT_READY;break;}
    motion_inhibit=0;result=APP_OK;__set_PRIMASK(key);
  }break;
 case 5:
  if(n!=5||VW_U32(p+1)!=control_epoch) break;
  if(!VehicleStorage_BootConfirmed()||fatal_reason||motion_inhibit||mode==APP_MAINTENANCE) { result=APP_LOCKED;break; }
  {
   /* 续租与最终STOP代次检查同属PRIMASK短原子区；连USB IRQ也不得夹入。
    * 停车已处理、stop_latch清零后，旧心跳仍以admitted_stop判为过期。 */
   uint32_t key=__get_PRIMASK();__disable_irq();
   if(admitted_stop!=stop_generation||stop_latch||fatal_reason||motion_inhibit||mode==APP_MAINTENANCE||VW_U32(p+1)!=control_epoch) {
    __set_PRIMASK(key);result=APP_LOCKED;break;
   }
   refresh_lease();__set_PRIMASK(key);
  }
  result=APP_OK;break;
 case 0x10:
  if(n!=17) break;
  if(mode!=APP_DEBUG||lease_active) { result=APP_LOCKED;break; }
  if(!VW_Differential(0,0,VW_F32(p+1),VW_F32(p+5),VW_F32(p+9),VW_F32(p+13),&l,&rr)) break;
  wheel_radius=VW_F32(p+1);track_width=VW_F32(p+5);gear_ratio=VW_F32(p+9);max_rpm=VW_F32(p+13);geometry_valid=1;result=APP_OK;break;
 case 0x11:
  if(n!=17||VW_U32(p+1)!=control_epoch) break;
  token=VW_U32(p+5);if(!token||(int32_t)(token-last_token)<=0) break;
  if(route.state==ROUTE_RUNNING){result=APP_LOCKED;break;}
  if(!VehicleStorage_BootConfirmed()||fatal_reason||motion_inhibit||mode!=APP_NORMAL||!geometry_valid||stop_latch) { result=APP_LOCKED;break; }
  if(!VW_Differential(VW_F32(p+9),VW_F32(p+13),wheel_radius,track_width,gear_ratio,max_rpm,&l,&rr)) break;
  /* 参数换算期间可能被USB断线/监督STOP抢占；最后门禁与提交必须原子完成。 */
  taskENTER_CRITICAL();
  if(route.state==ROUTE_RUNNING||admitted_stop!=stop_generation||stop_latch||fatal_reason||motion_inhibit||mode!=APP_NORMAL||!geometry_valid) {
   taskEXIT_CRITICAL();result=APP_LOCKED;break;
  }
  target_left=l;target_right=rr;wheel_control=0;velocity_active=1;velocity_dirty=1;drive_received_ms=HAL_GetTick();last_token=token;refresh_lease();taskEXIT_CRITICAL();
  F103Link_SetVehicleMotion(VW_F32(p+9),VW_F32(p+13),150);result=APP_OK;break;
 case 0x12:
  if(n!=6||VW_U32(p+1)!=control_epoch||p[5]>1) break;
  if(route.state==ROUTE_RUNNING){result=APP_LOCKED;break;}
  if(!VehicleStorage_BootConfirmed()||mode==APP_MAINTENANCE||fatal_reason||motion_inhibit||stop_latch) { result=APP_LOCKED;break; }
  /* 使能同样不能越过刚发生的撤权；不要只保护四轮速度0x13而漏掉独立0x12。 */
  taskENTER_CRITICAL();
  if(route.state==ROUTE_RUNNING||admitted_stop!=stop_generation||stop_latch||fatal_reason||motion_inhibit||mode==APP_MAINTENANCE) {
   taskEXIT_CRITICAL();result=APP_LOCKED;break;
  }
  enable_requested=p[5]?1:2;refresh_lease();taskEXIT_CRITICAL();result=APP_OK;break;
 case 0x13: /* 一次USB事务、四个目标同批入CAN；不按四次串行ACK调度。 */
  if(n!=25||VW_U32(p+1)!=control_epoch)break;
  if(route.state==ROUTE_RUNNING){result=APP_LOCKED;break;}
  token=VW_U32(p+5);if(!token||(int32_t)(token-last_token)<=0)break;
  if(!VehicleStorage_BootConfirmed()||fatal_reason||motion_inhibit||mode==APP_MAINTENANCE||stop_latch||ping_active||echo_dirty||enable_requested||clear_requested){result=APP_LOCKED;break;}
  for(i=0;i<4;i++){q[i]=VW_F32(p+9+i*4);if(!(q[i]>=-6000.0f&&q[i]<=6000.0f))break;}if(i!=4)break;
   {MotorCAN_Diagnostics_t d;MotorCAN_GetDiagnostics(&d);
    /* 不把一次按键挂在拥堵CAN后面等几秒；未就绪立即返回，绝不延后重试。 */
    if(!d.initialized||!d.listening){result=APP_NOT_READY;break;}
    if(MotorCAN_YieldQueries()<MOTOR_CAN_TX_QUEUE_DEPTH-4u){result=APP_BUSY;break;}}
   taskENTER_CRITICAL();
   /* USB复位/监督STOP可能发生在上面CAN检查期间；提交前必须再看撤权标记。 */
   if(route.state==ROUTE_RUNNING||admitted_stop!=stop_generation||stop_latch||fatal_reason||motion_inhibit||mode==APP_MAINTENANCE||ping_active||echo_dirty||enable_requested||clear_requested) {
    taskEXIT_CRITICAL();result=APP_LOCKED;break;
   }
   if(!velocity_active||!wheel_control)drive_start_pending=1;
   memcpy(wheel_target,q,4*sizeof(float));wheel_control=1;velocity_active=1;velocity_dirty=1;
   drive_received_ms=HAL_GetTick();last_token=token;refresh_lease();taskEXIT_CRITICAL();
  F103Link_SetVehicleMotion(0.01f,0,150);result=APP_OK;break;
 case 0x14: /* 仅停止时执行有界探测；NORMAL最后自动恢复回响关闭。 */
  if(n!=1)break;if(lease_active||velocity_active||ping_active||mode==APP_MAINTENANCE||stop_latch||fatal_reason||motion_inhibit){result=APP_BUSY;break;}
  {MotorCAN_Diagnostics_t d;MotorCAN_GetDiagnostics(&d);if(!d.initialized||!d.listening){result=APP_NOT_READY;break;}}
  { uint32_t key=__get_PRIMASK();__disable_irq();
    /* 只读探测也会打开回响，不能在STOP清掉探测后由旧请求重新排入。 */
    if(admitted_stop!=stop_generation||lease_active||velocity_active||ping_active||mode==APP_MAINTENANCE||stop_latch||fatal_reason||motion_inhibit) {
     __set_PRIMASK(key);result=APP_LOCKED;break;
    }
    memset(motor_seen_valid,0,sizeof(motor_seen_valid));ping_node=0;ping_phase=0;ping_next=HAL_GetTick();ping_deadline=ping_next+1500u;ping_result=APP_OK;ping_active=1;result=APP_OK;
    __set_PRIMASK(key);
  }break;
 case 0x15:
  if(n!=1)break;memset(r,0,40);r[1]=0x15;r[2]=1;r[3]=mode;r[4]=(echo_dirty||ping_active)?2:(mode==APP_DEBUG?1:0);r[5]=ping_active;r[7]=ping_result;
  for(i=0;i<4;i++){uint32_t age=motor_seen_valid[i]?(uint32_t)(HAL_GetTick()-motor_seen[i]):0xFFFFFFFFu;if(age<=5000u)r[6]|=(uint8_t)(1u<<i);VW_P32(r+8+i*8,age);r[12+i*8]=motor_version[i][0];r[13+i*8]=motor_version[i][1];}
  rn=40;result=APP_OK;break;
 case 0x16:
  if(n!=5||VW_U32(p+1)!=control_epoch)break;
  { uint32_t key=__get_PRIMASK();__disable_irq();
    /* 清故障改变驱动安全状态：检查和置位必须同属STOP不可插入的短提交区。 */
    if(admitted_stop!=stop_generation||VW_U32(p+1)!=control_epoch||lease_active||velocity_active||stop_latch||mode==APP_MAINTENANCE||fatal_reason) {
     __set_PRIMASK(key);result=APP_LOCKED;break;
    }
    clear_requested=1;result=APP_OK;__set_PRIMASK(key);
  }break;
 case 0x20: {
  uint16_t period;
  if(n!=4||p[1]>7) break;
  /* 拒绝非法周期不应顺带关闭正在运行的遥测；所有字段通过后才一起提交。 */
  period=VW_U16(p+2);
  if(period!=0&&(period<(mode==APP_DEBUG?10:20)||period>1000)) break;
  telemetry_period=period;telemetry_mask=p[1];if(mode!=APP_DEBUG) telemetry_mask&=1;next_telemetry=0;result=APP_OK;break;
 }
 case 0x21:
  if(n!=49||mode!=APP_DEBUG||lease_active) { result=APP_LOCKED;break; }
  for(i=0;i<6;i++) { lo[i]=VW_F32(p+1+i*4);hi[i]=VW_F32(p+25+i*4); }
  result=ArmLink_SetLimits(lo,hi);break;
 case 0x22:
  if(n!=46||VW_U32(p+1)!=control_epoch) break;
  if(!VehicleStorage_BootConfirmed()||mode!=APP_NORMAL||fatal_reason||motion_inhibit||stop_latch) { result=APP_LOCKED;break; }
  token=VW_U32(p+5);if(!token||(int32_t)(token-last_token)<=0) break;
  for(i=0;i<6;i++) q[i]=VW_F32(p+21+i*4);
  if(p[45]!=0) break;
  { uint32_t key=__get_PRIMASK();__disable_irq();
    /* 仅零等待入队；最终撤权检查、目标入队、token与租约提交不可被STOP拆开。
     * ArmLink仍检查配置/同步/限位；此门禁不解锁103-2运动。 */
    if(admitted_stop!=stop_generation||VW_U32(p+1)!=control_epoch||mode!=APP_NORMAL||fatal_reason||motion_inhibit||stop_latch) {
     __set_PRIMASK(key);result=APP_LOCKED;break;
    }
    result=ArmLink_Target(token,VW_U64(p+9),VW_U32(p+17),q);
    if(result==APP_OK) { last_token=token;refresh_lease(); }
    __set_PRIMASK(key);
  }break;
 case 0x23:
  if(n!=2||mode!=APP_DEBUG||fatal_reason||motion_inhibit||stop_latch) { result=APP_LOCKED;break; }
  { uint32_t key=__get_PRIMASK();__disable_irq();
    /* 回零同属运动授权，成功入队与续租也必须和STOP互斥。 */
    if(admitted_stop!=stop_generation||mode!=APP_DEBUG||fatal_reason||motion_inhibit||stop_latch) {
     __set_PRIMASK(key);result=APP_LOCKED;break;
    }
    result=ArmLink_Home(p[1]);if(result==APP_OK) refresh_lease();__set_PRIMASK(key);
  }break;
 case 0x24:
  if(n!=1) break;
  ArmLink_GetStatus(&arm);r[2]=arm.online;r[3]=arm.synced;r[4]=arm.homed;r[5]=arm.faults;r[6]=arm.result;r[7]=arm.limits_valid;
  VW_P64(r+8,arm.boot_id);VW_P64(r+16,arm.received_us);VW_P64(r+24,arm.sample_us);VW_P32(r+32,arm.rtt_us);
  VW_P32(r+36,arm.last_token);VW_P32(r+40,arm.rx_errors);VW_P32(r+44,arm.timeouts);VW_P32(r+48,arm.rejected);
  for(i=0;i<6;i++) { VW_PF32(r+52+i*4,arm.q[i]);VW_PF32(r+76+i*4,arm.dq[i]); }
  rn=100;result=APP_OK;break;
 case 0x30:
  if(n!=1) break;VehicleStorage_GetStatus(&store);r[2]=store.ready;r[3]=store.busy;r[4]=store.image_verified;r[5]=store.backend;
  VW_P32(r+6,store.jedec);VW_P32(r+10,store.capacity);VW_P32(r+14,store.errors);VW_P32(r+18,store.generation);
  VW_P32(r+22,store.staged_bytes);VW_P32(r+26,store.image_size);rn=30;result=APP_OK;break;
 case 0x25:
  if(n<8||p[2]>64||n!=3u+p[2]) break;
  if(!VehicleStorage_BootConfirmed()||mode!=APP_DEBUG||fatal_reason||motion_inhibit||stop_latch) { result=APP_LOCKED;break; }
  { uint32_t key=__get_PRIMASK();__disable_irq();
    /* 原始只读查询仍会续租，因此也要保护实际入队和租约提交。 */
    if(admitted_stop!=stop_generation||mode!=APP_DEBUG||fatal_reason||motion_inhibit||stop_latch) {
     __set_PRIMASK(key);result=APP_LOCKED;break;
    }
    result=ArmLink_Raw(p[1],p+3,p[2]);if(result==APP_OK) refresh_lease();__set_PRIMASK(key);
  }break;
 case 0x27:
  if(n!=1)break;rn=(uint16_t)(2+ArmLink_Diagnostics(r+2));result=APP_OK;break;
 case 0x26:
  if(n!=1) break;rn=(uint16_t)(2+ArmLink_ReadRaw(r+2));result=APP_OK;break;
 case 0x31:case 0x32:case 0x40:case 0x41:case 0x42:case 0x43:case 0x44:case 0x45:case 0x46:
  if(mode!=APP_MAINTENANCE&&p[0]!=0x32&&p[0]!=0x45&&p[0]!=0x46) { result=APP_LOCKED;break; }
  result=VehicleStorage_Request(seq,p,n);if(result==APP_OK) return 1;break;

 case 0x70: {
  RouteControl candidate=route;
  if(n<28||VW_U32(p+1)!=control_epoch)break;
  if(mode!=APP_NORMAL||lease_active||stop_latch||fatal_reason||motion_inhibit){result=APP_LOCKED;break;}
  /* Commissioned vehicle directions, not arbitrary remote polarity. */
  if(p[16]!=0||p[17]!=0||p[18]!=1||p[19]!=1)break;
  if(!Route_Configure(&candidate,p,n))break;
  taskENTER_CRITICAL();
  if(admitted_stop!=stop_generation||VW_U32(p+1)!=control_epoch||lease_active||stop_latch||route.state==ROUTE_RUNNING){result=APP_LOCKED;}
  else{route=candidate;result=APP_OK;}taskEXIT_CRITICAL();
 }break;
 case 0x71: {
  RouteControl candidate=route;RoutePose pose=route_pose();
  if(n!=5||VW_U32(p+1)!=control_epoch)break;
  if(mode!=APP_NORMAL||lease_active||stop_latch||fatal_reason||motion_inhibit||echo_dirty||ping_active||!VehicleStorage_BootConfirmed()){result=APP_LOCKED;break;}
  for(i=0;i<4;i++)if(!motor_seen_valid[i]||!recent(HAL_GetTick(),motor_seen[i],5000))break;
  if(i!=4||!pose.valid){result=APP_NOT_READY;break;}
  if(!Route_Start(&candidate,&pose,HAL_GetTick()))break;
  taskENTER_CRITICAL();
  if(admitted_stop!=stop_generation||VW_U32(p+1)!=control_epoch||stop_latch||fatal_reason||motion_inhibit||lease_active||route.state==ROUTE_RUNNING){result=APP_LOCKED;}
  else if(!Odometry_RouteReady(pose.epoch)){result=APP_NOT_READY;}
  else{route=candidate;route_control_epoch=control_epoch;route_output_ms=HAL_GetTick();route_step_ms=route_output_ms-ROUTE_STEP_MS;refresh_lease();result=APP_OK;}
  taskEXIT_CRITICAL();
 }break;
 case 0x72:
  if(n!=1)break;VehicleApp_Stop();result=APP_OK;break;
 case 0x73:
  if(n!=1)break;
  taskENTER_CRITICAL();
  r[2]=1;r[3]=route.state;r[4]=route.reason;r[5]=route.index;r[6]=route.count;r[7]=0;
  VW_P32(r+8,route_control_epoch);VW_P64(r+12,route.epoch);
  VW_PF32(r+20,route.origin_x);VW_PF32(r+24,route.origin_y);VW_PF32(r+28,route.origin_yaw);
  VW_PF32(r+32,route.distance_error);VW_PF32(r+36,route.heading_error);
  VW_P32(r+40,route.state?HAL_GetTick()-route.started_ms:0);taskEXIT_CRITICAL();
  rn=44;result=APP_OK;break;
 case 0x60: /* 只配置测量/新里程段，不发电机运动、使能或清编码器。 */
  if(mode==APP_MAINTENANCE){result=APP_LOCKED;break;}
  /* Route owns its measurement frame until STOP; no silent reconfiguration. */
  taskENTER_CRITICAL();
  if(route.state==ROUTE_RUNNING||admitted_stop!=stop_generation){result=APP_LOCKED;}
  else result=Odometry_Configure(p,n);
  taskEXIT_CRITICAL();break;
 case 0x50:
  if(n!=2||p[1]<1||p[1]>2) break;
  VehicleStorage_GetStatus(&store);
  if(mode!=APP_MAINTENANCE||reset_node||store.busy||store.backend>1) { result=APP_LOCKED;break; }
  VehicleApp_Stop();reset_node=p[1];reset_seq=seq;
  HAL_GPIO_WritePin(GPIOC,reset_node==1?IMU_BOOT0_Pin:ARM_BOOT0_Pin,GPIO_PIN_RESET);
  HAL_GPIO_WritePin(GPIOC,reset_node==1?IMU_NRST_Pin:ARM_NRST_Pin,GPIO_PIN_RESET);
  reset_release_us=VehicleTime_NowUs()+20000;return 1;
 default:result=APP_UNSUPPORTED;break;
 }
reply:
 r[0]=result;(void)F103Link_QueueUsb(0xC0,seq,r,rn);return 1;
}
void VehicleApp_GatewayTick(void) {
 AppReply r;CanSample c;F103Pose pose;ArmLink_Status arm;uint8_t p[128];unsigned i;uint64_t now=VehicleTime_NowUs();
 VehicleStorage_Status storage;
 if(reset_node&&now>=reset_release_us) {
  HAL_GPIO_WritePin(GPIOC,reset_node==1?IMU_NRST_Pin:ARM_NRST_Pin,GPIO_PIN_SET);
  p[0]=APP_OK;p[1]=0x50;p[2]=reset_node;VehicleApp_Reply(reset_seq,p,3);reset_node=0;
 }
 VehicleStorage_GetStatus(&storage);
 if(storage.ready&&!storage.busy&&!lease_active&&storage.generation!=applied_config_generation) {
  uint8_t blob[192];uint16_t n=VehicleStorage_GetConfig(blob);float lo[6],hi[6];
  if(VehicleApp_ValidateConfig(blob,n)) {
   geometry_valid=(blob[1]&1)!=0;
   if(blob[1]&1) {wheel_radius=VW_F32(blob+4);track_width=VW_F32(blob+8);gear_ratio=VW_F32(blob+12);max_rpm=VW_F32(blob+16);geometry_valid=1;}
   if(blob[1]&2) {for(i=0;i<6;i++) {lo[i]=VW_F32(blob+20+i*4);hi[i]=VW_F32(blob+44+i*4);}(void)ArmLink_SetLimits(lo,hi);}
   else ArmLink_ClearLimits();
  }
  applied_config_generation=storage.generation;
 }
 if(usb_reset) { usb_reset=0;mode=APP_NORMAL;last_token=0;telemetry_mask=1;telemetry_period=F103Link_Wireless()?100:20;echo_dirty=1;F103Link_ResetUsb();xQueueReset(replies);xQueueReset(can_samples); }
 ArmLink_SetDebug(mode==APP_DEBUG && (telemetry_mask&2) && telemetry_period);
 F103Link_SetDebugStream(mode==APP_DEBUG && (telemetry_mask&1) && telemetry_period);
 /* Responses outrank replaceable telemetry. Keep queue slots for command ACKs. */
 {unsigned budget=4;
  while(budget--&&F103Link_UsbFree()&&xQueuePeek(replies,&r,0)==pdPASS) {
   if(!F103Link_QueueUsb(0xC0,r.seq,r.p,r.n))break;
   (void)xQueueReceive(replies,&r,0);
  }
 }
 /* Motor records carry independent timestamps; drain with a bounded budget.
    Never stall the ARM task behind the USB consumer. */
 if(telemetry_period&&(telemetry_mask&2)){
  unsigned budget=4;uint16_t size;
  while(budget--&&F103Link_UsbFree()>=4){size=ArmLink_ReadTelemetry(p);if(!size)break;if(!F103Link_QueueUsb(0xE0,0,p,size))telemetry_drops++;}
 }else {unsigned budget=4;while(budget--&&ArmLink_ReadTelemetry(p))telemetry_drops++;}
 /* 原始分片独立于可替换姿态周期，每1ms最多两包/八帧；保留USB回复槽。 */
 if(telemetry_period&&(telemetry_mask&4)&&mode==APP_DEBUG) {
  unsigned packets=2;
  while(packets--&&F103Link_UsbFree()>=4u) {
   uint8_t gap;
   p[0]=3;p[1]=1;p[2]=0;
   /* 与溢出清队列互斥，不能把断流前后的记录装进同一USB包。 */
   taskENTER_CRITICAL();
   for(i=0;i<4&&xQueueReceive(can_samples,&c,0)==pdPASS;i++) {
    VW_P64(p+4+i*24,c.us);VW_P32(p+12+i*24,c.id);p[16+i*24]=c.n;memcpy(p+17+i*24,c.p,8);memset(p+25+i*24,0,3);p[2]++;
   }
   gap=can_gap;if(p[2])can_gap=0;taskEXIT_CRITICAL();
   if(!p[2])break;
   if(gap)can_packet_seq++;p[3]=can_packet_seq++;
   if(!F103Link_QueueUsb(0xE0,0,p,(uint16_t)(4+p[2]*24)))telemetry_drops+=p[2];
  }
 }
 else {unsigned budget=8;while(budget--&&xQueueReceive(can_samples,&c,0)==pdPASS){telemetry_drops++;can_gap=1;}}
 /* 里程topic8独立10Hz；停止通用遥测不停止记录数据，仍给ACK保留队列槽。 */
 {static uint64_t next_odometry;if(now>=next_odometry&&F103Link_UsbFree()>=4u){uint16_t z;next_odometry=now+100000u;z=Odometry_Telemetry(p);if(z&&!F103Link_QueueUsb(0xE0,0,p,z))telemetry_drops++;}}
 if(!telemetry_period||now<next_telemetry) return;
 next_telemetry=now+(uint64_t)telemetry_period*1000;
 if(F103Link_UsbFree()<4) { telemetry_drops++;return; }
 if((telemetry_mask&1)&&mode==APP_NORMAL) {
  uint16_t size=F103Link_CompactPose(p);if(!F103Link_QueueUsb(0xE0,0,p,size))telemetry_drops++;
 }
 if((telemetry_mask&1)&&mode==APP_DEBUG) {
  if(F103Link_GetPose(&pose)&&!pose.compact_only) {
  memset(p,0,96);p[0]=1;p[1]=1;p[2]=1;VW_P64(p+4,now);VW_P64(p+12,pose.f407_sample_time_us);
  VW_P32(p+20,pose.generation);VW_P32(p+24,pose.sample_count);
  for(i=0;i<4;i++) VW_PF32(p+28+i*4,pose.quat_wxyz[i]);
  for(i=0;i<3;i++) VW_PF32(p+44+i*4,pose.gyro_rads[i]);
  if(!F103Link_QueueUsb(0xE0,0,p,56)) telemetry_drops++;
  }
 }
 if(telemetry_mask&2) {
  ArmLink_GetStatus(&arm);memset(p,0,80);p[0]=2;p[1]=1;p[2]=arm.online;p[3]=arm.synced;p[4]=arm.homed;p[5]=arm.faults;
  VW_P64(p+8,arm.sample_us);VW_P64(p+16,arm.received_us);
  for(i=0;i<6;i++) { VW_PF32(p+24+i*4,arm.q[i]);VW_PF32(p+48+i*4,arm.dq[i]); }
  if(!F103Link_QueueUsb(0xE0,0,p,72)) telemetry_drops++;
 }
}
