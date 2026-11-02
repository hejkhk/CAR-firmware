volatile unsigned case_results[20],failure_lines[20];static unsigned active_case;
#undef CHECK
#define CHECK(x) do{tests_run++;stationary_trace[active_case][1]=live.snapshot.path_m;stationary_trace[active_case][2]=live.snapshot.x_m;stationary_trace[active_case][3]=(float)live.zero_updates;if(!(x)){failure_line=__LINE__;failure_lines[active_case]=__LINE__;return 1;}}while(0)
volatile float stationary_trace[20][4];
static int16_t rpms[4];static uint8_t rest,feed_wheels;
static void reset_port(void){
 memset(&live,0,sizeof(live));memset(&fake_pose,0,sizeof(fake_pose));queue_count=0;request_node=0;
 test_now=1000000;test_mode=0;accepting=loss=reset_requested=0;
#ifdef ODOMETRY_PROFILE_H
 autonomous_startup=1;next_startup=0;
#endif
 Odometry_Init();rest=1;feed_wheels=1;memset(rpms,0,sizeof(rpms));
 fake_pose.valid=fake_pose.gyro_valid=fake_pose.accel_valid=1;fake_pose.f103_boot_id=77;
}
static void ticks(unsigned count){
 unsigned i;uint8_t p[8];for(i=0;i<count;i++){
  test_now+=5000;fake_pose.f407_sample_time_us=test_now-10000;fake_pose.rest_detected=rest;
  if(request_node){if(feed_wheels){make_speed(request_node,rpms[request_node-1],p);
   Odometry_CanTx(request_node,request_serial,test_now-3000);Odometry_CanRx(1,p,8,test_now-1000);}request_node=0;}
  step(test_now);
 }
}
static void forward(int rpm){rpms[0]=rpms[1]=(int16_t)rpm;rpms[2]=rpms[3]=(int16_t)-rpm;}
static unsigned run_case(unsigned n){
 unsigned i;float before;uint32_t zeros;active_case=n;reset_port();ticks(600);
 CHECK(live.snapshot.valid&&live.zero_updates>0);before=live.snapshot.path_m;zeros=live.zero_updates;
 if(n==0||n==1){
  if(n==1){rest=0;ticks(30);zeros=live.zero_updates;} /* No additional bias-learning update after VQF rest becomes false. */
  for(i=0;i<1200;i++){fake_pose.level_acc_mps2[0]=(i%40<20?.06f:-.06f);
   fake_pose.level_acc_mps2[1]=(i%56<28?.04f:-.04f);ticks(1);}
  stationary_trace[n][0]=live.snapshot.path_m-before;
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before<.0001f);
  CHECK((n==0?live.zero_updates>zeros:live.zero_updates==zeros)&&fabsf(live.snapshot.x_m)<.003f&&fabsf(live.snapshot.y_m)<.003f);
  if(n==1)CHECK(live.ekf.x[ODOM_BAX]==0&&live.ekf.x[ODOM_BAY]==0);
 }else if(n==2||n==3){
  forward(n==2?1:-1);ticks(30);zeros=live.zero_updates;ticks(570);
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before>.007f);
  CHECK(n==2?live.snapshot.x_m>.007f:live.snapshot.x_m<-.007f);
  CHECK(live.zero_updates==zeros); /* no new ZUPT once the 60ms sorted buffer has drained. */
 }else if(n==4){
  rest=0;fake_pose.level_acc_mps2[0]=.2f;ticks(60);
  /* Raw acceleration is processed, but zero-wheel posterior corrections
   * must not turn unresolved inertial noise into certified travelled path. */
  CHECK(live.snapshot.valid&&live.snapshot.path_m>=before&&live.snapshot.path_m-before<.0001f);
  CHECK(fabsf(live.ekf.accel_x-.2f)<.00001f&&live.ekf.accepted_accel>200);
  CHECK(live.zero_updates<=zeros+20);
 }else if(n==5){
  reset_port();rest=0;fake_pose.level_acc_mps2[0]=.06f;ticks(400);before=live.snapshot.path_m;ticks(600);
  CHECK(live.snapshot.valid&&live.zero_updates==0&&live.snapshot.path_m-before<.0001f);
  CHECK(live.snapshot.path_m<.005f);
 }else if(n==6){
  rest=0;fake_pose.gyro_rads[2]=.1f;ticks(100);
  CHECK(live.snapshot.valid&&live.zero_updates<=zeros+20&&fabsf(live.snapshot.yaw_rad)>.01f);
  CHECK(live.snapshot.path_m-before<.0001f);
 }else if(n==7){
  feed_wheels=0;fake_pose.level_acc_mps2[0]=.06f;ticks(35);
  CHECK(!live.snapshot.valid&&live.fault_latched); /* Existing 40ms query timeout still wins. */
 }else if(n==8){
  fake_pose.accel_valid=0;ticks(80);CHECK(live.fault_latched&&!live.snapshot.valid);
  fake_pose.accel_valid=1;ticks(100);CHECK(!live.snapshot.valid);
 }else if(n==9){
  reset_port();forward(30);ticks(600);CHECK(live.snapshot.valid&&live.zero_updates==0&&live.snapshot.path_m>.25f);
 }else if(n==10){
  OdomEKF x=live.ekf;uint64_t t=x.time_us;x.x[ODOM_V]=.01f;
  CHECK(OdomEKF_Predict(&x,t+50000)==ODOM_OK);CHECK(x.path_m==before);
  /* Predictions do not create accepted-posterior path samples. Source loss
   * still expires, rather than silently turning a held path into fresh data. */
  x.accel_x=.1f;CHECK(OdomEKF_Predict(&x,t+110000)==ODOM_OK);CHECK(x.path_m==before);
  CHECK(OdomEKF_Predict(&x,t+210000)==ODOM_OK);
  CHECK(OdomEKF_Predict(&x,t+260000)==ODOM_GAP&&x.continuity_lost);
 }else if(n==11){
  forward(1);ticks(1200);CHECK(live.snapshot.valid&&live.snapshot.path_m-before>.017f);
  before=live.snapshot.path_m;forward(0);ticks(600);CHECK(live.snapshot.path_m>=before);
  before=live.snapshot.path_m;fake_pose.level_acc_mps2[0]=.04f;ticks(600);
  CHECK(live.snapshot.valid&&live.snapshot.path_m>=before&&live.snapshot.path_m-before<.0001f);
 }else if(n==12){
  rest=0;ticks(30);zeros=live.zero_updates;before=live.snapshot.path_m;
  fake_pose.gyro_rads[0]=.2727077f;fake_pose.level_acc_mps2[0]=.06f;ticks(2);
  fake_pose.gyro_rads[0]=0;ticks(400);
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before<.0001f);
  CHECK(live.zero_updates==zeros); /* Encoder-conditioned path is NOT a new ZUPT/bias sample. */
 }else if(n==13){
  rest=0;ticks(30);zeros=live.zero_updates;before=live.snapshot.path_m;
  for(i=0;i<1200;i++){
   fake_pose.level_acc_mps2[0]=(i%8<4?.25f:-.25f);
   fake_pose.level_acc_mps2[1]=(i%10<5?.20f:-.20f);
   fake_pose.gyro_rads[0]=(i%8<4?.02f:-.02f);ticks(1);
  }
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before<.0001f);
  CHECK(live.zero_updates==zeros); /* Translation correction must not relax bias-learning qualification. */
 }else if(n==14){
  rest=0;ticks(30);zeros=live.zero_updates;before=live.snapshot.path_m;
  for(i=0;i<1200;i++){
   fake_pose.gyro_rads[2]=(i%10==0?.2727077f:0);fake_pose.level_acc_mps2[0]=.06f;ticks(1);
  }
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before<.0001f);
  CHECK(live.zero_updates==zeros);
 }else if(n==15){
  rest=0;ticks(30);zeros=live.zero_updates;before=live.snapshot.path_m;
  for(i=0;i<1200;i++){
   fake_pose.level_acc_mps2[2]=(i%8<4?.35f:-.35f);fake_pose.level_acc_mps2[0]=.06f;ticks(1);
  }
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before<.0001f);
  CHECK(live.zero_updates==zeros);
 /* Case 16 uses zero-displacement (+,-,-,+) vibration, not the previous
  * +half/-half acceleration which implies nonzero mean velocity. */
 }else if(n==16||n==17){
  rest=0;ticks(30);zeros=live.zero_updates;before=live.snapshot.path_m;
  for(i=0;i<4000;i++){
   fake_pose.level_acc_mps2[0]=n==17?.2f:((i%12<3||i%12>=9)?.8f:-.8f);
   fake_pose.level_acc_mps2[1]=n==17?0:((i%8<2||i%8>=6)?.6f:-.6f);
   fake_pose.level_acc_mps2[2]=n==17?0:((i%10<2||i%10>=7)?.7f:-.7f);
   fake_pose.gyro_rads[0]=n==17?0:(i%32==0?.2727077f:(i%32==16?-.2727077f:0));
   fake_pose.gyro_rads[2]=n==17?0:(i%12<3?.02f:(i%12<6?-.02f:0));ticks(1);
  }
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before<.002f);
  CHECK(fabsf(live.snapshot.x_m)<.002f&&fabsf(live.snapshot.y_m)<.002f);
  CHECK(live.zero_updates==zeros);
 }else if(n==18){
  rest=0;forward(1);before=live.snapshot.path_m;
  for(i=0;i<600;i++){
   fake_pose.level_acc_mps2[0]=i%20<10?.06f:-.06f;
   fake_pose.level_acc_mps2[1]=i%24<12?.04f:-.04f;ticks(1);
  }
  CHECK(live.snapshot.valid&&live.snapshot.path_m-before>.007f&&live.snapshot.path_m-before<.014f);
  CHECK(live.snapshot.x_m>.007f);
 }else{
  rest=0;forward(1);ticks(600);before=live.snapshot.path_m;
  forward(-1);ticks(600);
  CHECK(live.snapshot.valid&&live.snapshot.path_m>before&&live.snapshot.path_m>.017f&&live.snapshot.path_m<.024f);
  CHECK(fabsf(live.snapshot.x_m)<.003f);
 }
 stationary_trace[n][1]=live.snapshot.path_m;stationary_trace[n][2]=live.snapshot.x_m;stationary_trace[n][3]=(float)live.zero_updates;
 return 0;
}
int main(void){unsigned i,n=0;for(i=0;i<20;i++){case_results[i]=run_case(i);n+=case_results[i];}return (int)n;}
