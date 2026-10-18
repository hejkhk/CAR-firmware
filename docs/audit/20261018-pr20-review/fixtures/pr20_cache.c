int main(void){
 uint8_t p[48]={0},full[232]={0};F103Pose pose;unsigned head;
 g_f103_compatible=1;g_f103_boot_id=42;g_sync_valid=1;g_clock_offset_us=5000;g_last_sync_sample_us=990000;g_last_f103_response_us=999000;
 p[1]=0x11;p[2]=3;wr_u32(p+4,10);wr_u64(p+8,1004000);wr_f32(p+16,1);
 update_pose(p,48,1000000);CHECK(F103Link_GetPose(&pose));
 test_mode=APP_DEBUG;CHECK(!F103Link_GetPose(&pose));
 head=g_usb_tx_head;send_f407_pose(4);CHECK(g_usb_tx_length[head]==24);CHECK(g_usb_tx_queue[head][6]==STATUS_NO_CACHE);
 full[1]=9;full[2]=3;wr_u32(full+8,10);wr_u64(full+120,1004000);wr_f32(full+32,1);wr_f32(full+96,1);wr_u16(full+26,100);
 update_pose(full,232,1000000);CHECK(F103Link_GetPose(&pose));CHECK(pose.gyro_rads[0]!=0);CHECK(g_pose_payload[26]==100);
 head=g_usb_tx_head;send_f407_pose(5);CHECK(g_usb_tx_length[head]==264);CHECK(g_usb_tx_queue[head][6]==0);
 CHECK(g_pose.f407_sample_time_us==999000);return 0;
}
