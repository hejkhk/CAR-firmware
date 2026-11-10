
volatile unsigned case_results[18];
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
#ifdef ODOM_INERTIAL_FUSION
static OdomEKF filter,saved;
static uint64_t stamp;
static const float wheel_var[4]={.0004f,.0004f,.0004f,.0004f};
volatile float trace[4];
static void init_filter(float speed){
 OdomConfig cfg={.23429f,1,10,1,4,.00001f,25,16,100000,250000};float wheels[4]={speed,speed,speed,speed};
 stamp=1000000;(void)OdomEKF_Reset(&filter,&cfg,stamp,1);
 (void)OdomEKF_Gyro(&filter,stamp,0,.0004f);
 (void)OdomEKF_Wheels(&filter,stamp,speed,speed,.0004f,.0004f,.0002f);
 (void)OdomEKF_Accel(&filter,stamp,0,0,.04f);(void)wheels;
}
static OdomResult tick_filter(float ax,float ay,float gz,const float *wheels){
 OdomResult rc;stamp+=10000;
 rc=OdomEKF_Gyro(&filter,stamp,gz,.0004f);if(rc!=ODOM_OK)return rc;
 rc=OdomEKF_Accel(&filter,stamp,ax,ay,.04f);if(rc!=ODOM_OK)return rc;
 return wheels?OdomEKF_FourWheels(&filter,stamp,wheels,wheel_var):ODOM_OK;
}
static int positive_covariance(void){
 float l[ODOM_DIM][ODOM_DIM]={{0}},v;unsigned i,j,k;
 for(i=0;i<ODOM_DIM;i++)for(j=0;j<=i;j++){
  if(fabsf(filter.p[i][j]-filter.p[j][i])>1e-5f)return 0;
  v=filter.p[i][j];for(k=0;k<j;k++)v-=l[i][k]*l[j][k];
  if(i==j){if(!(v>0))return 0;l[i][j]=sqrtf(v);}else l[i][j]=v/l[j][j];
 }
 return 1;
}
#endif
static unsigned run_case(unsigned n){
#ifndef ODOM_INERTIAL_FUSION
 /* Cross-version baseline: actual old core has no acceleration input and
  * leaves velocity zero during a known +0.5m/s2, 20ms inertial interval.
  * Other feature-specific cases are explicitly reported skipped by runner. */
 reset_port();host_config();ticks(1);
 if(n==3){
  OdomEKF old;OdomConfig cfg={.23429f,1,10,1,4,.00001f,25,16,100000,250000};
  CHECK(OdomEKF_Reset(&old,&cfg,1000000,1)==ODOM_OK);
  CHECK(OdomEKF_Gyro(&old,1000000,0,.0004f)==ODOM_OK);
  CHECK(OdomEKF_Wheels(&old,1000000,0,0,.0004f,.0004f,.0002f)==ODOM_OK);
  CHECK(OdomEKF_Predict(&old,1020000)==ODOM_OK);
  CHECK(fabsf(old.x[ODOM_V]-.01f)<.00001f);
 }
#else
 float w[4]={0},x,v;uint64_t old;unsigned i,k;OdomResult rc;
 reset_port();init_filter(0);
 if(n==0){ /* Zero acceleration must preserve uniform forward motion. */
  init_filter(.2f);for(i=0;i<200;i++){for(k=0;k<4;k++)w[k]=.2f;CHECK(tick_filter(0,0,0,w)==ODOM_OK);}
  CHECK(filter.x[ODOM_X]>.38f&&filter.x[ODOM_X]<.42f&&filter.x[ODOM_V]>.19f);
 }else if(n==1||n==2){ /* acceleration/braking, forward AND reverse */
  float sign=n==1?1.0f:-1.0f;
  for(i=0;i<200;i++){v=sign*.2f*(i+1)*.01f;for(k=0;k<4;k++)w[k]=v;
   CHECK(tick_filter(sign*.2f,0,0,w)==ODOM_OK);}
  CHECK(fabsf(filter.x[ODOM_X]-sign*.4f)<.04f);
 }else if(n==3){ /* Pure acceleration prediction, no new wheel observation. */
  CHECK(OdomEKF_Accel(&filter,stamp+1,.5f,.25f,.04f)==ODOM_OK);stamp++;
  CHECK(OdomEKF_Predict(&filter,stamp+20000)==ODOM_OK);
  CHECK(fabsf(filter.x[ODOM_V]-.01f)<.00001f&&fabsf(filter.x[ODOM_VY]-.005f)<.00001f);
  CHECK(fabsf(filter.x[ODOM_X]-.0001f)<.00001f&&fabsf(filter.x[ODOM_Y]-.00005f)<.00001f);
 }else if(n==4){ /* Turning body frame: centrifugal term not lateral travel. */
  init_filter(.2f);filter.x[ODOM_W]=.5f;
  CHECK(OdomEKF_Accel(&filter,stamp+1,0,.1f,.04f)==ODOM_OK);stamp++;
  CHECK(OdomEKF_Predict(&filter,stamp+20000)==ODOM_OK);
  CHECK(fabsf(filter.x[ODOM_VY])<.00001f&&filter.x[ODOM_Y]>0);
 }else if(n==5){ /* abrupt common wheel spin: downweight, never assert true zero */
  for(i=0;i<100;i++){CHECK(tick_filter(0,0,0,w)==ODOM_OK);CHECK(OdomEKF_ZeroMotion(&filter)==ODOM_OK);}
  for(k=0;k<4;k++)w[k]=.8f;
  for(i=0;i<10;i++){rc=tick_filter(0,0,0,w);CHECK(rc==ODOM_OK||rc==ODOM_OUTLIER);}
  trace[0]=filter.x[ODOM_X];trace[1]=filter.x[ODOM_V];
  CHECK(filter.wheel_downweighted>0&&filter.x[ODOM_X]<.06f);
 }else if(n==6){ /* Each wheel is individually checked; cannot poison all inputs. */
  for(i=0;i<50;i++)CHECK(tick_filter(0,0,0,w)==ODOM_OK);
  w[0]=.8f;rc=tick_filter(0,0,0,w);CHECK(rc==ODOM_OK||rc==ODOM_OUTLIER);
  CHECK(filter.x[ODOM_V]<.15f&&positive_covariance());
 }else if(n==7){
  uint32_t bits=0x7fc00000;float nan;memcpy(&nan,&bits,4);saved=filter;
  CHECK(OdomEKF_Accel(&filter,stamp+1,nan,0,.04f)==ODOM_INVALID);
  CHECK(!memcmp(&saved,&filter,sizeof(saved)));w[2]=nan;
  CHECK(OdomEKF_FourWheels(&filter,stamp+1,w,wheel_var)==ODOM_INVALID);
  CHECK(!memcmp(&saved,&filter,sizeof(saved)));
 }else if(n==8){
  saved=filter;CHECK(OdomEKF_Accel(&filter,stamp,0,0,.04f)==ODOM_TIME_ORDER);
  CHECK(!memcmp(&saved,&filter,sizeof(saved)));
  CHECK(OdomEKF_Accel(&filter,stamp-1,0,0,.04f)==ODOM_TIME_ORDER);
 }else if(n==9){ /* Gyro/wheels cannot conceal a lost acceleration source. */
  for(i=0;i<26;i++){stamp+=10000;rc=OdomEKF_Gyro(&filter,stamp,0,.0004f);
   if(rc==ODOM_GAP)break;(void)OdomEKF_Wheels(&filter,stamp,0,0,.001f,.001f,0);}
  CHECK(filter.continuity_lost&&rc==ODOM_GAP);
 }else if(n==10){
  for(i=0;i<1000;i++){for(k=0;k<4;k++)w[k]=.1f;CHECK(tick_filter(.002f,-.001f,0,w)==ODOM_OK);}
  CHECK(positive_covariance()&&fabsf(filter.x[ODOM_X]-1)<.05f);
  CHECK(filter.x[ODOM_BAX]==0&&filter.x[ODOM_BAY]==0); /* dynamic wheels don't teach bias */
 }else if(n==11){
  for(i=0;i<300;i++){CHECK(tick_filter(.05f,-.04f,.01f,w)==ODOM_OK);CHECK(OdomEKF_ZeroMotion(&filter)==ODOM_OK);}
  CHECK(fabsf(filter.x[ODOM_BAX]-.05f)<.01f&&fabsf(filter.x[ODOM_BAY]+.04f)<.01f);
  CHECK(fabsf(filter.x[ODOM_V])<.003f&&fabsf(filter.x[ODOM_VY])<.003f);
 }else if(n==12){ /* Production port: constant speed + IMU rest flag isn't ZUPT. */
  fake_pose.accel_valid=1;rest=1;rpms[0]=rpms[1]=30;rpms[2]=rpms[3]=-30;ticks(400);
  CHECK(live.snapshot.valid&&live.snapshot.inertial_active&&live.zero_updates==0);
  CHECK(live.snapshot.path_m>.17f);
 }else if(n==13){
  fake_pose.accel_valid=1;rest=1;fake_pose.level_acc_mps2[0]=.03f;ticks(600);
  CHECK(live.snapshot.valid&&live.zero_updates>0&&live.snapshot.inertial_active);
  CHECK(fabsf(live.snapshot.accel_bias_x-.03f)<.015f);
 }else if(n==14){
  fake_pose.accel_valid=1;rest=1;ticks(400);CHECK(live.snapshot.valid);old=live.epoch;
  fake_pose.accel_valid=0;ticks(80);CHECK(live.fault_latched&&!live.snapshot.valid);
  fake_pose.accel_valid=1;ticks(100);CHECK(live.epoch==old&&!live.snapshot.valid);
 }else if(n==15){
  fake_pose.accel_valid=1;rest=1;ticks(400);CHECK(live.snapshot.valid);
  fake_pose.level_acc_mps2[2]=3;ticks(80);CHECK(!live.snapshot.valid&&live.fault_latched);
 }else if(n==16){ /* No inertial payload on old compatible node => legacy mode. */
  host_config();ticks(400);CHECK(live.snapshot.valid&&!live.snapshot.inertial_active);
 }else{
  fake_pose.accel_valid=1;ticks(400);CHECK(live.snapshot.valid);x=live.snapshot.path_m;
  fake_pose.f103_boot_id++;ticks(1);CHECK(!live.snapshot.valid&&live.reason==OL_SOURCE_RESET);
  CHECK(live.snapshot.path_m==x);
 }
#endif
 return 0;
}
int main(void){unsigned i,n=0;for(i=0;i<18;i++){case_results[i]=run_case(i);n+=case_results[i];}return (int)n;}
