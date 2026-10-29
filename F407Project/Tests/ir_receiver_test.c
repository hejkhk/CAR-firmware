#include "ir_remote.c"
#include "ir_receiver.c"
volatile unsigned tests_run;
static uint64_t now;
static unsigned priority_calls,enable_calls,gpio_calls;
static GPIO_InitTypeDef configured;static GPIO_TypeDef *configured_port;
#define CHECK(x) do{tests_run++;if(!(x))return __LINE__;}while(0)
uint64_t VehicleTime_NowUs(void){return now;}
void HAL_GPIO_Init(GPIO_TypeDef *port,GPIO_InitTypeDef *gpio){configured_port=port;configured=*gpio;gpio_calls++;}
void HAL_NVIC_SetPriority(IRQn_Type irq,uint32_t preempt,uint32_t sub){if(irq==EXTI0_IRQn&&preempt==4&&sub==0)priority_calls++;}
void HAL_NVIC_EnableIRQ(IRQn_Type irq){if(irq==EXTI0_IRQn)enable_calls++;}
static void edge(uint32_t dt,uint8_t high){now+=dt;GPIOB->IDR=high;EXTI->PR=1;EXTI0_IRQHandler();}
static void frame(uint32_t code,uint32_t gap){
 unsigned i;edge(gap,0);edge(9000,1);edge(4500,0);
 for(i=0;i<32;i++){edge(560,1);edge((code&(0x80000000u>>i))?1690:560,0);}
 edge(560,1);
}
int main(void){
 IrEvent e;IrDecoder d;
 IrReceiver_Init();CHECK(gpio_calls==1&&configured_port==GPIOB);
 CHECK(configured.Pin==GPIO_PIN_0&&configured.Pull==GPIO_PULLUP);
 CHECK(configured.Mode==GPIO_MODE_IT_RISING_FALLING&&priority_calls==1&&enable_calls==1);
 CHECK((RCC->AHB1ENR&RCC_AHB1ENR_GPIOBEN)!=0);
 CHECK(!IrReceiver_Take(&e));
 frame(0x00FF629D,300000);CHECK(IrReceiver_Take(&e)&&e.key==IR_FORWARD&&e.at_us==(uint32_t)now);
 IrReceiver_Snapshot(&d);CHECK(d.frames==1&&d.last_code==0x00FF629D);
 frame(0x00FFA857,40000);IrReceiver_Cancel();CHECK(!IrReceiver_Take(&e));
 frame(0x00FF629D,40000);CHECK(!IrReceiver_Take(&e));
 frame(0x00FF629D,300000);CHECK(IrReceiver_Take(&e));
 frame(0x00FF02FD,40000);CHECK(IrReceiver_Take(&e)&&e.key==IR_STOP);
 IrReceiver_Snapshot(&d);CHECK(d.blocked&&!d.pending_valid&&!d.stop_pending);
 EXTI->PR=2;now+=500000;GPIOB->IDR=0;EXTI0_IRQHandler();
 IrReceiver_Snapshot(&d);CHECK(d.blocked); /* other EXTI lines cannot feed decoder */
 return 0;
}
