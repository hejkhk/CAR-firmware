#include "arm_node.c"
#include "arm_motor.c"
#include "vehicle_wire.c"
CAN_HandleTypeDef hcan;UART_HandleTypeDef huart1;TIM_HandleTypeDef htim2;
uint32_t SystemCoreClock=72000000;
volatile uint32_t tests_run,failures;
static uint64_t simulated=1000000;
static unsigned transmitted,stop_count,motion_count;
uint64_t PpsCapture_NowUs(void){return simulated;}
void PpsCapture_Init(void){}
void PpsCapture_Get(PpsCaptureSnapshot *p){memset(p,0,sizeof(*p));p->now_us=simulated;p->edge_us=simulated-50000;p->sequence=4;p->valid=1;}
void OtaHealth_Init(void){}
void OtaHealth_Poll(void){}
void Error_Handler(void){failures++;}
void HAL_PWR_EnableBkUpAccess(void){}
GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *g,uint16_t p){return GPIO_PIN_SET;}
HAL_StatusTypeDef HAL_CAN_AbortTxRequest(CAN_HandleTypeDef *h,uint32_t m){return HAL_OK;}
uint32_t HAL_CAN_GetTxMailboxesFreeLevel(const CAN_HandleTypeDef *h){return 3;}
HAL_StatusTypeDef HAL_CAN_AddTxMessage(CAN_HandleTypeDef *h,const CAN_TxHeaderTypeDef *t,const uint8_t p[],uint32_t *mb){transmitted++;if(p[2]==0xFC)stop_count++;if(p[2]>=0xE0&&p[2]!=0xFC)motion_count++;return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ConfigFilter(CAN_HandleTypeDef *h,const CAN_FilterTypeDef *f){return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_Start(CAN_HandleTypeDef *h){return HAL_OK;}
HAL_StatusTypeDef HAL_CAN_ActivateNotification(CAN_HandleTypeDef *h,uint32_t n){return HAL_OK;}
uint32_t HAL_CAN_GetRxFifoFillLevel(const CAN_HandleTypeDef *h,uint32_t f){return 0;}
HAL_StatusTypeDef HAL_CAN_GetRxMessage(CAN_HandleTypeDef *h,uint32_t f,CAN_RxHeaderTypeDef *r,uint8_t p[]){return HAL_ERROR;}
HAL_StatusTypeDef HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,const uint8_t *p,uint16_t n){return HAL_OK;}
HAL_StatusTypeDef HAL_UARTEx_ReceiveToIdle_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n){return HAL_OK;}
HAL_StatusTypeDef HAL_UART_Abort(UART_HandleTypeDef *h){return HAL_OK;}
HAL_UART_RxEventTypeTypeDef HAL_UARTEx_GetRxEventType(UART_HandleTypeDef *h){return HAL_UART_RXEVENT_HT;}
HAL_StatusTypeDef HAL_TIM_Base_Start_IT(TIM_HandleTypeDef *h){return HAL_OK;}
#define CHECK(x) do{tests_run++;if(!(x))failures++;}while(0)
static void req(uint8_t sub,uint16_t n){VW_Message m;memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=9;m.len=n;m.data[0]=sub;reply_len=0;request(&m,simulated);}
int main(void){
 unsigned i,j,offset;uint8_t raw[64],n;CanRx c;VW_Message m;uint32_t before;
 boot_id=42;memset(&c,0,sizeof(c));c.id=1;c.us=simulated;
 req(1,1);CHECK(reply_len==16&&VW_U64(reply+4)==42);
 req(3,1);CHECK(reply_len==70&&reply[19]==0x40&&reply[18]==0);
 req(4,1);CHECK(reply_len==36&&reply[34]==1&&VW_U64(reply+2)==42);
 req(5,1);CHECK(reply_len==33&&reply[32]==0);
 req(0x10,41);CHECK(reply[0]==2);req(0x11,2);CHECK(reply[0]==2);
 for(i=0;i<ARM_QUERY_COUNT;i++){
  n=ArmMotor_Command(raw,6,arm_queries[i]);CHECK(n==5&&ArmMotor_ReadOnly(raw,n));
  raw[3]^=1;CHECK(!ArmMotor_Valid(raw,n));raw[3]^=1;
  n=ArmMotor_Length(arm_queries[i]);CHECK(n>=6&&n<=64);
  memset(raw,0,n);raw[0]=0xC5;raw[1]=1;raw[2]=arm_queries[i];raw[3]=1;
  /* Embedded C5 is ordinary binary data, not a new frame start. */
  if(n>8)raw[5]=0xC5;for(j=0;j<n-2;j++)raw[n-2]=(uint8_t)(raw[n-2]+raw[j]);raw[n-1]=0x5C;
  CHECK(ArmMotor_Valid(raw,n));send_can(1,arm_queries[i],simulated);debug_mode=1;rh=rt=0;
  for(offset=0;offset<n;offset+=8){c.n=(uint8_t)(n-offset>8?8:n-offset);memcpy(c.p,raw+offset,c.n);can_receive(&c);}
  CHECK(!waiting&&rh==1&&records[0].n==32+n&&memcmp(records[0].p+32,raw,n)==0);
 }
 /* All motion/settings raw frames are denied, regardless of PC unlock. */
 for(i=0;i<256;i++){
  ArmMotor_Command(raw,1,(uint8_t)i);memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=2;m.len=8;m.data[0]=0x20;m.data[1]=1;m.data[2]=5;memcpy(m.data+3,raw,5);
  waiting=raw_wait=reply_len=0;before=transmitted;request(&m,simulated);
  if(!((i>=0x20&&i<=0x32)||i==0x94||i==0x96))CHECK(transmitted==before&&reply[0]!=0);
 }
 /* Queue pressure is bounded and counted. */
 rh=rt=0;telemetry_drops=0;ArmMotor_Command(raw,1,0x20);
 for(i=0;i<100;i++)record(raw,5,1,simulated);
 CHECK(telemetry_drops==89&&rh==11);
 /* DMA ring overflow requests recovery, never overwrites unread bytes. */
 uh=1023;ut=0;dp=0;uart_error=0;HAL_UARTEx_RxEventCallback(&huart1,1);CHECK(uart_error&&uh==1023);
 /* CAN incomplete reply times out and a pending raw request returns NOT_READY. */
 uh=ut=dp=0;uart_error=0;rh=rt=0;tx_busy=0;reply_len=0;waiting=raw_wait=1;raw_seq=7;deadline=simulated-1;last_host=last_loop=simulated;next_query=simulated+5000;
 ArmNode_Process();CHECK(!waiting&&!raw_wait&&timeouts>0);CHECK(tx[6]==7&&tx[7]==0x20);
 /* A raw read queued behind a background transaction survives its timeout. */
 waiting=1;raw_wait=0;reply_len=0;tx_busy=0;stop_node=7;stop_pending=0;
 ArmMotor_Command(raw,2,0x20);memset(&m,0,sizeof(m));m.cmd=0x50;m.seq=11;m.len=8;
 m.data[0]=0x20;m.data[1]=2;m.data[2]=5;memcpy(m.data+3,raw,5);
 request(&m,simulated);CHECK(raw_wait==2&&reply_len==0&&raw_node==2&&raw_fn==0x20);
 deadline=simulated-1;ArmNode_Process();CHECK(raw_wait==2&&!waiting);
 simulated+=6000;last_loop=simulated;ArmNode_Process();CHECK(raw_wait==1&&waiting&&expect_node==2&&expect_fn==0x20);
 n=ArmMotor_Length(0x20);memset(raw,0,n);raw[0]=0xC5;raw[1]=2;raw[2]=0x20;raw[3]=1;
 for(j=0;j<n-2;j++)raw[n-2]=(uint8_t)(raw[n-2]+raw[j]);raw[n-1]=0x5C;
 c.n=n;c.us=simulated;memcpy(c.p,raw,n);can_receive(&c);
 CHECK(!raw_wait&&!waiting&&reply_seq==11&&reply_len==n+4&&reply[2]==2);
 /* Host loss disables full scanning and schedules a stop once. */
 reply_len=0;last_host=simulated-350001;debug_mode=1;debug_until=simulated+1000000;host_lost=0;
 ArmNode_Process();CHECK(host_lost&&!debug_mode&&stop_node<=2);
 CHECK(motion_count==0);
 return (int)failures;
}
