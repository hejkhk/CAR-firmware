int main(void){uint8_t pose[96]={7,1},ack[2]={0,5};ProtocolMessage m;unsigned i;uint8_t wire[170];uint16_t n;
 wi_selected=1;wi_accept=1;wi_sent_calls=wi_sent_len=0;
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
 /* One AT transaction contains complete FIFO frames; USB remains single-frame. */
 F103Link_ResetUsb();wi_sent_calls=0;wi_accept=1;pose[0]=7;
 CHECK(F103Link_QueueUsb(0xE0,1,pose,80));CHECK(F103Link_QueueUsb(0xC0,2,ack,2));pose[0]=8;
 CHECK(F103Link_QueueUsb(0xE0,3,pose,96));service_usb_tx();
 CHECK(wi_sent_calls==1&&wi_sent_len==202);CHECK(g_usb_tx_tail==g_usb_tx_head&&g_usb_tx_active);
 CHECK(wi_sent[2]==0xE0&&wi_sent[3]==1&&wi_sent[90]==0xC0&&wi_sent[91]==2&&wi_sent[100]==0xE0&&wi_sent[101]==3);
 service_usb_tx();CHECK(wi_sent_calls==1);F103Link_UsbTxComplete();
 /* A rejected batch consumes nothing, so a later retry transmits exactly once. */
 CHECK(F103Link_QueueUsb(0xC0,4,ack,2));wi_accept=0;i=g_usb_tx_tail;service_usb_tx();
 CHECK(g_usb_tx_tail==i&&!g_usb_tx_active);wi_accept=1;service_usb_tx();
 CHECK(g_usb_tx_tail==g_usb_tx_head&&g_usb_tx_active&&wi_sent_len==10);F103Link_UsbTxComplete();
 /* Exact 520-byte boundary; never split the next frame or overrun the active copy. */
 {uint8_t large[256]={0};CHECK(F103Link_QueueUsb(0xC0,5,large,256));CHECK(F103Link_QueueUsb(0xC0,6,large,248));CHECK(F103Link_QueueUsb(0xC0,7,ack,2));
 service_usb_tx();CHECK(wi_sent_len==520&&g_usb_tx_tail!=g_usb_tx_head);CHECK(wi_sent[2]==0xC0&&wi_sent[3]==5&&wi_sent[266]==0xC0&&wi_sent[267]==6);
 F103Link_UsbTxComplete();service_usb_tx();CHECK(wi_sent_len==10&&wi_sent[3]==7&&g_usb_tx_tail==g_usb_tx_head);F103Link_UsbTxComplete();
 CHECK(F103Link_QueueUsb(0xC0,8,large,256));CHECK(F103Link_QueueUsb(0xC0,9,large,256));service_usb_tx();CHECK(wi_sent_len==264&&g_usb_tx_tail!=g_usb_tx_head);
 F103Link_UsbTxComplete();service_usb_tx();CHECK(wi_sent_len==264&&wi_sent[3]==9&&g_usb_tx_tail==g_usb_tx_head);F103Link_UsbTxComplete();}
 wi_selected=0;F103Link_ResetUsb();pose[0]=7;CHECK(F103Link_QueueUsb(0xE0,0,pose,80));CHECK(F103Link_QueueUsb(0xE0,0,pose,80));CHECK(g_usb_tx_head!=(g_usb_tx_tail+1)%USB_TX_QUEUE_SIZE);
 {unsigned before=wi_sent_calls;uint8_t first=g_usb_tx_tail;service_usb_tx();CHECK(g_usb_tx_tail==(first+1)%USB_TX_QUEUE_SIZE&&g_usb_tx_tail!=g_usb_tx_head);CHECK(wi_sent_calls==before);F103Link_UsbTxComplete();}
 return 0;}
