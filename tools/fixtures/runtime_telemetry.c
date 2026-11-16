/* Included after the production port and its existing fake RTOS environment. */
volatile unsigned runtime_cases[5],runtime_metrics[4];
static unsigned depth,preempt;
static void runtime_enter(void){depth++;}
static void runtime_exit(void){
 depth--;
 if(!depth&&preempt){preempt=0;live.snapshot.x_m=999;live.epoch=999;publish(999999);}
}
static void setup_runtime(void){
 queue_count=0;memset(&live,0,sizeof(live));Odometry_Init();
 encode_writes=0;preempt=depth=0;
}
/* Independent copy of the original wire contract, deliberately no cache access. */
static void reference(uint8_t *p,uint64_t now){
 OdomSnapshot *s=&live.snapshot;unsigned i;
 memset(p,0,96);p[0]=8;p[1]=1;
 p[2]=(uint8_t)((s->valid?1:0)|(s->continuity_lost?2:0)|(live.configured?4:0));p[3]=live.reason;
 VW_P64(p+4,42);VW_P64(p+12,live.epoch);VW_P64(p+20,s->time_us);VW_P64(p+28,now);
 VW_PF32(p+36,s->x_m);VW_PF32(p+40,s->y_m);VW_PF32(p+44,s->yaw_rad);VW_PF32(p+48,s->path_m);
 VW_PF32(p+52,s->speed_mps);VW_PF32(p+56,s->rate_rads);VW_PF32(p+60,s->bias_rads);p[64]=live.mask;
 VW_P32(p+68,live.ekf.wheel_us&&now>=live.ekf.wheel_us?(uint32_t)(now-live.ekf.wheel_us):0xffffffffu);
 VW_P32(p+72,live.ekf.gyro_us&&now>=live.ekf.gyro_us?(uint32_t)(now-live.ekf.gyro_us):0xffffffffu);
 VW_P32(p+76,live.errors);for(i=0;i<4;i++)VW_PF32(p+80+4*i,live.speeds[i]);
}
static unsigned run_runtime(unsigned n){
 uint8_t got[96],want[96];unsigned i,j;OdomSnapshot s;uint8_t why;
 setup_runtime();
 if(n==0){
  memset(want,0,96);want[0]=8;want[1]=1;want[3]=OL_UNCONFIGURED;
  CHECK(Odometry_Telemetry(got)==96&&!memcmp(got,want,96));
 }else if(n==1){
  for(i=0;i<128;i++){
   uint64_t now=100000u+5000u*i;
   live.configured=(uint8_t)(i&1);live.reason=(uint8_t)(i%12);live.mask=(uint8_t)(i&15);live.errors=i*123;
   live.epoch=0x100000000ull+i;live.snapshot.time_us=now-99;live.snapshot.valid=(uint8_t)(i&1);
   live.snapshot.continuity_lost=(uint8_t)((i>>1)&1);live.snapshot.x_m=(float)i*.123f;
   live.snapshot.y_m=-(float)i*.5f;live.snapshot.yaw_rad=(float)i*.01f;
   live.snapshot.path_m=(float)i*.25f;live.snapshot.speed_mps=.2f;live.snapshot.rate_rads=-.1f;
   live.snapshot.bias_rads=.001f;
   live.ekf.wheel_us=i%3==0?0:(i%3==1?now-20:now+1);
   live.ekf.gyro_us=i%3==1?0:(i%3==2?now-30:now+1);
   for(j=0;j<4;j++)live.speeds[j]=(float)(i+j)*.01f;
   reference(want,now);publish(now);test_now=now+999999;
   /* Mutating live without publication must not leak into the wire snapshot. */
   live.snapshot.x_m=-999;live.reason=99;live.errors=999;
   CHECK(Odometry_Telemetry(got)==96&&!memcmp(got,want,96));
  }
 }else if(n==2){
  for(i=0;i<200;i++)publish(100000u+5000u*i);
  runtime_metrics[0]=encode_writes;
  for(i=0;i<10;i++)Odometry_Telemetry(got);
  runtime_metrics[1]=encode_writes;
  CHECK(runtime_metrics[0]==0);CHECK(runtime_metrics[1]==40);
 }else if(n==3){
  live.snapshot.x_m=1;live.epoch=7;reference(want,100000);publish(100000);
  preempt=1;Odometry_Telemetry(got);
  CHECK(!memcmp(got,want,96));CHECK(live.epoch==999&&depth==0);
  Odometry_Telemetry(got);CHECK(VW_U64(got+12)==999&&VW_F32(got+36)==999);
 }else{
  live.snapshot.valid=1;live.snapshot.time_us=100000;live.snapshot.epoch=7;
  live.ekf.wheel_us=live.ekf.gyro_us=100000;live.reason=OL_RUNNING;
  publish(100000);test_now=100000;
  CHECK(Odometry_GetSnapshot(&s,&why)&&s.epoch==7);
  test_now+=250001;CHECK(!Odometry_GetSnapshot(&s,&why)&&why==OL_GAP);
 }
 return 0;
}
int main(void){
 unsigned i,failed=0;uint8_t p[8];make_speed(1,0,p);(void)request_node;(void)request_serial;
 for(i=0;i<5;i++){runtime_cases[i]=run_runtime(i);failed+=!!runtime_cases[i];}
 return failed;
}
