int main(void){uint8_t pose[96]={7,1},ack[2]={0,5};ProtocolMessage m;unsigned i;uint8_t wire[170];uint16_t n;
 /* WiFi keeps at most one unsent snapshot per topic; ACKs retain FIFO position. */
 for(i=0;i<40;i++){pose[4]=(uint8_t)i;CHECK(F103Link_QueueUsb(0xE0,0,pose,80));}
 CHECK(g_usb_tx_head==1&&g_usb_tx_queue[0][10]==39);CHECK(F103Link_UsbFree()==6);
 CHECK(F103Link_QueueUsb(0xC0,7,ack,2));pose[0]=8;CHECK(F103Link_QueueUsb(0xE0,0,pose,96));pose[4]=77;CHECK(F103Link_QueueUsb(0xE0,0,pose,96));
 CHECK(g_usb_tx_head==3&&g_usb_tx_queue[1][2]==0xC0&&g_usb_tx_queue[1][3]==7&&g_usb_tx_queue[2][10]==77);
 memcpy(g_usb_tx_active_buffer,g_usb_tx_queue[0],88);g_usb_tx_tail=1;pose[0]=7;pose[4]=99;CHECK(F103Link_QueueUsb(0xE0,0,pose,80));CHECK(g_usb_tx_active_buffer[10]==39);
 F103Link_ResetUsb();memset(&m,0,sizeof(m));m.cmd=0x40;m.seq=1;m.len=1;m.payload[0]=0x43;on_usb_message(&m);CHECK(!unexpected_stub_calls);CHECK(g_usb_tx_queue[g_usb_tx_tail][6]==APP_LOCKED);
 F103Link_ResetUsb();m.cmd=0x40;m.payload[0]=2;m.payload[1]=1;m.len=2;on_usb_message(&m);CHECK(!unexpected_stub_calls);
 /* Even a fresh envelope never authorizes OTA or DEBUG. */
 F103Link_ResetUsb();m.cmd=0x41;m.len=10;m.payload[0]=0x40;wr_u64(m.payload+1,test_us+150000);m.payload[9]=0x43;on_usb_message(&m);CHECK(!unexpected_stub_calls);
 F103Link_ResetUsb();m.len=14;m.payload[9]=5;wr_u32(m.payload+10,7);wr_u64(m.payload+1,test_us-1);on_usb_message(&m);CHECK(!unexpected_stub_calls);
 /* CRC parser -> fresh envelope -> actual dispatcher, not a call to a policy helper alone. */
 F103Link_ResetUsb();wr_u64(m.payload+1,test_us+150000);n=build_frame(wire,0x41,8,m.payload,m.len);
 for(i=0;i<n;i++)parser_feed(&g_usb_parser,wire[i],0);
 CHECK(unexpected_stub_calls==1);
 wi_selected=0;F103Link_ResetUsb();pose[0]=7;CHECK(F103Link_QueueUsb(0xE0,0,pose,80));CHECK(F103Link_QueueUsb(0xE0,0,pose,80));CHECK(g_usb_tx_head!=(g_usb_tx_tail+1)%USB_TX_QUEUE_SIZE);
 return 0;}
