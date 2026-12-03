/* Added to the existing actual VehicleApp/RouteControl ARM fixture. */
volatile unsigned review_cases[13];
static void review_setup(void){
 unsigned i;test_ms+=1000;VehicleApp_Stop();motor_step(test_ms);motor_step(++test_ms);
 memset(&route,0,sizeof(route));mode=APP_NORMAL;wi_profile_ready=wi_pose_valid=1;
 wi_inject=0;geometry_valid=1;wheel_radius=.0325f;track_width=.23429f;gear_ratio=1;max_rpm=600;
 lease_active=velocity_active=velocity_dirty=drive_start_pending=enable_requested=0;
 stop_latch=echo_dirty=ping_active=clear_requested=fatal_reason=motion_inhibit=0;last_token=0;
 for(i=0;i<4;i++){motor_seen_valid[i]=1;motor_seen[i]=test_ms;}
}
static unsigned review_case(unsigned n){
 uint8_t cfg[28]={0x70},go[5]={0x71},p[25]={0};unsigned old_token,old_lease;float old_target;
 review_setup();cfg[5]=cfg[6]=1;cfg[18]=cfg[19]=1;
 VW_PF32(cfg+8,.1f);VW_P32(cfg+12,10000);VW_PF32(cfg+20,.5f);VW_P32(cfg+1,control_epoch);
 command(cfg,28);CHECK(response[0]==APP_OK);VW_P32(go+1,control_epoch);
 if(n==0){wi_profile_ready=0;command(go,5);CHECK(response[0]==APP_NOT_READY&&!lease_active&&route.state!=ROUTE_RUNNING);return 0;}
 if(n==1){wi_inject=2;command(go,5);CHECK(response[0]==APP_NOT_READY&&!lease_active&&route.state!=ROUTE_RUNNING);return 0;}
 command(go,5);CHECK(response[0]==APP_OK&&route.state==ROUTE_RUNNING);
 test_ms+=20;motor_step(test_ms);CHECK(wheel_control&&velocity_active);
 old_token=last_token;old_lease=lease_ms;old_target=wheel_target[0];test_ms+=1;
 if(n>=2&&n<=5){
  p[0]=(n==2?0x11:n==5?0x13:0x12);VW_P32(p+1,control_epoch);VW_P32(p+5,1);
  if(n==2){VW_PF32(p+9,.2f);VW_PF32(p+13,0);command(p,17);}
  else if(n==5)command(p,25);
  else{p[5]=(uint8_t)(n==3);command(p,6);}
  CHECK(response[0]==APP_LOCKED&&route.state==ROUTE_RUNNING&&wheel_control);
  CHECK(last_token==old_token&&lease_ms==old_lease&&!enable_requested&&wheel_target[0]==old_target);
 }else if(n==6){
  p[0]=0x60;command(p,20);CHECK(response[0]==APP_LOCKED&&route.state==ROUTE_RUNNING);
 }else if(n>=7&&n<=9){
  /* Route starts between preliminary check and final command commit. */
  route.state=ROUTE_IDLE;lease_active=0;wi_inject=3;
  p[0]=(n==7?0x11:n==8?0x12:0x13);VW_P32(p+1,control_epoch);VW_P32(p+5,1);
  if(n==7){VW_PF32(p+9,.2f);command(p,17);}else command(p,n==8?6:25);
  CHECK(response[0]==APP_LOCKED&&route.state==ROUTE_RUNNING);
  CHECK(last_token==old_token&&!enable_requested&&wheel_target[0]==old_target);
 }else if(n==10){
  wi_profile_ready=0;test_ms+=20;motor_step(test_ms);
  CHECK(route.state==ROUTE_ABORTED&&!lease_active&&!velocity_active);
 }else{
  unsigned batches=speed_calls;
  /* 20 ms route steps keep running, but do not repeat the four F1 frames. */
  test_ms+=19;motor_step(test_ms);CHECK(speed_calls==batches&&route.state==ROUTE_RUNNING);
  test_ms+=20;motor_step(test_ms);CHECK(speed_calls==batches&&route.state==ROUTE_RUNNING);
  queue_free=27;test_ms+=20;motor_step(test_ms);
  CHECK(speed_calls==batches&&route.state==ROUTE_RUNNING);
  if(n==11){
   queue_free=28;test_ms+=20;motor_step(test_ms);
   CHECK(speed_calls==batches+1&&route.state==ROUTE_RUNNING);
  }else{
   test_ms+=20;motor_step(test_ms);
   CHECK(speed_calls==batches&&route.state==ROUTE_RUNNING);
   test_ms+=20;motor_step(test_ms);
   CHECK(speed_calls==batches&&route.state==ROUTE_ABORTED&&route.reason==ROUTE_AUTH_LOSS&&!lease_active);
  }
  queue_free=32;
 }
 return 0;
}
int main(void){unsigned i,total=0;int legacy=legacy_main();if(legacy)return legacy;
 for(i=0;i<13;i++){review_cases[i]=review_case(i);total+=!!review_cases[i];}
 return (int)total;
}
