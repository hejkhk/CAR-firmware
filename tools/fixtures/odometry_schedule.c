/* Real motor_step with controlled queue occupancy: DEBUG may not occupy the
 * last slot needed by the lower-priority odometry producer (needs 28 free). */
int main(void){
 unsigned q,before;uint8_t p[25]={0x13};
 mode=APP_DEBUG;telemetry_mask=7;telemetry_period=20;
 stop_latch=echo_dirty=ping_active=fatal_reason=motion_inhibit=0;
 for(q=0;q<30;q++){
  queue_free=(uint16_t)q;scan_next=0;before=raw_count;motor_step(test_ms);
  CHECK(raw_count==before); /* old >=8 gate starves wheel acquisition */
 }
 for(q=30;q<=32;q++){
  queue_free=(uint16_t)q;scan_next=0;before=raw_count;motor_step(test_ms);
  CHECK(raw_count==before+1);CHECK(scan_next>=test_ms+20);CHECK(q-1>=28); /* scan consumes one slot */
 }
 queue_free=29;scan_next=0;before=raw_count;motor_step(test_ms);
 CHECK(raw_count==before);queue_free=30;motor_step(test_ms+10);CHECK(raw_count==before+1);
 /* Throttling background reads never prevents the authorized drive batch. */
 queue_free=28;VW_P32(p+1,control_epoch);VW_P32(p+5,1);
 VW_PF32(p+9,5);VW_PF32(p+13,5);VW_PF32(p+17,-5);VW_PF32(p+21,-5);
 command(p,25);CHECK(response[0]==APP_OK);motor_step(test_ms+20);
 CHECK(start_calls==1&&speed_calls==1);
 VehicleApp_Stop();motor_step(test_ms+21);CHECK(!stop_latch&&!lease_active&&!velocity_active);
 return 0;
}
