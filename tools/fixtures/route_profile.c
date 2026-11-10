/* Real odometry port publications, queue admission and profile matching. */
static unsigned route_profile_case(void){
 uint8_t p[20],taken[20];uint64_t epoch;unsigned i;OdomSnapshot snap;
 for(i=0;i<7;i++){
  reset_port();ticks(100);epoch=live.epoch;
  CHECK(Odometry_GetSnapshot(&snap,0)&&Odometry_RouteReady(epoch));
  CHECK(!Odometry_RouteReady(epoch+1)&&!Odometry_RouteReady(0));
  profile(p);if(i<4)p[16+i]=(uint8_t)(-(int8_t)p[16+i]);
  else if(i==4)VW_PF32(p+4,.25f);else if(i==5)VW_PF32(p+8,.07f);else VW_PF32(p+12,2);
  CHECK(Odometry_Configure(p,20)==APP_OK);
  /* Still-valid OLD publication must not authorize pending reconfiguration. */
  CHECK(Odometry_GetSnapshot(&snap,0)&&!Odometry_RouteReady(epoch));
  ticks(100);CHECK(Odometry_GetSnapshot(&snap,0)&&!Odometry_RouteReady(snap.epoch));
  profile(p);CHECK(Odometry_Configure(p,20)==APP_OK);ticks(1);
  CHECK(!Odometry_RouteReady(live.epoch)); /* matching profile, no fresh pose yet */
  ticks(100);CHECK(Odometry_GetSnapshot(&snap,0)&&Odometry_RouteReady(snap.epoch));
  CHECK(!Odometry_RouteReady(epoch));
 }
 /* Accepted no-reset identical config must publish before resuming eligibility. */
 profile(p);p[3]=0;epoch=live.epoch;CHECK(Odometry_Configure(p,20)==APP_OK);
 CHECK(!Odometry_RouteReady(epoch));ticks(1);CHECK(live.epoch==epoch&&Odometry_RouteReady(epoch));
 p[2]=7;CHECK(Odometry_Configure(p,20)==APP_INVALID&&Odometry_RouteReady(epoch));p[2]=15;
 /* Model task preemption after dequeue and before publish, using real queues. */
 CHECK(Odometry_Configure(p,20)==APP_OK);
 CHECK(xQueueReceive(config,taken,0)==pdPASS);applied_generation=config_generation;
 CHECK(OdomLive_Configure(&live,taken,20,test_now));
 CHECK(Odometry_Configure(p,20)==APP_OK);publish(test_now);
 CHECK(!Odometry_RouteReady(epoch));
 CHECK(Odometry_Configure(p,20)==APP_BUSY&&!Odometry_RouteReady(epoch));
 ticks(1);CHECK(Odometry_RouteReady(epoch));
 reset_requested=1;CHECK(!Odometry_RouteReady(epoch));reset_requested=0;
 loss=1;CHECK(!Odometry_RouteReady(epoch));loss=0;
 CHECK(Odometry_RouteReady(epoch));
 return 0;
}
