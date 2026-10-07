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

volatile uint32_t observed[5];
int main(void) {
 CanRx c;unsigned i;
 memset(&c,0,sizeof(c));simulated=1000000;
 waiting=raw_wait=used=expected=reply_len=0;rh=rt=0;debug_mode=1;
 /* A queued complete response predates the NEW query by 1ms. */
 c.id=1;c.us=999000;c.n=8;c.p[0]=0xC5;c.p[1]=1;c.p[2]=0x20;c.p[3]=1;
 for(i=0;i<6;i++)c.p[6]=(uint8_t)(c.p[6]+c.p[i]);c.p[7]=0x5C;
 send_can(1,0x20,simulated);raw_wait=1;raw_seq=17;
 can_receive(&c);
 observed[0]=waiting;observed[1]=reply_len;observed[2]=reply_seq;observed[3]=rh;
 observed[4]=(uint32_t)VW_U64(records[0].p+8);
 CHECK(waiting&&reply_len==0&&rh==0);
 return failures;
}
