/* Included after the production vehicle_app.c and its peripheral test doubles.
 * Interrupt injection occurs on entering the critical section, before masking. */
static void audit_enter(void) {
 if(audit_preempt){audit_preempt=0;audit_injected++;VehicleApp_Stop();if(audit_drain)motor_step(100);}
 audit_critical++;
}
static void audit_exit(void) {audit_critical--;}
volatile unsigned audit_cases[9];
static void reset_control(void) {
 mode=APP_NORMAL;fatal_reason=motion_inhibit=stop_latch=0;
 lease_active=velocity_active=enable_requested=velocity_dirty=0;
 geometry_valid=1;wheel_radius=.0325f;track_width=.23429f;gear_ratio=1;max_rpm=600;
 last_token=0;echo_dirty=0;ping_active=0;control_epoch=1;
 audit_preempt=audit_injected=audit_critical=audit_drain=audit_enables=audit_clears=0;
}
static unsigned stop_during_velocity(void) {
 uint8_t p[17]={0x11};reset_control();VW_P32(p+1,1);VW_P32(p+5,1);
 VW_PF32(p+9,.1f);VW_PF32(p+13,0);
 command(p,17);CHECK(response_size==2&&response[0]==APP_OK&&velocity_active&&lease_active);
 reset_control();audit_preempt=1;command(p,17);
 CHECK(audit_injected==1&&audit_critical==0);
 CHECK(response[0]==APP_LOCKED&&!velocity_active&&!lease_active&&last_token==0&&stop_latch);
 motor_step(120);motor_step(140);CHECK(!velocity_active&&!lease_active);
 return 0;
}
static unsigned stop_during_enable(void) {
 uint8_t p[6]={0x12};reset_control();VW_P32(p+1,1);p[5]=1;
 command(p,6);CHECK(response[0]==APP_OK&&enable_requested==1&&lease_active);
 reset_control();audit_preempt=1;command(p,6);
 CHECK(audit_injected==1&&audit_critical==0);
 CHECK(response[0]==APP_LOCKED&&!enable_requested&&!lease_active&&stop_latch);
 return 0;
}
static unsigned rejected_telemetry_atomic(void) {
 uint8_t p[4]={0x20,1,0,0};unsigned m,i;uint16_t bad[4]={1,9,19,1001};
 reset_control();
 for(m=0;m<2;m++)for(i=0;i<4;i++) {
  if(m&&bad[i]>=10&&bad[i]<=1000)continue;
  mode=(uint8_t)m;telemetry_mask=m?7:1;telemetry_period=50;next_telemetry=1234567;
  VW_P16(p+2,bad[i]);command(p,4);
  CHECK(response[0]==APP_INVALID);
  CHECK(telemetry_period==50&&telemetry_mask==(m?7:1)&&next_telemetry==1234567);
 }
 mode=APP_NORMAL;VW_P16(p+2,20);command(p,4);
 CHECK(response[0]==APP_OK&&telemetry_period==20&&telemetry_mask==1&&next_telemetry==0);
 VW_P16(p+2,0);command(p,4);CHECK(response[0]==APP_OK&&!telemetry_period);
 return 0;
}
static unsigned drained_stop(uint8_t sub) {
 uint8_t p[25]={0};unsigned i;reset_control();p[0]=sub;VW_P32(p+1,1);VW_P32(p+5,1);
 if(sub==0x11){VW_PF32(p+9,.1f);VW_PF32(p+13,0);}
 if(sub==0x13)for(i=0;i<4;i++)VW_PF32(p+9+4*i,10);
 audit_preempt=audit_drain=1;command(p,sub==0x11?17:(sub==0x12?6:25));
 CHECK(audit_injected==1&&!stop_latch);
 CHECK(response[0]==APP_LOCKED&&!velocity_active&&!lease_active&&!enable_requested);
 return 0;
}
static unsigned enable_dispatch(void) {
 reset_control();enable_requested=lease_active=1;audit_preempt=1;motor_step(200);
 CHECK(audit_injected==1&&audit_enables==0&&!enable_requested&&!lease_active);
 return 0;
}
static unsigned legacy_stop_gate(void) {
 uint8_t p[2]={3,0};reset_control();mode=APP_DEBUG;VehicleApp_Stop();
 CHECK(!VehicleApp_LegacyAllowed(p,2)&&!lease_active);
 p[1]=2;CHECK(VehicleApp_LegacyAllowed(p,2));
 return 0;
}
static unsigned clear_dispatch_stop(void) {
 reset_control();clear_requested=1;audit_preempt=1;motor_step(200);
 CHECK(audit_injected==1&&audit_clears==0&&!clear_requested);
 return 0;
}
int main(void) {
 (void)echo_enabled;(void)raw_size;(void)stop_during_check;
 audit_cases[0]=stop_during_velocity();audit_cases[1]=stop_during_enable();
 audit_cases[2]=rejected_telemetry_atomic();
 audit_cases[3]=drained_stop(0x11);audit_cases[4]=drained_stop(0x12);audit_cases[5]=drained_stop(0x13);
 audit_cases[6]=enable_dispatch();audit_cases[7]=legacy_stop_gate();audit_cases[8]=clear_dispatch_stop();
 {unsigned i,failed=0;for(i=0;i<9;i++)failed+=!!audit_cases[i];return failed;}
}
