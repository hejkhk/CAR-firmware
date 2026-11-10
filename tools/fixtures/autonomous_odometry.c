
volatile unsigned case_results[11];
static int16_t rpms[4];static uint8_t sources,rest;
static void reset_port(void){
 memset(&live,0,sizeof(live));memset(&fake_pose,0,sizeof(fake_pose));
 queue_count=0;request_node=0;test_now=1000000;test_mode=0;accepting=loss=reset_requested=0;
#ifdef ODOMETRY_PROFILE_H
 autonomous_startup=1;next_startup=0;
#endif
 Odometry_Init();sources=1;rest=0;memset(rpms,0,sizeof(rpms));
 fake_pose.valid=fake_pose.gyro_valid=1;fake_pose.f103_boot_id=77;
}
static void ticks(unsigned count){
 unsigned i;uint8_t p[8];for(i=0;i<count;i++){
  test_now+=5000;fake_pose.f407_sample_time_us=test_now-10000;
  fake_pose.valid=sources;fake_pose.rest_detected=rest;
  if(request_node){
   if(sources){make_speed(request_node,rpms[request_node-1],p);
    Odometry_CanTx(request_node,request_serial,test_now-3000);Odometry_CanRx(1,p,8,test_now-1000);}
   request_node=0;
  }
  step(test_now);
 }
}
static void host_config(void){
 uint8_t p[20]={0x60,1,15,1};unsigned i;
 VW_PF32(p+4,.23429f);VW_PF32(p+8,.065f);VW_PF32(p+12,1);for(i=0;i<4;i++)p[16+i]=1;
 (void)Odometry_Configure(p,20);
}
static unsigned run_case(unsigned n){
 uint64_t epoch;float x,y,path;reset_port();
 if(n==0){
  ticks(1);CHECK(live.configured);CHECK(live.signs[0]==1&&live.signs[3]==-1);
  CHECK(fabsf(live.ekf.config.track_m-.23429f)<.000001f);
  rpms[0]=rpms[1]=10;rpms[2]=rpms[3]=-10;ticks(600);
  CHECK(live.snapshot.valid&&live.snapshot.path_m>.08f&&fabsf(live.snapshot.y_m)<.001f);
#ifdef ODOMETRY_PROFILE_H
  {OdomSnapshot snapshot;uint8_t reason;
   CHECK(Odometry_GetSnapshot(&snapshot,&reason)&&reason==OL_RUNNING);
   CHECK(snapshot.epoch==live.epoch&&snapshot.path_m==live.snapshot.path_m);
   test_now+=300000;CHECK(!Odometry_GetSnapshot(&snapshot,&reason)&&!snapshot.valid);
   CHECK(!Odometry_GetSnapshot(0,0));
  }
#endif
 }else if(n==1){
  sources=0;ticks(1200);CHECK(live.configured&&!live.snapshot.valid);
  sources=1;ticks(1200);CHECK(live.snapshot.valid);
 }else if(n==2){
  ticks(400);CHECK(live.snapshot.valid);epoch=live.epoch;sources=0;ticks(1200);
  CHECK(live.fault_latched&&!live.snapshot.valid);sources=1;ticks(1200);
  CHECK(live.epoch==epoch&&!live.snapshot.valid);
 }else if(n==3){
  host_config();sources=0;ticks(1200);epoch=live.epoch;ticks(1200);
  CHECK(live.epoch==epoch&&live.signs[3]==1&&live.fault_latched);
 }else if(n==4){
  host_config();rest=1;fake_pose.gyro_rads[2]=.02f;ticks(600);
  CHECK(live.snapshot.valid);x=live.snapshot.x_m;y=live.snapshot.yaw_rad;path=live.snapshot.path_m;
  ticks(2400);CHECK(live.snapshot.valid&&fabsf(live.snapshot.x_m-x)<.001f);
  CHECK(fabsf(live.snapshot.yaw_rad-y)<.001f&&live.snapshot.path_m-path<.001f);
#ifdef ODOMETRY_PROFILE_H
  CHECK(live.zero_updates>100&&fabsf(live.snapshot.bias_rads-.02f)<.003f);
#else
  CHECK(0); /* baseline has no joint rest-qualified zero-motion observation */
#endif
 }else if(n==5){
  host_config();rest=0;fake_pose.gyro_rads[2]=.02f;ticks(600);
#ifdef ODOMETRY_PROFILE_H
  CHECK(live.zero_updates==0);
#endif
  CHECK(live.snapshot.valid);
 }else if(n==6){
  host_config();rest=1;rpms[0]=1;ticks(600);
#ifdef ODOMETRY_PROFILE_H
  CHECK(live.zero_updates==0);
#endif
  CHECK(live.snapshot.path_m>0);
 }else if(n==7){
  host_config();rest=1;rpms[0]=rpms[2]=10;rpms[1]=rpms[3]=-10;ticks(600);
#ifdef ODOMETRY_PROFILE_H
  CHECK(live.zero_updates==0);
#endif
  CHECK(live.snapshot.valid);
 }else if(n==8){
  host_config();rest=1;fake_pose.gyro_rads[2]=.08f;ticks(600);
#ifdef ODOMETRY_PROFILE_H
  CHECK(live.zero_updates==0);
#endif
  CHECK(live.snapshot.valid);
 }else{
  host_config();rest=1;ticks(400);CHECK(live.snapshot.valid);epoch=live.epoch;
  fake_pose.i2c_fault=1;ticks(80);CHECK(!live.snapshot.valid&&live.fault_latched);
  fake_pose.i2c_fault=0;ticks(400);CHECK(!live.snapshot.valid&&live.epoch==epoch);
 }
 return 0;
}
#include "route_profile.c"
int main(void){unsigned i,n=0;for(i=0;i<10;i++){case_results[i]=run_case(i);n+=case_results[i];}case_results[10]=route_profile_case();n+=case_results[10];return (int)n;}
