int main(void){
 uint8_t ping[1]={0x14},status[1]={0x15};unsigned t;
 can_samples=(QueueHandle_t)1;replies=(QueueHandle_t)2;unready=1;command(ping,1);CHECK(response[0]==APP_NOT_READY&&!ping_active);
 unready=0;command(ping,1);CHECK(response[0]==APP_OK&&ping_active);raw_fail=1;
 for(t=100;t<=1700;t++){test_ms=t;motor_step(t);}
 CHECK(!ping_active);command(status,1);CHECK(response_size==40&&response[7]==APP_IO_ERROR);
 raw_fail=0;command(ping,1);CHECK(response[0]==0&&ping_active);for(t=1701;t<2500;t++){test_ms=t;motor_step(t);}
 CHECK(!ping_active);command(status,1);CHECK(response[7]==0);
 test_ms=0xFFFFFF00u;command(ping,1);CHECK(response[0]==0&&ping_active);raw_fail=1;motor_step(0x4DAu);CHECK(ping_active);motor_step(0x4DCu);CHECK(!ping_active); /* exact deadline wraps to0x4DC */
 raw_fail=0;test_ms=3000;command(ping,1);VehicleApp_Stop();CHECK(!ping_active&&!lease_active);motor_step(3001);motor_step(3002);CHECK(!echo_dirty);
 CHECK(!echo_enabled&&raw_size[0]==6&&last_packet_seq==0);return 0;
}
