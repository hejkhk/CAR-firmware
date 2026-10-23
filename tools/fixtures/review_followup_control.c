/* Production VehicleApp_Command with deterministic STOP injection; no board I/O. */
static void follow_reset(void) {
 mode=APP_NORMAL;fatal_reason=motion_inhibit=stop_latch=0;lease_active=1;
 velocity_active=enable_requested=velocity_dirty=0;control_epoch=1;stop_generation=0;
 echo_dirty=0;ping_active=0;follow_boot=follow_tick=follow_drain=0;follow_injected=0;
 follow_recovery_ready=1;follow_ready_mask=0;
 follow_handler=follow_stage=follow_deferred=follow_arm_calls=follow_arm_pending=follow_mask_seen=0;follow_arm_result=APP_INVALID;
}
static void follow_stop(void) {
 follow_injected++;VehicleApp_Stop();
 if(follow_drain)stop_latch=0; /* parking completed before old command resumes */
}
static unsigned heartbeat_race(unsigned where,unsigned drain) {
 uint8_t p[5]={5};follow_reset();VW_P32(p+1,1);follow_drain=drain;
 if(where==1)follow_boot=1;else follow_tick=1;
 command(p,5);
 if(follow_tick){follow_tick=0;follow_stop();} /* deferred IRQ after unmask */
 CHECK(follow_injected==1);CHECK(!lease_active&&!velocity_active&&!enable_requested);
 if(where==1)CHECK(response[0]==APP_LOCKED);
 return 0;
}
static unsigned heartbeat_valid(void) {
 uint8_t p[5]={5};follow_reset();VW_P32(p+1,1);command(p,5);
 CHECK(response[0]==APP_OK&&lease_active&&lease_ms==test_ms);
 VehicleApp_Stop();command(p,5);CHECK(response[0]!=APP_OK&&!lease_active);
 follow_reset();__disable_irq();command(p,5);CHECK(__get_PRIMASK()==1);__enable_irq();
 return 0;
}
static unsigned readonly_allowlist(void) {
 unsigned code,kind;uint8_t p[11]={0};
 for(kind=0;kind<2;kind++)for(code=0x20;code<=0x3f;code++) {
  unsigned off=kind?4:0;follow_reset();lease_active=0;p[0]=kind?6:4;
  p[1+off]=5;p[2+off]=0xc5;p[3+off]=1;p[4+off]=(uint8_t)code;
  p[5+off]=(uint8_t)(0xc5+1+code);p[6+off]=0x5c;
  CHECK(VehicleApp_LegacyAllowed(p,(uint16_t)(7+off))==(code<=0x32));
  CHECK(!lease_active);
 }
 /* Known read opcode with extra arguments is not an unprivileged read. */
 follow_reset();lease_active=0;p[0]=4;p[1]=6;p[2]=0xc5;p[3]=1;p[4]=0x20;
 CHECK(!VehicleApp_LegacyAllowed(p,8)&&!lease_active);
 /* DEBUG diagnostics remain controlled by the existing mode and STOP gates. */
 mode=APP_DEBUG;p[4]=0x33;CHECK(VehicleApp_LegacyAllowed(p,8));
 VehicleApp_Stop();CHECK(!VehicleApp_LegacyAllowed(p,8));
 return 0;
}
/* Payloads are captured before STOP but delivered only after parking/echo settle. */
static void late_packet(uint8_t *p,uint8_t sub,uint32_t epoch) {
 unsigned i;memset(p,0,25);p[0]=sub;VW_P32(p+1,epoch);VW_P32(p+5,1);
 if(sub==0x11){VW_PF32(p+9,.1f);VW_PF32(p+13,0);}
 if(sub==0x12)p[5]=1;
 if(sub==0x13)for(i=0;i<4;i++)VW_PF32(p+9+4*i,10);
}
static unsigned stop_then_deliver(uint8_t sub) {
 uint8_t p[25];follow_reset();geometry_valid=1;wheel_radius=.0325f;
 track_width=.23429f;gear_ratio=1;max_rpm=600;last_token=0;
 late_packet(p,sub,control_epoch);VehicleApp_Stop();motor_step(100);motor_step(102);
 CHECK(!stop_latch&&!echo_dirty&&!lease_active);
 command(p,sub==5?5:(sub==0x11?17:(sub==0x12?6:25)));
 CHECK(response[0]!=APP_OK&&!lease_active&&!velocity_active&&!enable_requested);
 return 0;
}
static unsigned fresh_explicit_restart(void) {
 uint8_t old[25],fresh[25],q=1;uint32_t previous,epoch;
 follow_reset();last_token=0;previous=control_epoch;late_packet(old,0x13,previous);
 VehicleApp_Stop();motor_step(100);motor_step(102);command(&q,1);
 epoch=VW_U32(response+16);CHECK(epoch!=previous&&response[0]==APP_OK);
 late_packet(fresh,0x13,epoch);command(fresh,25);
 CHECK(response[0]==APP_OK&&lease_active&&velocity_active&&last_token==1);
 VW_P32(old+5,0x7fffffffu);command(old,25);
 CHECK(response[0]!=APP_OK&&lease_active&&last_token==1); /* stale traffic cannot cancel fresh run */
 return 0;
}
static unsigned epoch_wrap(void) {
 follow_reset();control_epoch=0xffffffffu;VehicleApp_Stop();
 CHECK(control_epoch!=0&&control_epoch!=0xffffffffu);return 0;
}
static unsigned single_transition_epoch(void) {
 uint8_t p[2]={2,APP_DEBUG};uint32_t epoch;
 follow_reset();command(p,2);CHECK(response[0]==APP_OK&&control_epoch==2);
 VehicleApp_UsbReset();epoch=control_epoch;VehicleApp_GatewayTick();
 CHECK(epoch==3&&control_epoch==epoch&&mode==APP_NORMAL);return 0;
}
/* 探针模拟可屏蔽IRQ；已屏蔽时延后到命令返回，不能伪造屏蔽区内STOP。 */
static void follow_admission_hook(unsigned sub,unsigned stage) {
 if(follow_handler!=sub||follow_stage!=stage||follow_injected||follow_deferred)return;
 follow_mask_seen=__get_PRIMASK();
 if(follow_mask_seen)follow_deferred=1;else follow_stop();
}
static uint16_t admission_packet(uint8_t *p,unsigned sub) {
 memset(p,0,46);p[0]=(uint8_t)sub;VW_P32(p+1,control_epoch);
 if(sub==0x16)return 5;
 if(sub==0x22){VW_P32(p+5,18);VW_P64(p+9,200000);VW_P32(p+17,20);return 46;}
 if(sub==0x23){mode=APP_DEBUG;p[1]=1;return 2;}
 mode=APP_DEBUG;p[1]=1;p[2]=5;memcpy(p+3,"\xC5\x01\x20\xE6\x5C",5);return 8;
}
static unsigned admission_race(unsigned sub,unsigned stage) {
 uint8_t p[46];uint16_t n;follow_reset();lease_active=0;clear_requested=0;last_token=17;
 n=admission_packet(p,sub);follow_handler=sub;follow_stage=stage;follow_drain=1;follow_arm_result=APP_OK;
 command(p,n);
 if(follow_deferred){follow_deferred=0;follow_stop();}
 CHECK(follow_injected==1&&!clear_requested&&!lease_active&&!follow_arm_pending);
 if(stage==1){CHECK(response[0]==APP_LOCKED&&!follow_arm_calls&&last_token==17);}
 else {CHECK(follow_mask_seen==1&&response[0]==APP_OK);}
 CHECK(__get_PRIMASK()==0);return 0;
}
static unsigned admission_success(unsigned sub) {
 uint8_t p[46];uint16_t n;follow_reset();lease_active=0;clear_requested=0;last_token=17;
 n=admission_packet(p,sub);follow_arm_result=APP_OK;command(p,n);CHECK(response[0]==APP_OK);
 if(sub==0x16)CHECK(clear_requested&&!lease_active);else CHECK(lease_active&&follow_arm_pending);
 /* 嵌套调用必须保持调用者原来的PRIMASK，不擅自开放中断。 */
 lease_active=0;clear_requested=0;last_token=17;__disable_irq();command(p,n);
 CHECK(__get_PRIMASK()==1&&response[0]==APP_OK);__enable_irq();return 0;
}
static unsigned clear_stop_gate(void) {
 uint8_t p[5]={0x16};follow_reset();lease_active=0;clear_requested=0;
 VW_P32(p+1,control_epoch);stop_latch=1;command(p,5);
 CHECK(response[0]==APP_LOCKED&&!clear_requested);return 0;
}
static unsigned arm_rejection_no_lease(void) {
 uint8_t p[46];uint16_t n;unsigned result;
 for(result=APP_LOCKED;result<=APP_BUSY;result++){
  follow_reset();lease_active=0;last_token=17;n=admission_packet(p,0x22);follow_arm_result=result;
  command(p,n);CHECK(response[0]==result&&!lease_active&&last_token==17&&!follow_arm_pending);
 }
 follow_reset();lease_active=0;last_token=17;n=admission_packet(p,0x22);VehicleApp_Stop();stop_latch=0;
 command(p,n);CHECK(response[0]!=APP_OK&&!follow_arm_calls&&!lease_active);return 0;
}
static unsigned ancillary_race(unsigned sub) {
 uint8_t p[5];follow_reset();lease_active=0;motion_inhibit=(sub==4);p[0]=(uint8_t)sub;VW_P32(p+1,control_epoch);
 follow_handler=sub;follow_stage=1;follow_drain=1;command(p,(sub==4&&follow_epoch_unlock)?5:1);
 CHECK(follow_injected==1&&response[0]==APP_LOCKED&&!ping_active);
 if(sub==4)CHECK(motion_inhibit);return 0;
}
static unsigned ancillary_success(void) {
 uint8_t p[5]={4};follow_reset();lease_active=0;motion_inhibit=1;VW_P32(p+1,control_epoch);command(p,follow_epoch_unlock?5:1);
 CHECK(response[0]==APP_OK&&!motion_inhibit);p[0]=0x14;command(p,1);
 CHECK(response[0]==APP_OK&&ping_active);return 0;
}
static unsigned recovery_gate(unsigned kind) {
 uint8_t p[5]={4};uint16_t n;follow_reset();lease_active=0;motion_inhibit=1;
 VW_P32(p+1,control_epoch);n=follow_epoch_unlock?5:1;
 if(kind==0)follow_recovery_ready=0;
 if(kind==1)n=1; /* 旧无纪元解锁即使在STOP完成后到达也不得解除锁 */
 if(kind==1||kind==2){VehicleApp_Stop();stop_latch=0;}
 if(kind==4)__disable_irq();
 command(p,n);
 if(kind==4){CHECK(__get_PRIMASK()==1);__enable_irq();}
 if(kind<3)CHECK(response[0]!=APP_OK&&motion_inhibit&&!lease_active);
 else {CHECK(response[0]==APP_OK&&!motion_inhibit&&!lease_active);if(kind==4)CHECK(follow_ready_mask==1);}
 return 0;
}
volatile unsigned follow_cases[35];
int main(void) {
 (void)response_size;(void)echo_enabled;(void)raw_size;
 follow_cases[0]=heartbeat_race(1,0);follow_cases[1]=heartbeat_race(1,1);
 follow_cases[2]=heartbeat_race(2,0);follow_cases[3]=heartbeat_race(2,1);
 follow_cases[4]=heartbeat_valid();follow_cases[5]=readonly_allowlist();
 follow_cases[6]=stop_then_deliver(5);follow_cases[7]=stop_then_deliver(0x11);
 follow_cases[8]=stop_then_deliver(0x12);follow_cases[9]=stop_then_deliver(0x13);
 follow_cases[10]=fresh_explicit_restart();follow_cases[11]=epoch_wrap();follow_cases[12]=single_transition_epoch();
 follow_cases[13]=admission_race(0x16,1);follow_cases[14]=admission_race(0x16,2);
 follow_cases[15]=admission_race(0x22,1);follow_cases[16]=admission_race(0x22,2);
 follow_cases[17]=admission_race(0x23,1);follow_cases[18]=admission_race(0x23,2);
 follow_cases[19]=admission_race(0x25,1);follow_cases[20]=admission_race(0x25,2);
 follow_cases[21]=admission_success(0x16);follow_cases[22]=admission_success(0x22);
 follow_cases[23]=admission_success(0x23);follow_cases[24]=admission_success(0x25);
 follow_cases[25]=clear_stop_gate();follow_cases[26]=arm_rejection_no_lease();
 follow_cases[27]=ancillary_race(4);follow_cases[28]=ancillary_race(0x14);follow_cases[29]=ancillary_success();
 follow_cases[30]=recovery_gate(0);follow_cases[31]=recovery_gate(1);follow_cases[32]=recovery_gate(2);follow_cases[33]=recovery_gate(3);follow_cases[34]=recovery_gate(4);
 {unsigned i,failed=0;for(i=0;i<35;i++)failed+=!!follow_cases[i];return failed;}
}
