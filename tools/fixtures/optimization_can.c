#include "motor_can.h"
#include "@ROOT@/F407Project/Core/Src/motor_can.c"
static CAN_TypeDef instance;
static CAN_HandleTypeDef handle;
volatile unsigned submitted,tests_run;
static unsigned immediate,fail_submit,masked,published,no_mailbox;
static unsigned echo_debug=1,echo_model,read_replies,motion_commands;static uint8_t driver_echo[5];
uint8_t VehicleApp_Mode(void){return echo_debug?APP_DEBUG:APP_NORMAL;}
uint8_t VehicleApp_OdometryEchoReady(void){return 1;}
static uint64_t test_us=100000;static uint32_t clock_step=2000;
#define CHECK(x) do { tests_run++; if(!(x)) return __LINE__; } while(0)
HAL_StatusTypeDef HAL_CAN_AddTxMessage(CAN_HandleTypeDef *h,const CAN_TxHeaderTypeDef *header,const uint8_t data[],uint32_t *mailbox){(void)header;(void)data;*mailbox=CAN_TX_MAILBOX0;submitted++;masked=__get_PRIMASK();published=g_tx_frame_in_flight;if(fail_submit)return HAL_ERROR;
 if(echo_model&&data[0]==0xc5&&data[1]>=1&&data[1]<=4){
  if(header->DLC==6&&data[2]==0x6f)driver_echo[data[1]]=(uint8_t)(data[3]==0);
  if(header->DLC==5&&data[2]==0x29&&driver_echo[data[1]])read_replies++;
  if(data[2]==0xf1||data[2]==0xfa)motion_commands++;
 }
 if(immediate)HAL_CAN_TxMailbox0CompleteCallback(h);return HAL_OK;}
uint32_t HAL_CAN_GetTxMailboxesFreeLevel(const CAN_HandleTypeDef *h){(void)h;return no_mailbox?0:3;}

int main(void){
 uint8_t a[5]={0xc5,1,0xfc,0xc2,0x5c},b[5]={0xc5,2,0xfc,0xc3,0x5c};
 handle.Instance=&instance;g_can=&handle;g_diag.initialized=1;
 CHECK(!MotorCAN_QueueRawCommand(a,5));CHECK(!MotorCAN_QueueRawCommand(b,5));
 no_mailbox=1;MotorCAN_TryTransmit();CHECK(submitted==0&&g_tx_count==2&&__get_PRIMASK()==0);no_mailbox=0;
 immediate=1;MotorCAN_TryTransmit();CHECK(masked==1);CHECK(published==1);
 CHECK(g_tx_frame_in_flight==0);CHECK(g_tx_count==1);CHECK(__get_PRIMASK()==0);
 MotorCAN_TryTransmit();CHECK(submitted==2&&g_tx_count==0&&g_tx_frame_in_flight==0);
 immediate=0;CHECK(!MotorCAN_QueueRawCommand(a,5));MotorCAN_TryTransmit();
 CHECK(g_tx_frame_in_flight==1);MotorCAN_TryTransmit();CHECK(submitted==3);
 HAL_CAN_TxMailbox0CompleteCallback(&handle);CHECK(g_tx_frame_in_flight==0);
 CHECK(!MotorCAN_QueueRawCommand(a,5));fail_submit=1;MotorCAN_TryTransmit();
 CHECK(g_tx_count==1&&g_tx_frame_in_flight==0);CHECK(g_tx_queue[g_tx_tail].offset==0);
 CHECK(__get_PRIMASK()==0);__disable_irq();MotorCAN_TryTransmit();CHECK(__get_PRIMASK()==1);__enable_irq();
 fail_submit=0;MotorCAN_TryTransmit();CHECK(g_tx_count==0&&g_tx_frame_in_flight==1);
 HAL_CAN_TxMailbox0AbortCallback(&handle);CHECK(g_tx_frame_in_flight==0&&g_diag.tx_abort_count==1);
 instance.ESR=CAN_ESR_BOFF;CHECK(!MotorCAN_QueueRawCommand(b,5));MotorCAN_TryTransmit();CHECK(g_tx_count==1);
 instance.ESR=0;MotorCAN_TryTransmit();CHECK(g_tx_count==0);HAL_CAN_TxMailbox0CompleteCallback(&handle);
 /* 多片帧不因STOP插队丢失已经开始的后半包。 */
 {uint8_t longcmd[12]={0xc5,1,0xf3,0,0,0,0,0,0,0,0,0x5c};uint8_t ids[1]={1};
 longcmd[10]=MotorCAN_Checksum(longcmd,10);
 CHECK(!MotorCAN_QueueRawCommand(longcmd,12));MotorCAN_TryTransmit();
 CHECK(g_tx_count==1&&g_tx_queue[g_tx_tail].offset==8);
 CHECK(!MotorCAN_StopNow(ids,1,true));CHECK(g_tx_queue[g_tx_tail].offset==8);
 HAL_CAN_TxMailbox0CompleteCallback(&handle);MotorCAN_TryTransmit();
 CHECK(g_tx_queue[g_tx_tail].offset==0&&g_tx_frame_in_flight==1);
 HAL_CAN_TxMailbox0CompleteCallback(&handle);MotorCAN_TryTransmit();CHECK(g_tx_count==0);
 }
 g_tx_frame_in_flight=1;HAL_CAN_TxMailbox1CompleteCallback(&handle);CHECK(g_tx_frame_in_flight==0);
 g_tx_frame_in_flight=1;HAL_CAN_TxMailbox2CompleteCallback(&handle);CHECK(g_tx_frame_in_flight==0);
 g_tx_frame_in_flight=1;HAL_CAN_TxMailbox1AbortCallback(&handle);CHECK(g_tx_frame_in_flight==0);
 g_tx_frame_in_flight=1;HAL_CAN_TxMailbox2AbortCallback(&handle);CHECK(g_tx_frame_in_flight==0);
 {uint8_t ids[4]={1,2,3,4};unsigned i;
 g_tx_count=0;g_tx_head=g_tx_tail=0;g_tx_frame_in_flight=0;
 CHECK(!MotorCAN_SetCommandEcho(ids,4,false));CHECK(g_tx_count==4);
 for(i=0;i<4;i++){CHECK(g_tx_queue[i].data[1]==i+1);CHECK(g_tx_queue[i].data[2]==0x6f);CHECK(g_tx_queue[i].data[3]==1);}
 g_tx_count=0;g_tx_head=g_tx_tail=0;CHECK(!MotorCAN_SetCommandEcho(ids,4,true));CHECK(g_tx_queue[0].data[3]==0);
 g_tx_count=0;g_tx_head=g_tx_tail=0;CHECK(!MotorCAN_EnableMotors(ids,4,true));CHECK(g_tx_queue[0].data[3]==0);
 g_tx_count=0;g_tx_head=g_tx_tail=0;CHECK(!MotorCAN_EnableMotors(ids,4,false));CHECK(g_tx_queue[0].data[3]==1);
 }
 /* 驾驶启动整批12条：零速度 -> FA使能 -> F1目标；任一非法/空间不足整批拒绝。 */
 {MotorCAN_SpeedTarget_t t[4];uint8_t ids[4]={1,2,3,4};unsigned i;
  for(i=0;i<4;i++){t[i].address=(uint8_t)(i+1);t[i].direction=i>1;t[i].acceleration=100;t[i].rpm=10;}
  g_tx_count=g_tx_head=g_tx_tail=0;
  CHECK(!MotorCAN_StartSpeedTargets(t,4));CHECK(g_tx_count==12);
  for(i=0;i<4;i++){
   CHECK(g_tx_queue[i].data[2]==0xf1&&g_tx_queue[i].data[5]==0&&g_tx_queue[i].data[6]==0&&g_tx_queue[i].data[7]==0&&g_tx_queue[i].data[8]==0);
   CHECK(g_tx_queue[4+i].data[2]==0xfa&&g_tx_queue[4+i].data[3]==0);
   CHECK(g_tx_queue[8+i].data[2]==0xf1&&g_tx_queue[8+i].data[5]==0x41&&g_tx_queue[8+i].data[6]==0x20);
  }
  CHECK(!MotorCAN_DisableNow(ids,4,true));CHECK(g_tx_count==4);
  for(i=0;i<4;i++)CHECK(g_tx_queue[i].length==6&&g_tx_queue[i].data[1]==i+1&&g_tx_queue[i].data[2]==0xfa&&g_tx_queue[i].data[3]==1&&g_tx_queue[i].data[4]==(uint8_t)(0xc5+i+1+0xfa+1));
  g_tx_count=g_tx_head=g_tx_tail=0;t[3].rpm=-1;CHECK(MotorCAN_StartSpeedTargets(t,4)==MOTOR_CAN_INVALID_ARGUMENT&&g_tx_count==0);t[3].rpm=10;
  g_tx_count=21;CHECK(MotorCAN_StartSpeedTargets(t,4)==MOTOR_CAN_QUEUE_FULL&&g_tx_count==21);g_tx_count=0;
  {uint8_t b[2][64]={{0}},n[2]={5,65};CHECK(MotorCAN_QueueBatch(b,n,2)==MOTOR_CAN_INVALID_ARGUMENT&&g_tx_count==0);}
 }
 /* 满队列诊断读让路：环绕压缩、参数写保序、已开始长命令保留。 */
 {unsigned i;MotorCAN_SpeedTarget_t t[4];
  g_tx_count=32;g_tx_tail=27;g_tx_head=27;
  for(i=0;i<32;i++) {
   MotorTxCommand_t *x=&g_tx_queue[(27+i)%32];memset(x,0,sizeof(*x));x->length=5;x->data[0]=0xc5;x->data[1]=(uint8_t)i;x->data[2]=0x20;
   if(i%8==0){x->length=6;x->data[2]=0xfa;}
  }
  CHECK(MotorCAN_YieldQueries()==28);CHECK(g_tx_count==4);CHECK(g_diag.tx_queries_yielded==28);
  for(i=0;i<4;i++){CHECK(g_tx_queue[(g_tx_tail+i)%32].data[1]==i*8);t[i].address=(uint8_t)(i+1);t[i].direction=0;t[i].acceleration=100;t[i].rpm=10;}
  CHECK(!MotorCAN_StartSpeedTargets(t,4));CHECK(g_tx_count==16);
  CHECK(g_tx_queue[(g_tx_tail+4)%32].data[2]==0xf1);CHECK(g_tx_queue[(g_tx_tail+8)%32].data[2]==0xfa);
  g_tx_count=2;g_tx_tail=31;g_tx_head=1;memset(&g_tx_queue[31],0,sizeof(g_tx_queue[31]));memset(&g_tx_queue[0],0,sizeof(g_tx_queue[0]));
  g_tx_queue[31].length=11;g_tx_queue[31].offset=8;g_tx_queue[31].data[2]=0xf1;
  g_tx_queue[0].length=5;g_tx_queue[0].data[0]=0xc5;g_tx_queue[0].data[2]=0x31;
  CHECK(MotorCAN_YieldQueries()==31);CHECK(g_tx_count==1&&g_tx_queue[31].offset==8&&g_tx_head==0);
 }
 /* 完整帧完成后1999us不可发新命令；2000us可发；长帧尾片不等待。 */
 {unsigned before;clock_step=0;test_us=1000000;g_tx_count=g_tx_head=g_tx_tail=0;
  g_tx_frame_in_flight=g_tx_finishes_command=g_command_gap_valid=0;immediate=0;
  CHECK(!MotorCAN_QueueRawCommand(a,5));CHECK(!MotorCAN_QueueRawCommand(b,5));
  before=submitted;MotorCAN_TryTransmit();CHECK(submitted==before+1);
  HAL_CAN_TxMailbox0CompleteCallback(&handle);CHECK(g_command_complete_us==test_us);
  test_us+=1999;MotorCAN_TryTransmit();CHECK(submitted==before+1);
  test_us++;MotorCAN_TryTransmit();CHECK(submitted==before+2);HAL_CAN_TxMailbox0CompleteCallback(&handle);
  {uint8_t longcmd[11]={0xc5,1,0xf1,0,100,0x41,0x20,0,0,0x7c,0x5c};
   CHECK(!MotorCAN_QueueRawCommand(longcmd,11));test_us+=2000;before=submitted;
   MotorCAN_TryTransmit();CHECK(submitted==before+1);HAL_CAN_TxMailbox0CompleteCallback(&handle);
   MotorCAN_TryTransmit();CHECK(submitted==before+2);CHECK(g_tx_finishes_command==1);
   HAL_CAN_TxMailbox0CompleteCallback(&handle);
  }
  /* HAL100ms下丢掉过期/未来的旧FIFO，仅返回本时钟域近期分片。 */
  g_app_rx_tail=0;g_app_rx_head=2;g_app_rx_queue[0].received_ms=(uint32_t)(100u-251u);
  g_app_rx_queue[1].received_ms=100;g_app_rx_queue[1].data[0]=0xc5;
  {MotorCAN_RxFrame_t f;CHECK(MotorCAN_PopRxFrame(&f));CHECK(f.received_ms==100&&g_app_rx_tail==2);CHECK(!MotorCAN_PopRxFrame(&f));}
 }
 /* 里程查询带独立标签；取消它不误删STOP/配置，更不改既有2ms调度。 */
 {g_tx_count=g_tx_head=g_tx_tail=0;g_tx_frame_in_flight=g_command_gap_valid=0;
  CHECK(MotorCAN_QueueOdometry(0,1)==MOTOR_CAN_INVALID_ARGUMENT);
  CHECK(MotorCAN_QueueOdometry(1,0)==MOTOR_CAN_INVALID_ARGUMENT);
  CHECK(MotorCAN_QueueOdometry(5,1)==MOTOR_CAN_INVALID_ARGUMENT);
  CHECK(MotorCAN_QueueOdometry(1,123)==MOTOR_CAN_OK);
  CHECK(g_tx_queue[0].odometry_serial==123&&g_tx_queue[0].length==5&&g_tx_queue[0].data[2]==0x29);
  CHECK(!MotorCAN_QueueRawCommand(a,5));CHECK(g_tx_queue[1].odometry_serial==0);
  MotorCAN_CancelOdometry();CHECK(g_tx_count==1&&g_tx_queue[g_tx_tail].data[2]==0xFC);
  MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;
  CHECK(!MotorCAN_QueueOdometry(4,456));MotorCAN_TryTransmit();CHECK(g_tx_count==0&&g_tx_frame_in_flight);
  MotorCAN_CancelOdometry();CHECK(g_tx_frame_in_flight);HAL_CAN_TxMailbox0CompleteCallback(&handle);
 }
 /* 按手册模拟不回响电机：旧版裸读在NORMAL收不到转速，新版三帧读后恢复。 */
 {unsigned i,before;uint8_t id=1;
  g_tx_count=g_tx_head=g_tx_tail=0;g_tx_frame_in_flight=g_command_gap_valid=0;
  echo_debug=0;echo_model=1;memset(driver_echo,0,sizeof(driver_echo));read_replies=motion_commands=0;immediate=0;clock_step=0;test_us+=100000;
  CHECK(!MotorCAN_QueueOdometry(1,800));
  for(i=0;i<3;i++){MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;}
  CHECK(read_replies==1);CHECK(driver_echo[1]==0&&motion_commands==0&&g_tx_count==0);
#ifdef MOTOR_ODOMETRY_ECHO_TRANSACTION
  CHECK(g_odometry_echo_restore==0);
  /* DEBUG不关原有回响、不额外插配置。 */
  echo_debug=1;driver_echo[1]=1;before=read_replies;
  CHECK(!MotorCAN_QueueOdometry(1,801));CHECK(g_tx_count==1);
  MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;
  CHECK(read_replies==before+1&&driver_echo[1]&&g_odometry_echo_restore==0);
  echo_debug=0;
  /* 三槽原子预留，空间不足不遗留孤立的开回响。 */
  g_tx_count=30;g_tx_head=30;g_tx_tail=0;
  CHECK(MotorCAN_QueueOdometry(1,802)==MOTOR_CAN_QUEUE_FULL&&g_tx_count==30);
  g_tx_count=g_tx_head=g_tx_tail=0;
  CHECK(!MotorCAN_QueueOdometry(1,803));MotorCAN_CancelOdometry();
  CHECK(g_tx_count==2&&g_tx_queue[0].data[2]==0x6f&&g_tx_queue[1].data[3]==1);
  before=read_replies;
  for(i=0;i<2;i++){MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;}
  CHECK(read_replies==before&&driver_echo[1]==0&&g_odometry_echo_restore==0);
  /* 已经发出开启，STOP清旧查询后仍在停车之后保留关闭收尾。 */
  CHECK(!MotorCAN_QueueOdometry(1,804));MotorCAN_TryTransmit();CHECK(g_odometry_echo_restore==1&&driver_echo[1]);
  CHECK(!MotorCAN_StopNow(&id,1,true));CHECK(g_tx_count==2&&g_tx_queue[0].data[2]==0xfc&&g_tx_queue[1].data[2]==0x6f&&g_tx_queue[1].data[3]==1);
  HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;
  for(i=0;i<2;i++){MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;}
  CHECK(!driver_echo[1]&&!g_odometry_echo_restore&&read_replies==before);
  /* 关闭帧中止时不能冒称恢复；空闲补收尾，不重发运动/读取。 */
  CHECK(!MotorCAN_QueueOdometry(1,805));
  for(i=0;i<2;i++){MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;}
  MotorCAN_TryTransmit();driver_echo[1]=1;HAL_CAN_TxMailbox0AbortCallback(&handle);
  CHECK(g_odometry_echo_restore==1&&g_tx_count==0);before=read_replies;
  MotorCAN_Process();CHECK(g_tx_frame_in_flight&&g_tx_count==0);
  HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;
  CHECK(!driver_echo[1]&&!g_odometry_echo_restore&&read_replies==before);
  /* 显式DEBUG回响策略可接管收尾，避免旧NORMAL收尾反盖新模式。 */
  g_odometry_echo_restore=1;echo_debug=1;CHECK(!MotorCAN_SetCommandEcho(&id,1,true));
  MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;
  CHECK(driver_echo[1]&&!g_odometry_echo_restore);before=submitted;MotorCAN_Process();CHECK(submitted==before);
  /* HAL拒绝开启不改变已确认/待恢复状态，仍保留完整三帧供取消。 */
  echo_debug=0;CHECK(!MotorCAN_QueueOdometry(1,806));fail_submit=1;MotorCAN_TryTransmit();
  CHECK(!g_odometry_echo_restore&&g_tx_count==3&&!g_tx_frame_in_flight);fail_submit=0;MotorCAN_CancelOdometry();
  for(i=0;i<2;i++){MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;}
  CHECK(!driver_echo[1]&&!g_odometry_echo_restore&&!motion_commands);
#endif
 }
 return 0;
}
HAL_StatusTypeDef HAL_CAN_ActivateNotification(CAN_HandleTypeDef *h,uint32_t n){(void)h;(void)n;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ConfigFilter(CAN_HandleTypeDef *h,const CAN_FilterTypeDef *f){(void)h;(void)f;return HAL_OK;}
uint32_t HAL_CAN_GetError(const CAN_HandleTypeDef *h){(void)h;return 0;}
uint32_t HAL_CAN_GetRxFifoFillLevel(const CAN_HandleTypeDef *h,uint32_t f){(void)h;(void)f;return 0;}
HAL_StatusTypeDef HAL_CAN_GetRxMessage(CAN_HandleTypeDef *h,uint32_t f,CAN_RxHeaderTypeDef *header,uint8_t p[]){(void)h;(void)f;(void)header;(void)p;return HAL_ERROR;}
HAL_CAN_StateTypeDef HAL_CAN_GetState(const CAN_HandleTypeDef *h){(void)h;return HAL_CAN_STATE_LISTENING;}
HAL_StatusTypeDef HAL_CAN_AbortTxRequest(CAN_HandleTypeDef *h,uint32_t m){(void)h;(void)m;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ResetError(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Start(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Stop(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
uint32_t HAL_GetTick(void){return 100;}
void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp){(void)id;(void)p;(void)n;(void)stamp;}
uint64_t VehicleTime_NowUs(void){test_us+=clock_step;return test_us;}
