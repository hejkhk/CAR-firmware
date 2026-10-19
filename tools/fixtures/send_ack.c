int main(void){
 replies=(QueueHandle_t)1;can_samples=(QueueHandle_t)2;telemetry_period=0;ack_pending=6;usb_space=8;
 VehicleApp_GatewayTick();CHECK(ack_pending==2&&ack_sent==4);
 usb_space=0;VehicleApp_GatewayTick();CHECK(ack_pending==2&&ack_sent==4);
 usb_space=8;VehicleApp_GatewayTick();CHECK(ack_pending==0&&ack_sent==6);
 return 0;
}
