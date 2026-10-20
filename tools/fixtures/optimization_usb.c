int main(void){
 uint8_t frame[MAX_FRAME],data=0x42;uint16_t n;unsigned i;
 usb_blocked=1;g_usb_tx_active=0;g_usb_tx_head=g_usb_tx_tail=0;g_usb_rx_head=g_usb_rx_tail=0;
 for(i=0;i<7;i++)CHECK(queue_usb_frame(RSP_ECHO,(uint8_t)i,&data,1));
 n=build_frame(frame,CMD_ECHO,99,&data,1);memcpy(g_usb_rx_ring,frame,n);g_usb_rx_head=n;
 F103Link_Process();CHECK(g_usb_rx_tail==0);CHECK(g_diag.usb_tx_queue_drops==0);CHECK(usb_sent==0);
 usb_blocked=0;for(i=0;i<20;i++)F103Link_Process();
 CHECK(g_usb_rx_tail==n);CHECK(usb_sent==8);CHECK(usb_last_seq==99);CHECK(!g_diag.usb_tx_queue_drops);
 return 0;
}
