#include "vehicle_time.h"
#include "main.h"
extern TIM_HandleTypeDef htim5;
/* 全链路主时钟：TIM5 按 1 MHz 计数，溢出高位把 32 位计数扩展为 64 位微秒。
 * 这是启动后的单调时间，不是 PC 的墙上时间，也不是 UTC。 */
static volatile uint32_t high_word;
void VehicleTime_Init(void) {
 high_word=0; __HAL_TIM_SET_COUNTER(&htim5,0);
 __HAL_TIM_CLEAR_FLAG(&htim5,TIM_FLAG_UPDATE);
 if(HAL_TIM_Base_Start_IT(&htim5)!=HAL_OK) Error_Handler();
}
void VehicleTime_Overflow(void) { high_word++; }
uint64_t VehicleTime_NowUs(void) {
 /* 高低位必须在同一临界区读取；退出时恢复原中断状态，避免误打开调用者屏蔽的中断。 */
 uint32_t key=__get_PRIMASK(),hi,lo;
 __disable_irq(); hi=high_word; lo=TIM5->CNT;
 /* Overflow may be pending while IRQs are masked. Never clear UIF here:
    the ISR must account for it exactly once. Re-read CNT after seeing UIF. */
 /* UIF 表示已回绕但中断尚未记账：本次读数先补高位，标志仍由 ISR 处理一次。 */
 if(TIM5->SR&TIM_SR_UIF) { hi++; lo=TIM5->CNT; }
 if(!key) __enable_irq();
 return ((uint64_t)hi<<32)|lo;
}
