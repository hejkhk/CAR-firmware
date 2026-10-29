static uint8_t test_boot=1,test_bus_ready=1,test_storage_busy;
static void reset_ir(void){
 mode=APP_NORMAL;ir_active=0;lease_active=velocity_active=0;stop_latch=0;
 echo_dirty=ping_active=enable_requested=clear_requested=0;fatal_reason=motion_inhibit=0;
 queue_free=32;test_boot=test_bus_ready=1;test_storage_busy=0;fail_start=0;reset_node=0;usb_reset=0;
}
static IrEvent event(uint8_t key,uint8_t repeat){
 IrEvent e;e.at_us=test_ms*1000u;e.code=0;e.key=key;e.repeat=repeat;return e;
}
static void submit(uint8_t key,uint8_t repeat){IrEvent e=event(key,repeat);ir_submit(&e,test_ms*1000u,stop_generation);}
int main(void){
 unsigned before,i;uint8_t pc[25]={0x13},beat[5]={5},st[1]={0x61};IrEvent e;
 CHECK(!echo_enabled&&raw_size[0]==0);
 test_ms=1000;reset_ir();submit(IR_FORWARD,0);
 CHECK(ir_active&&lease_active&&drive_start_pending&&velocity_dirty);
 CHECK(wheel_target[0]==10&&wheel_target[1]==10&&wheel_target[2]==-10&&wheel_target[3]==-10);
 motor_step(test_ms);CHECK(start_calls==1&&speed_calls==1);
 before=speed_calls;test_ms+=100;submit(IR_FORWARD,1);motor_step(test_ms);
 CHECK(ir_active&&lease_active&&start_calls==1&&speed_calls==before);
 submit(IR_LEFT,0);CHECK(wheel_target[0]==-10&&wheel_target[2]==-10);
 submit(IR_RIGHT,0);CHECK(wheel_target[0]==10&&wheel_target[2]==10);
 submit(IR_BACKWARD,0);CHECK(wheel_target[0]==-10&&wheel_target[2]==10);
 VW_P32(beat+1,control_epoch);command(beat,5);CHECK(response[0]==APP_BUSY);
 VW_P32(pc+1,control_epoch);VW_P32(pc+5,1);for(i=0;i<4;i++)VW_PF32(pc+9+i*4,20);
 command(pc,25);CHECK(response[0]==APP_BUSY&&wheel_target[0]==-10);
 command(st,1);CHECK(response[0]==APP_OK&&response[3]==1&&response_size==40);
 submit(IR_STOP,0);CHECK(!ir_active&&!lease_active&&!velocity_active&&stop_latch);
 reset_ir();lease_active=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();velocity_active=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();submit(IR_FORWARD,1);CHECK(!ir_active&&!lease_active);
 reset_ir();mode=APP_DEBUG;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();mode=APP_MAINTENANCE;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();test_boot=0;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();test_bus_ready=0;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();usb_reset=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();test_storage_busy=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();motion_inhibit=1;submit(IR_FORWARD,0);CHECK(!ir_active&&motion_inhibit);
 reset_ir();fatal_reason=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();stop_latch=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();echo_dirty=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();ping_active=1;submit(IR_FORWARD,0);CHECK(!ir_active);
 reset_ir();queue_free=27;submit(IR_FORWARD,0);CHECK(!ir_active&&!lease_active);
 reset_ir();e=event(IR_FORWARD,0);e.at_us-=100001u;ir_submit(&e,test_ms*1000u,stop_generation);CHECK(!ir_active);
 reset_ir();e=event(IR_FORWARD,0);ir_submit(&e,test_ms*1000u,stop_generation-1u);CHECK(!ir_active);
 reset_ir();before=start_calls;stop_during_check=1;submit(IR_FORWARD,0);motor_step(test_ms+10);
 CHECK(start_calls==before&&!ir_active&&!lease_active); /* final epoch after CAN helper */
 reset_ir();submit(IR_FORWARD,0);test_ms+=221;motor_step(test_ms);
 CHECK(!ir_active&&!lease_active&&!velocity_active);
 reset_ir();submit(IR_FORWARD,0);ir_started_us=test_ms*1000u-IR_MAX_HOLD_US;motor_step(test_ms);
 CHECK(!ir_active&&!lease_active);
 reset_ir();submit(IR_FORWARD,0);fail_start=1;motor_step(test_ms+10);
 CHECK(!ir_active&&!lease_active);fail_start=0;
 reset_ir();submit(IR_FORWARD,0);VehicleApp_UsbReset();CHECK(!ir_active&&!lease_active);
 reset_ir();submit(IR_FORWARD,0);{uint8_t m[2]={2,APP_DEBUG};command(m,2);}
 CHECK(mode==APP_DEBUG&&!ir_active&&!lease_active);
 reset_ir();test_ms=0x00418900u;submit(IR_FORWARD,0);test_ms+=100;submit(IR_FORWARD,1);
 CHECK(ir_active);test_ms+=221;motor_step(test_ms);CHECK(!ir_active);
 return 0;
}
