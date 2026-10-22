volatile unsigned failure_line;
int main(void){uint8_t p[17]={0x11};unsigned i;
 (void)echo_enabled;(void)raw_size;(void)stop_during_check;
 mode=APP_NORMAL;fatal_reason=motion_inhibit=stop_latch=0;
 geometry_valid=1;wheel_radius=.0325f;track_width=.23429f;gear_ratio=1;max_rpm=600;
 last_token=0;echo_dirty=0;ping_active=0;control_epoch=1;
 VW_P32(p+1,1);VW_P32(p+5,1);VW_PF32(p+9,.1f);VW_PF32(p+13,0);
 command(p,17);CHECK(response_size==2&&response[0]==APP_OK);test_ms=110;motor_step(test_ms);CHECK(diff_calls==1);
 for(i=0;i<20;i++){test_ms+=10;motor_step(test_ms);}CHECK(diff_calls==1);
 VW_P32(p+5,2);command(p,17);test_ms+=10;motor_step(test_ms);CHECK(diff_calls==2);
 VW_P32(p+5,3);command(p,17);VehicleApp_Stop();test_ms+=10;motor_step(test_ms);CHECK(diff_calls==2&&!lease_active);
 stop_latch=0;echo_dirty=0;VW_P32(p+5,4);command(p,17);test_ms+=101;motor_step(test_ms);CHECK(diff_calls==2&&!lease_active);
 return 0;}
