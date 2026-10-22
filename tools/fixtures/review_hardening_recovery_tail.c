
int main(void){
 /* 读请求起步即HAL_BUSY也会到ERROR，不需要等IN_FLIGHT超时。 */
 g_io_state=IMU_IO_ERROR;g_status.valid=1;process();
 CHECK(recoveries==1&&!g_status.valid&&g_retry_pending&&g_io_state==IMU_IO_IDLE);
 test_ms=1001;g_io_state=IMU_IO_ERROR;process();CHECK(recoveries==1&&g_next_sample_cycles==99u*72000u);
 test_ms=1100;g_io_state=IMU_IO_ERROR;process();CHECK(recoveries==2);
 test_ms=0xfffffff0u;g_io_state=IMU_IO_ERROR;process();CHECK(recoveries==3);
 test_ms=0x54u;g_io_state=IMU_IO_ERROR;process();CHECK(recoveries==4);
 return 0;
}
