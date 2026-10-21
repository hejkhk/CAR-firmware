/* Real on_usb_message -> handle_motor_usb; HAL/CAN are test doubles.
 * Verify both admission and enqueue are masked, and the caller mask is restored. */
int main(void) {
 ProtocolMessage m;unsigned before;
 memset(&m,0,sizeof(m));m.cmd=CMD_MOTOR;m.seq=1;m.len=8;
 m.payload[0]=4;m.payload[1]=6;m.payload[2]=0xC5;m.payload[3]=1;
 m.payload[4]=0xFA;m.payload[5]=0;m.payload[6]=0xC0;m.payload[7]=0x5C;
 __set_PRIMASK(0);audit_allow=1;on_usb_message(&m);
 CHECK(audit_gate_mask==1);CHECK(audit_queue_mask==1);CHECK(audit_queued==1);CHECK(__get_PRIMASK()==0);
 __set_PRIMASK(1);on_usb_message(&m);CHECK(__get_PRIMASK()==1);CHECK(audit_queued==2);
 __set_PRIMASK(0);audit_allow=0;before=audit_queued;on_usb_message(&m);
 CHECK(audit_queued==before);CHECK(__get_PRIMASK()==0);CHECK(audit_gate_mask==1);
 return failures;
}
