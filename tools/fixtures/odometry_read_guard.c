/* Real driver timing: long reply must finish before a second read, not motion. */
int main(void){
 uint8_t cmd[5],length,id=1;unsigned i,before;uint64_t complete;
 const uint8_t long_fn[]={0x21,0x22,0x24,0x25,0x26,0x27,0x28,0x2a,0x2b,0x31,0x32};
 handle.Instance=&instance;clock_step=0;
 for(i=0;i<sizeof(long_fn);i++){
  CHECK(MotorCAN_Init(&handle)==MOTOR_CAN_OK);test_us=100000;immediate=0;before=submitted;
  MotorCAN_BuildSimple(cmd,&length,1,long_fn[i]);CHECK(!MotorCAN_QueueRawCommand(cmd,length));MotorCAN_TryTransmit();CHECK(submitted==before+1);
  test_us=101000;HAL_CAN_TxMailbox0CompleteCallback(&handle);complete=test_us;
  CHECK(!MotorCAN_QueueOdometry(1,1));test_us=complete+2000;MotorCAN_TryTransmit();CHECK(submitted==before+1);
  test_us=complete+5999;MotorCAN_TryTransmit();CHECK(submitted==before+1);
  test_us=complete+6000;MotorCAN_TryTransmit();CHECK(submitted==before+2);HAL_CAN_TxMailbox0CompleteCallback(&handle);
 }
 /* STOP keeps its prior 2ms bound, including while a reply is guarded. */
 CHECK(!MotorCAN_Init(&handle));test_us=200000;
 MotorCAN_BuildSimple(cmd,&length,1,0x32);CHECK(!MotorCAN_QueueRawCommand(cmd,length));MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);
 before=submitted;CHECK(!MotorCAN_DisableNow(&id,1,true));test_us+=2000;MotorCAN_TryTransmit();CHECK(submitted==before+1);HAL_CAN_TxMailbox0CompleteCallback(&handle);
 /* Short RPM replies keep 2ms; no generic 6ms throttle on all commands. */
 CHECK(!MotorCAN_Init(&handle));test_us=300000;CHECK(!MotorCAN_QueueOdometry(1,3));MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);
 before=submitted;CHECK(!MotorCAN_QueueOdometry(2,4));test_us+=2000;MotorCAN_TryTransmit();CHECK(submitted==before+1);
 /* NORMAL probe must not rely on an old, interleavable echo-open command. */
 CHECK(!MotorCAN_Init(&handle));echo_debug=0;clock_step=0;test_us=400000;
 MotorCAN_BuildSimple(cmd,&length,1,0x20);CHECK(!MotorCAN_QueueRawCommand(cmd,length));
 CHECK(g_tx_count==3&&g_tx_queue[0].data[2]==0x6f&&g_tx_queue[0].data[3]==0);
 CHECK(g_tx_queue[1].data[2]==0x20&&g_tx_queue[2].data[2]==0x6f&&g_tx_queue[2].data[3]==1);
 CHECK(g_tx_queue[0].odometry_echo_open&&!g_tx_queue[1].odometry_serial);
 /* Insufficient room leaves no half-open echo transaction. */
 CHECK(!MotorCAN_Init(&handle));g_tx_count=30;g_tx_head=30;
 CHECK(MotorCAN_QueueRawCommand(cmd,length)==MOTOR_CAN_QUEUE_FULL&&g_tx_count==30);
 /* DEBUG remains a single query; malformed checksum remains rejected. */
 CHECK(!MotorCAN_Init(&handle));echo_debug=1;CHECK(!MotorCAN_QueueRawCommand(cmd,length));CHECK(g_tx_count==1);
 cmd[3]^=1;CHECK(MotorCAN_QueueRawCommand(cmd,length)==MOTOR_CAN_INVALID_ARGUMENT);
 return 0;
}
