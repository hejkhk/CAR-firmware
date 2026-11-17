volatile unsigned runtime_cases[7],runtime_metrics[4];
static unsigned rx_calls,refill;static uint64_t rx_stamp;
static void runtime_rx(uint64_t stamp){
 rx_calls++;rx_stamp=stamp;
 if(refill){
  MotorRxItem_t *p=&g_rx_queue[g_rx_head];refill--;
  memset(p,0,sizeof(*p));p->header.DLC=1;p->received_us=stamp+1;
  g_rx_head=(uint8_t)((g_rx_head+1u)%MOTOR_RX_QUEUE_DEPTH);
 }
}
static void setup_runtime(void){
 memset(&instance,0,sizeof(instance));memset(&handle,0,sizeof(handle));handle.Instance=&instance;
 (void)MotorCAN_Init(&handle);scan_visits=0;rx_calls=refill=0;echo_debug=1;
 immediate=fail_submit=no_mailbox=0;clock_step=0;test_us=1000000;
}
static unsigned run_runtime(unsigned n){
 unsigned i;uint8_t p[5]={0xc5,1,0x20,0xe6,0x5c};
 setup_runtime();
 if(n==0){
  for(i=0;i<20;i++)CHECK(MotorCAN_QueueRawCommand(p,5)==MOTOR_CAN_OK);
  for(i=0;i<200;i++)MotorCAN_CancelOdometry();
  runtime_metrics[0]=scan_visits;CHECK(!scan_visits&&g_tx_count==20);
 }else if(n==1){
  /* Wrap and stable FIFO compaction, preserving non-query commands. */
  g_tx_head=g_tx_tail=MOTOR_CAN_TX_QUEUE_DEPTH-2;
  CHECK(!MotorCAN_QueueRawCommand(p,5));CHECK(!MotorCAN_QueueOdometry(2,77));
  p[1]=3;p[3]=0xe8;CHECK(!MotorCAN_QueueRawCommand(p,5));
  MotorCAN_CancelOdometry();CHECK(g_tx_count==2);
  CHECK(g_tx_queue[g_tx_tail].data[1]==1&&g_tx_queue[(g_tx_tail+1)%MOTOR_CAN_TX_QUEUE_DEPTH].data[1]==3);
  scan_visits=0;MotorCAN_CancelOdometry();CHECK(!scan_visits);
 }else if(n==2){
  /* In-flight/partial commands are never removed by this optimization. */
  CHECK(!MotorCAN_QueueOdometry(1,78));g_tx_queue[g_tx_tail].offset=1;
  MotorCAN_CancelOdometry();CHECK(g_tx_count==1&&g_tx_queue[g_tx_tail].odometry_serial==78);
  g_tx_queue[g_tx_tail].offset=0;MotorCAN_CancelOdometry();CHECK(!g_tx_count);
  CHECK(!MotorCAN_QueueOdometry(1,79));MotorCAN_YieldQueries();CHECK(!g_tx_count);
  MotorCAN_CancelOdometry();scan_visits=0;MotorCAN_CancelOdometry();CHECK(!scan_visits);
 }else if(n==3){
  /* Every consumed frame creates another IRQ arrival: this turn must end. */
  memset(&g_rx_queue[0],0,sizeof(g_rx_queue[0]));g_rx_queue[0].header.DLC=1;
  g_rx_queue[0].received_us=1;g_rx_head=1;refill=60;
  MotorCAN_DrainRxQueue();runtime_metrics[1]=rx_calls;
  CHECK(rx_calls==MOTOR_RX_QUEUE_DEPTH-1&&g_rx_tail!=g_rx_head);
  while(g_rx_tail!=g_rx_head)MotorCAN_DrainRxQueue();
  CHECK(rx_calls==61&&rx_stamp==61);
 }else if(n==4){
  echo_debug=0;CHECK(!MotorCAN_QueueOdometry(1,80));CHECK(g_tx_count==3);
  MotorCAN_CancelOdometry();CHECK(g_tx_count==2);
  CHECK(g_tx_queue[g_tx_tail].data[2]==0x6f&&g_tx_queue[g_tx_tail].data[3]==0);
  CHECK(g_tx_queue[(g_tx_tail+1)%MOTOR_CAN_TX_QUEUE_DEPTH].data[2]==0x6f&&g_tx_queue[(g_tx_tail+1)%MOTOR_CAN_TX_QUEUE_DEPTH].data[3]==1);
  scan_visits=0;MotorCAN_CancelOdometry();CHECK(!scan_visits);
 }else if(n==5){
  memset(&g_rx_queue[0],0,sizeof(g_rx_queue[0]));g_rx_queue[0].header.DLC=1;
  g_rx_queue[0].received_us=1;g_rx_head=1;refill=60;g_safety_stop_pending=1;
  submitted=0;MotorCAN_Process();
  CHECK(rx_calls==15&&g_rx_tail!=g_rx_head);
  CHECK(!g_safety_stop_pending&&g_safety_disable_needed==15&&submitted==1);
 }else{
  for(i=0;i<MOTOR_CAN_TX_QUEUE_DEPTH;i++)CHECK(!MotorCAN_QueueRawCommand(p,5));
  CHECK(MotorCAN_QueueOdometry(1,90)==MOTOR_CAN_QUEUE_FULL);
  MotorCAN_CancelOdometry();CHECK(!scan_visits&&g_tx_count==MOTOR_CAN_TX_QUEUE_DEPTH);
  CHECK(!MotorCAN_Init(&handle));CHECK(!g_tx_count);
  CHECK(!MotorCAN_QueueOdometry(1,91));MotorCAN_CancelOdometry();CHECK(!g_tx_count);
 }
 return 0;
}
int main(void){unsigned i,failed=0;(void)masked;(void)published;for(i=0;i<7;i++){runtime_cases[i]=run_runtime(i);failed+=!!runtime_cases[i];}return failed;}
