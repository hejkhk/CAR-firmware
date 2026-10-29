#include "ir_remote.h"
#include "main.h"
#include "vehicle_time.h"
static IrDecoder decoder;
void IrReceiver_Init(void){
 GPIO_InitTypeDef gpio={0};
 IrDecoder_Init(&decoder);__HAL_RCC_GPIOB_CLK_ENABLE();
 gpio.Pin=GPIO_PIN_0;gpio.Mode=GPIO_MODE_IT_RISING_FALLING;
 gpio.Pull=GPIO_PULLUP;HAL_GPIO_Init(GPIOB,&gpio);
 __HAL_GPIO_EXTI_CLEAR_IT(GPIO_PIN_0);
 HAL_NVIC_SetPriority(EXTI0_IRQn,4,0);HAL_NVIC_EnableIRQ(EXTI0_IRQn);
}
/* Fixed EXTI line belongs exclusively to PB0. IRQ does O(1) decode only. */
void EXTI0_IRQHandler(void){
 if(__HAL_GPIO_EXTI_GET_IT(GPIO_PIN_0)!=RESET){
  __HAL_GPIO_EXTI_CLEAR_IT(GPIO_PIN_0);
  IrDecoder_Edge(&decoder,(uint32_t)VehicleTime_NowUs(),
                 (uint8_t)((GPIOB->IDR&GPIO_PIN_0)!=0u));
 }
}
void IrReceiver_Cancel(void){
 uint32_t key=__get_PRIMASK();__disable_irq();
 IrDecoder_Cancel(&decoder,(uint32_t)VehicleTime_NowUs());__set_PRIMASK(key);
}
uint8_t IrReceiver_Take(IrEvent *e){
 uint8_t ok;uint32_t key=__get_PRIMASK();__disable_irq();
 ok=IrDecoder_Take(&decoder,e);__set_PRIMASK(key);return ok;
}
void IrReceiver_Snapshot(IrDecoder *out){
 uint32_t key=__get_PRIMASK();__disable_irq();*out=decoder;__set_PRIMASK(key);
}
