/* Includes the existing production VehicleApp fixture's mocked CAN/RTOS, not a second route implementation. */
int main(void){
 uint8_t cfg[28]={0x70},go[5]={0x71},hb[5]={5},manual[25]={0x13};unsigned i,before;
 test_ms=1000;motor_step(test_ms);mode=APP_NORMAL;
 cfg[5]=1;cfg[6]=1;cfg[18]=cfg[19]=1;VW_PF32(cfg+8,.1f);VW_P32(cfg+12,10000);VW_PF32(cfg+20,.5f);VW_P32(cfg+1,control_epoch);
 command(cfg,28);CHECK(response[0]==APP_OK&&route.count==1&&!lease_active);
 for(i=0;i<4;i++){motor_seen_valid[i]=1;motor_seen[i]=test_ms;}
 VW_P32(go+1,control_epoch);command(go,5);CHECK(response[0]==APP_OK&&route.state==ROUTE_RUNNING&&lease_active);
 test_ms+=20;motor_step(test_ms);CHECK(start_calls==1&&last_speed[0]>0&&last_speed[2]<0&&last_speed[0]<=50);
 VW_P32(manual+1,control_epoch);VW_P32(manual+5,1);command(manual,25);CHECK(response[0]==APP_LOCKED);
 VW_P32(hb+1,control_epoch);VehicleApp_Stop();motor_step(++test_ms);motor_step(++test_ms);before=start_calls;
 command(go,5);CHECK(response[0]!=APP_OK&&route.state!=ROUTE_RUNNING);command(hb,5);CHECK(response[0]!=APP_OK&&!lease_active);
 motor_step(++test_ms);CHECK(start_calls==before&&!velocity_active);
 /* STOP injected at configure's final atomic admission. */
 VW_P32(cfg+1,control_epoch);wi_inject=1;command(cfg,28);CHECK(response[0]==APP_LOCKED&&!lease_active);
 motor_step(++test_ms);motor_step(++test_ms);VW_P32(cfg+1,control_epoch);command(cfg,28);CHECK(response[0]==APP_OK);
 VW_P32(go+1,control_epoch);wi_inject=1;command(go,5);CHECK(response[0]==APP_LOCKED&&route.state!=ROUTE_RUNNING&&!lease_active);
 motor_step(++test_ms);motor_step(++test_ms);VW_P32(cfg+1,control_epoch);command(cfg,28);CHECK(response[0]==APP_OK);
 /* No new ping / no valid fused pose / non-NORMAL never starts. */
 motor_seen_valid[0]=0;VW_P32(go+1,control_epoch);command(go,5);CHECK(response[0]==APP_NOT_READY&&!lease_active);motor_seen_valid[0]=1;
 wi_pose_valid=0;command(go,5);CHECK(response[0]==APP_NOT_READY&&!lease_active);wi_pose_valid=1;
 mode=APP_DEBUG;command(go,5);CHECK(response[0]==APP_LOCKED&&!lease_active);mode=APP_NORMAL;
 VW_P32(go+1,control_epoch);command(go,5);CHECK(response[0]==APP_OK);test_ms+=400;motor_step(test_ms);CHECK(route.state==ROUTE_ABORTED&&!lease_active&&!velocity_active);
 CHECK(response_size>0&&!echo_enabled&&raw_size[0]<=8);
 return 0;
}
IWDG_HandleTypeDef hiwdg;
