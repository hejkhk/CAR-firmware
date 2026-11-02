#include "odometry_live.h"
#include <string.h>
#include <math.h>
#define HOLD_US 60000u
static float f32(const uint8_t *p){float f;memcpy(&f,p,4);return f;}
/* EKF可能已先置continuity_lost；封装层必须另行锁存原因/错误与清队列，且只记一次。 */
void OdomLive_Fault(OdomLive *s,uint8_t reason){
 if(!s->configured||s->fault_latched)return;
 s->fault_latched=1;
 s->reason=reason;s->ekf.continuity_lost=1;s->snapshot.valid=0;s->snapshot.continuity_lost=1;
 s->pending=0;s->used=0;s->count=0;s->errors++;
}
uint8_t OdomLive_Configure(OdomLive *s,const uint8_t *p,uint16_t n,uint64_t now){
 OdomConfig cfg;float track,d,r;unsigned i;uint64_t epoch;uint32_t serial=s->serial;
 if(n!=20||p[0]!=0x60||p[1]!=1||p[2]!=15||p[3]>1)return 0;
 track=f32(p+4);d=f32(p+8);r=f32(p+12);
 if(!(track>=.05f&&track<=3&&d>=.02f&&d<=1&&r>=1&&r<=1000))return 0;
 for(i=0;i<4;i++)if(p[16+i]!=1&&p[16+i]!=255)return 0;
 if(s->configured&&!p[3]&&s->ekf.config.track_m==track&&s->diameter==d&&s->ratio==r&&memcmp(s->signs,p+16,4)==0)return 1;
 epoch=s->epoch+1;if(!epoch)epoch=1;memset(s,0,sizeof(*s));s->epoch=epoch;s->serial=serial;s->configured_us=now;
 memset(&cfg,0,sizeof(cfg));cfg.track_m=track;cfg.max_speed_mps=1;cfg.max_rate_rads=10;
 cfg.accel_noise=1;cfg.angular_accel_noise=4;cfg.bias_noise=.00001f;
 cfg.wheel_nis_limit=25;cfg.gyro_nis_limit=16;cfg.max_step_us=100000;cfg.sensor_timeout_us=250000;
 if(OdomEKF_Reset(&s->ekf,&cfg,now,epoch)!=ODOM_OK)return 0;
 s->diameter=d;s->ratio=r;memcpy(s->signs,p+16,4);s->configured=1;s->next_query=now;return 1;
}
/* 不把队列等待当采样时刻；只有带本次serial的真实邮箱提交才能打开回复窗口。 */
uint8_t OdomLive_Query(OdomLive *s,uint64_t now,uint32_t *serial){
 unsigned i;if(!s->configured||s->ekf.continuity_lost||s->pending||now<s->next_query)return 0;
 for(i=0;i<4;i++){uint8_t k=s->node;s->node=(uint8_t)((k+1)%4);
  if(now>=s->quarantine[k]){s->serial++;if(!s->serial)s->serial++;*serial=s->serial;return (uint8_t)(k+1);}}
 s->next_query=now+10000;return 0;
}
void OdomLive_QueryQueued(OdomLive *s,uint8_t address,uint32_t serial,uint64_t now){
 s->pending=1;s->pending_serial=serial;s->node=(uint8_t)(address%4);s->pending_node=address;
 s->deadline=now+100000;s->tx_us=now;s->used=0;s->next_query=now+10000;
}
void OdomLive_Tx(OdomLive *s,uint8_t address,uint32_t serial,uint64_t now){
 if(s->pending!=1||serial!=s->pending_serial||address!=s->pending_node||now>s->deadline)return;
 s->pending=2;s->tx_us=now;s->deadline=now+40000;s->used=0;
}
/* 控制主动移走尚未发送的读，不是电机失联；只取消匹配的未上总线事务。
 * 保留观测/事件和真实源龄，真正长期缺数仍由250ms门禁判失效。 */
void OdomLive_Cancel(OdomLive *s,uint8_t address,uint32_t serial,uint64_t now){
 if(s->pending!=1||s->pending_node!=address||s->pending_serial!=serial||now<s->tx_us)return;
 s->pending=0;s->used=0;s->next_query=now+3000;
}
static void event(OdomLive *s,uint64_t t,uint8_t kind,float a,float b,float variance){
 unsigned i;if(s->ekf.continuity_lost)return;
 if(s->count==32){OdomLive_Fault(s,OL_QUEUE_LOSS);return;}
 /* 固定32项插入排序，迟到事件只允许在60ms有界窗口内对齐，不回写滤波历史。 */
 if(s->started&&t<s->ekf.time_us){OdomLive_Fault(s,OL_GAP);return;}
 i=s->count++;while(i&&s->events[i-1].t>t){s->events[i]=s->events[i-1];i--;}
 s->events[i].t=t;s->events[i].kind=kind;s->events[i].a=a;s->events[i].b=b;s->events[i].variance=variance;s->events[i].c=0;
 if(kind==2||kind==4)for(unsigned k=0;k<4;k++){
  s->events[i].wheel[k]=s->speeds[k];
  s->events[i].wheel_var[k]=variance;
 }
}
void OdomLive_GyroRest(OdomLive *s,uint64_t source,uint64_t boot,float gz,uint64_t now,uint8_t rest){
 if(!s->configured||!boot||!source||source>now||now-source>100000||!isfinite(gz)||fabsf(gz)>10)return;
 if(s->gyro_boot&&s->gyro_boot!=boot){OdomLive_Fault(s,OL_SOURCE_RESET);return;}
 if(source<=s->last_gyro)return;
 s->gyro_boot=boot;s->last_gyro=source;event(s,source,(uint8_t)(rest&&fabsf(gz)<.05f?3:1),gz,0,.0004f);
}
void OdomLive_Inertial(OdomLive *s,uint64_t source,uint64_t boot,const float gyro[3],const float accel[3],uint64_t now,uint8_t rest){
 unsigned i;uint8_t quiet,planar_quiet,angular_quiet;uint64_t previous=s->last_gyro;
 /* Do not learn from impacts, invalid values or large out-of-plane rotations.
  * Missing/rejected acceleration cannot refresh the inertial freshness budget. */
 if(!gyro||!accel)return;
 for(i=0;i<3;i++)if(!isfinite(gyro[i])||!isfinite(accel[i]))return;
 if(fabsf(gyro[0])>.5f||fabsf(gyro[1])>.5f||fabsf(accel[0])>8||fabsf(accel[1])>8||fabsf(accel[2])>2){
  OdomLive_GyroRest(s,source,boot,gyro[2],now,0);return;
 }
 /* Translation-distance hysteresis uses LINEAR evidence. A brief tilt-rate
  * impulse is not evidence of chassis translation. Positive rest qualification
  * and all ZUPT/bias learning still require the original quiet gyro bounds. */
 planar_quiet=(uint8_t)(fabsf(accel[0])<.3f&&fabsf(accel[1])<.3f);
 quiet=(uint8_t)(planar_quiet&&fabsf(accel[2])<.3f);
 angular_quiet=(uint8_t)(fabsf(gyro[0])<.01f&&fabsf(gyro[1])<.01f&&fabsf(gyro[2])<.01f);
 rest=(uint8_t)(rest&&quiet&&fabsf(gyro[0])<.05f&&fabsf(gyro[1])<.05f&&fabsf(gyro[2])<.05f);
 OdomLive_GyroRest(s,source,boot,gyro[2],now,rest);
 if(s->last_gyro==previous||s->fault_latched)return;
 for(i=0;i<s->count;i++)if(s->events[i].t==source&&(s->events[i].kind==1||s->events[i].kind==3)){
  s->events[i].kind=(uint8_t)(s->events[i].kind==3?6:(planar_quiet?(angular_quiet?(quiet?7:9):(quiet?8:10)):5));
  s->events[i].b=accel[0];s->events[i].c=accel[1];return;
 }
}
void OdomLive_Gyro(OdomLive *s,uint64_t source,uint64_t boot,float gz,uint64_t now){
 OdomLive_GyroRest(s,source,boot,gz,now,0);
}
/* 使用驱动器真实有符号RPM，不对无启动标识的可清零位置计数做位移差分。
 * 电机快速重启/清位置不会被误当成倒退距离；1RPM量化约3.40mm/s。 */
static void speed(OdomLive *s,uint8_t k,int16_t rpm,uint64_t t){
 float v,left,right,var;uint64_t lo=t,hi=t;unsigned i;
 if(OdomEKF_RpmToMps((float)rpm,s->diameter,s->ratio,s->signs[k],&v)!=ODOM_OK||fabsf(v)>s->ekf.config.max_speed_mps){OdomLive_Fault(s,OL_GAP);return;}
 if(s->wheel_t[k]&&t<=s->wheel_t[k])return;
 s->speeds[k]=v;s->wheel_t[k]=t;s->mask|=(uint8_t)(1u<<k);s->updated|=(uint8_t)(1u<<k);
 if(s->updated!=15)return;
 for(i=0;i<4;i++){if(s->wheel_t[i]<lo)lo=s->wheel_t[i];if(s->wheel_t[i]>hi)hi=s->wheel_t[i];}
 s->updated=0;
 /* 四轮必须属于同一轮询周期；不把数百毫秒旧轮速拼成新观测。 */
 if(hi-lo>60000){
  /* 驾驶批次可抢占一次轮询，不能把这一次错位永久锁成断段。
   * 拒绝整组且仅保留60ms窗口内的新轮；不推进EKF/源新鲜度。
   * 后续重收齐四轮再融合；真正缺测仍由原250ms门禁封段。 */
  for(i=0;i<4;i++)if(hi-s->wheel_t[i]<=60000u)s->updated|=(uint8_t)(1u<<i);
  s->errors++;return;
 }
 /* 单次轮询错位/短时滑动只拒绝本周期，不把异常轮速写入EKF。
  * 连续三组不一致仍锁存；未收合格观测的250ms期限不因此延长。 */
 if(fabsf(s->speeds[0]-s->speeds[1])>.25f||fabsf(s->speeds[2]-s->speeds[3])>.25f){
  if(++s->mismatch_cycles>=3u)OdomLive_Fault(s,OL_WHEEL_MISMATCH);
  else s->errors++; /* 拒收同样计入诊断，不把丢测藏成零错误。 */
  return;
 }
 s->mismatch_cycles=0;
 left=(s->speeds[0]+s->speeds[1])*.5f;right=(s->speeds[2]+s->speeds[3])*.5f;
 /* 轮间时间差/接收时间不确定度折入方差；同侧前后差异不被平均成零噪声。 */
 var=.0004f+(float)(hi-lo)*1e-7f;
 /* 未超拒绝阈值的前后轮分歧也降低轮观测权重，不宣称可消除共同打滑。 */
 var+=.25f*((s->speeds[0]-s->speeds[1])*(s->speeds[0]-s->speeds[1])+
            (s->speeds[2]-s->speeds[3])*(s->speeds[2]-s->speeds[3]));
 /* Kind 4 requires all FOUR actual RPMs exactly zero. Opposing wheels must not cancel. */
 event(s,hi,(uint8_t)((s->speeds[0]==0&&s->speeds[1]==0&&s->speeds[2]==0&&s->speeds[3]==0)?4:2),left,right,var);
}
void OdomLive_Rx(OdomLive *s,uint32_t id,const uint8_t *p,uint8_t n,uint64_t t){
 uint8_t i,expected=s->pending_node,sum;uint16_t bits;int16_t rpm;
 if(s->pending!=2||t<s->tx_us||t>s->deadline||n>8||!n)return;
 /* 一个事务只接收期望节点0x29；片间ID和时间窗口固定，校验前绝不更新反馈。 */
 for(i=0;i<n;i++){
  if(!s->used){if(p[i]!=0xC5)continue;s->rx_id=id;}
  else if(id!=s->rx_id){continue;}
  s->raw[s->used++]=p[i];
  if(s->used==2&&s->raw[1]!=expected){s->used=0;continue;}
  if(s->used==3&&s->raw[2]!=0x29){s->used=0;continue;}
  if(s->used==4&&s->raw[3]!=1){s->used=0;continue;}
  if(s->used==8){
   sum=0;for(unsigned j=0;j<6;j++)sum=(uint8_t)(sum+s->raw[j]);s->used=0;
   if(s->raw[6]!=sum||s->raw[7]!=0x5C){s->errors++;continue;}
   bits=(uint16_t)(((uint16_t)s->raw[4]<<8)|s->raw[5]);
   memcpy(&rpm,&bits,2);s->pending=0;s->next_query=t+3000;
   speed(s,(uint8_t)(expected-1),rpm,t);return;
  }
 }
}
void OdomLive_Process(OdomLive *s,uint64_t now){
 OdomEvent e;OdomResult rc;uint8_t angular_reject;
 if(!s->configured)return;
 if(s->pending&&now>s->deadline){
  uint8_t k=(uint8_t)(s->pending_node-1);s->quarantine[k]=now+250000;s->pending=0;s->used=0;
  /* 尚未齐数据时继续扫描其他节点，绝不被一个离线节点卡住。已有轨迹则锁存断段。 */
  s->errors++;s->next_query=now+3000;if(s->snapshot.valid)OdomLive_Fault(s,OL_CAN_TIMEOUT);
 }
 while(s->count&&s->events[0].t+HOLD_US<=now&&!s->ekf.continuity_lost){
  e=s->events[0];s->count--;memmove(s->events,s->events+1,s->count*sizeof(e));
  if(!s->started){OdomConfig c=s->ekf.config;OdomEKF_Reset(&s->ekf,&c,e.t,s->epoch);s->started=1;}
  if(e.kind==1||e.kind==3||e.kind==5||e.kind==6||e.kind==7||e.kind==8||e.kind==9||e.kind==10){
   if(s->rest_gyro_us&&e.t-s->rest_gyro_us>100000u){s->rest_confirmed=0;s->rest_since=0;s->distance_since=0;}
   s->rest_gyro_us=e.t;s->rest_imu=(uint8_t)(e.kind==3||e.kind==6);
   /* Source-time 100ms classifier mean rejects zero-mean fixture vibration.
    * This is NOT an EKF input filter: raw e.b/e.c below remain unchanged.
    * A nonzero wheel RPM revokes the hold immediately; sustained acceleration
    * crosses the mean threshold, while raw >=0.3m/s2 still fails quiet gating. */
   if(e.kind==5||e.kind==6||e.kind==7||e.kind==8||e.kind==9||e.kind==10){
    if(!s->distance_mean_us||e.t-s->distance_mean_us>100000u){
     s->distance_mean_x=e.b;s->distance_mean_y=e.c;
    }else{
     float dt=(float)(e.t-s->distance_mean_us)*1e-6f,alpha=dt/(.1f+dt);
     s->distance_mean_x+=alpha*(e.b-s->distance_mean_x);
     s->distance_mean_y+=alpha*(e.c-s->distance_mean_y);
    }
    s->distance_mean_us=e.t;
   }
   s->rest_quiet=(uint8_t)(s->rest_imu||((e.kind==7||e.kind==8||e.kind==9||e.kind==10)&&
    fabsf(s->distance_mean_x-s->ekf.x[ODOM_BAX])<.15f&&fabsf(s->distance_mean_y-s->ekf.x[ODOM_BAY])<.15f));
   s->distance_angular_quiet=(uint8_t)(s->rest_imu||e.kind==7||e.kind==9);
   if(!s->rest_quiet){s->rest_confirmed=0;s->distance_since=0;}
   if(!s->rest_confirmed)s->ekf.stationary_distance_us=0;
   rc=OdomEKF_Gyro(&s->ekf,e.t,e.a,e.variance);
   if(rc==ODOM_OK&&(e.kind==5||e.kind==6||e.kind==7||e.kind==8||e.kind==9||e.kind==10))rc=OdomEKF_Accel(&s->ekf,e.t,e.b,e.c,.04f);
  }else{
   if(s->rest_wheel_us&&e.t-s->rest_wheel_us>100000u){s->rest_confirmed=0;s->rest_since=0;s->distance_since=0;}
   s->rest_wheel_us=e.t;s->rest_zero_wheels=(uint8_t)(e.kind==4);
   if(!s->rest_zero_wheels){s->rest_confirmed=0;s->distance_since=0;}
   if(!s->rest_confirmed)s->ekf.stationary_distance_us=0;
   rc=OdomEKF_FourWheels(&s->ekf,e.t,e.wheel,e.wheel_var);
  }
  /* Two independent qualifications:
   * - Original 500ms positive VQF rest + four zero wheels for ZUPT/bias.
   * - 1s fresh four-zero-wheel AND quiet angular/linear inertia for DISTANCE
   *   only, so a missing upstream VQF bit does not integrate noise forever.
   * Angular impulses alone do not revoke an already qualified translation
   * hold. They reset its entry timer and never authorize bias learning. */
  /* A rejected angular measurement is not evidence of translation. It never
   * refreshes EKF gyro/accel age or permits ZUPT/bias learning. The independent
   * distance hold still requires fresh accepted sources and quiet linear data. */
  angular_reject=(uint8_t)(rc==ODOM_OUTLIER&&e.kind>=5&&e.kind<=10);
  if((rc!=ODOM_OK&&!angular_reject)||!s->rest_zero_wheels||!s->rest_gyro_us||!s->rest_wheel_us||
     e.t-s->rest_gyro_us>100000u||e.t-s->rest_wheel_us>100000u||
     e.t-s->ekf.gyro_us>100000u||(s->ekf.have_accel&&e.t-s->ekf.accel_us>100000u)){
   s->rest_since=0;s->distance_since=0;s->rest_confirmed=0;s->ekf.stationary_distance_us=0;
  }else{
   if(rc==ODOM_OK&&s->rest_imu){
    if(!s->rest_since)s->rest_since=e.t;
    if(e.t-s->rest_since>=500000u){
     rc=OdomEKF_ZeroMotion(&s->ekf);
     if(rc==ODOM_OK){s->zero_updates++;s->rest_confirmed=1;}
     else{s->rest_since=0;s->distance_since=0;s->rest_confirmed=0;}
    }
   }else s->rest_since=0;
   if(!s->rest_quiet){s->distance_since=0;s->rest_confirmed=0;}
   else if(s->distance_angular_quiet){
    if(!s->distance_since)s->distance_since=e.t;
    if(e.t-s->distance_since>=1000000u)s->rest_confirmed=1;
   }else s->distance_since=0;
   s->ekf.stationary_distance_us=s->rest_confirmed?e.t:0;
  }
  if(rc==ODOM_GAP||rc==ODOM_NUMERIC){OdomLive_Fault(s,rc==ODOM_NUMERIC?OL_NUMERIC:OL_GAP);break;}
 }
 /* have_* 尚为0也必须有界终止；重复相同配置不能延长启动预算。
  * 首次到源后的250ms新鲜度门禁保持，不把启动宽限套给旧数据。 */
 if(now-s->configured_us>=ODOM_STARTUP_US){
  if(!s->ekf.have_gyro)OdomLive_Fault(s,OL_GYRO_MISSING);
  else if(!s->ekf.have_wheel)OdomLive_Fault(s,OL_CAN_TIMEOUT);
 }
 if(s->ekf.have_accel&&now-s->ekf.accel_us>250000)OdomLive_Fault(s,OL_GYRO_MISSING);
 if(s->ekf.have_gyro&&now-s->ekf.gyro_us>250000)OdomLive_Fault(s,OL_GYRO_MISSING);
 if(s->ekf.have_wheel&&now-s->ekf.wheel_us>250000)OdomLive_Fault(s,OL_CAN_TIMEOUT);
 OdomEKF_Snapshot(&s->ekf,now,&s->snapshot);
 if(s->snapshot.valid)s->reason=OL_RUNNING;
}
