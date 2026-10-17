#include "motor_can.h"
#include "C:/Users/Administrator/Desktop/407/F407Project/Core/Src/motor_can.c"
static CAN_TypeDef instance;
static CAN_HandleTypeDef handle;
volatile unsigned submitted,first_in_flight,second_in_flight,remaining,completed;
HAL_StatusTypeDef HAL_CAN_AddTxMessage(CAN_HandleTypeDef *h,const CAN_TxHeaderTypeDef *header,const uint8_t data[],uint32_t *mailbox){(void)header;(void)data;*mailbox=0;submitted++;if(submitted==1)HAL_CAN_TxMailbox0CompleteCallback(h);return HAL_OK;}
uint32_t HAL_CAN_GetTxMailboxesFreeLevel(const CAN_HandleTypeDef *h){(void)h;return 3;}
int main(void){uint8_t a[5]={0xc5,1,0xfc,0xc2,0x5c},b[5]={0xc5,2,0xfc,0xc3,0x5c};
 handle.Instance=&instance;g_can=&handle;g_diag.initialized=1;
 if(MotorCAN_QueueRawCommand(a,5)||MotorCAN_QueueRawCommand(b,5))return 2;
 MotorCAN_TryTransmit();first_in_flight=g_tx_frame_in_flight;MotorCAN_TryTransmit();second_in_flight=g_tx_frame_in_flight;remaining=g_tx_count;completed=g_diag.tx_frames_completed;
 return !(submitted==1&&first_in_flight==1&&second_in_flight==1&&remaining==1&&completed==1);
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
