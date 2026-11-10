int main(void){
 unsigned t,queries;uint8_t status[1]={0x15};
 can_samples=(QueueHandle_t)1;replies=(QueueHandle_t)2;mode=APP_DEBUG;telemetry_period=20;telemetry_mask=4;stream_enabled=1;
 for(t=1;t<=1000;t++){test_ms=t;motor_step(t);VehicleApp_GatewayTick();}
 stream_enabled=0;for(t=1001;t<1020;t++){test_ms=t;VehicleApp_GatewayTick();}
 CHECK(echo_enabled&&raw_size[0]==5);CHECK(raw_count==50&&produced==200) /* 20ms scan: 50 queries x 4 reply fragments */;CHECK(telemetry_drops==0);CHECK(queued_count==0);CHECK(delivered==produced);
 queries=raw_count;mock_usb_free=3;for(t=1020;t<1200;t++){test_ms=t;motor_step(t);VehicleApp_GatewayTick();}CHECK(raw_count==queries);
 mock_usb_free=8;queue_free=7;motor_step(1201);CHECK(raw_count==queries);queue_free=32;motor_step(1206);CHECK(raw_count==queries+1);
 {uint8_t bytes[8]={0},previous=last_packet_seq;unsigned before=delivered,drops=telemetry_drops;
 for(t=0;t<40;t++)VehicleApp_CanRx(1,bytes,8,1207000);
 CHECK(queued_count==7&&telemetry_drops==drops+33);mock_usb_free=3;test_ms=1207;VehicleApp_GatewayTick();CHECK(queued_count==7);
 mock_usb_free=8;test_ms=1208;VehicleApp_GatewayTick();CHECK(!queued_count&&delivered-before==7);CHECK((uint8_t)(last_packet_seq-previous)==3);
 before=delivered;for(t=0;t<20;t++)VehicleApp_CanRx(1,bytes,8,1209000);
 test_ms=1209;VehicleApp_GatewayTick();CHECK(queued_count==12&&delivered-before==8);
 test_ms=1210;VehicleApp_GatewayTick();CHECK(queued_count==4);test_ms=1211;VehicleApp_GatewayTick();CHECK(queued_count==0);
 for(t=0;t<17;t++)VehicleApp_CanRx(1,bytes,8,1212000);
 queries=raw_count;motor_step(1220);CHECK(raw_count==queries);telemetry_period=0;test_ms=1221;VehicleApp_GatewayTick();CHECK(queued_count==9);
 test_ms=1222;VehicleApp_GatewayTick();test_ms=1223;VehicleApp_GatewayTick();CHECK(!queued_count);
 }
 command(status,1);CHECK(response_size==40);return 0;
}
