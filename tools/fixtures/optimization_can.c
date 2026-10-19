#include "motor_can.h"
#include "@ROOT@/F407Project/Core/Src/motor_can.c"
static CAN_TypeDef instance;
static CAN_HandleTypeDef handle;
volatile unsigned submitted,tests_run;
static unsigned immediate,fail_submit,masked,published,no_mailbox;
#define CHECK(x) do { tests_run++; if(!(x)) return __LINE__; } while(0)
HAL_StatusTypeDef HAL_CAN_AddTxMessage(CAN_HandleTypeDef *h,const CAN_TxHeaderTypeDef *header,const uint8_t data[],uint32_t *mailbox){(void)header;(void)data;*mailbox=CAN_TX_MAILBOX0;submitted++;masked=__get_PRIMASK();published=g_tx_frame_in_flight;if(fail_submit)return HAL_ERROR;if(immediate)HAL_CAN_TxMailbox0CompleteCallback(h);return HAL_OK;}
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
 return 0;
}
HAL_StatusTypeDef HAL_CAN_ActivateNotification(CAN_HandleTypeDef *h,uint32_t n){(void)h;(void)n;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ConfigFilter(CAN_HandleTypeDef *h,const CAN_FilterTypeDef *f){(void)h;(void)f;return HAL_OK;}
uint32_t HAL_CAN_GetError(const CAN_HandleTypeDef *h){(void)h;return 0;}
uint32_t HAL_CAN_GetRxFifoFillLevel(const CAN_HandleTypeDef *h,uint32_t f){(void)h;(void)f;return 0;}
HAL_StatusTypeDef HAL_CAN_GetRxMessage(CAN_HandleTypeDef *h,uint32_t f,CAN_RxHeaderTypeDef *header,uint8_t p[]){(void)h;(void)f;(void)header;(void)p;return HAL_ERROR;}
HAL_CAN_StateTypeDef HAL_CAN_GetState(const CAN_HandleTypeDef *h){(void)h;return HAL_CAN_STATE_LISTENING;}
HAL_StatusTypeDef HAL_CAN_ResetError(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Start(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Stop(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}
uint32_t HAL_GetTick(void){return 100;}
void VehicleApp_CanRx(uint32_t id,const uint8_t *p,uint8_t n,uint64_t stamp){(void)id;(void)p;(void)n;(void)stamp;}
uint64_t VehicleTime_NowUs(void){return 100000;}
