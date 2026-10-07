#include "../../../103wit/Core/Src/pps_capture.c"
#include "../TimeSync/pps_core.c"
volatile unsigned tests_run;
TIM_HandleTypeDef htim1;
uint32_t SystemCoreClock=72000000;
static unsigned errors;
void Error_Handler(void){errors++;}
void HAL_GPIO_Init(GPIO_TypeDef *port,GPIO_InitTypeDef *gpio){if(port!=GPIOA || gpio->Pin!=GPIO_PIN_8 || gpio->Mode!=GPIO_MODE_INPUT || gpio->Pull!=GPIO_PULLDOWN)errors++;}
uint32_t HAL_GetTick(void){return 0;}
HAL_StatusTypeDef HAL_TIM_IC_Start_IT(TIM_HandleTypeDef *h,uint32_t c){return HAL_OK;}
#define CHECK(x) do {tests_run++;if(!(x))return __LINE__;}while(0)
int main(void) {
    PpsCaptureSnapshot s;unsigned i;uint64_t now;
    DWT->CYCCNT=0;PpsCapture_Init();
    for(i=1;i<=200;i++) {
        TIM1->CNT=(uint16_t)(i*10000);DWT->CYCCNT=i*720000;
        now=PpsCapture_NowUs();CHECK(now==i*10000);
        if(i==100 || i==200) {
            TIM1->CCR1=(uint16_t)(i*10000-50);TIM1->SR=TIM_SR_CC1IF|TIM_SR_UIF;
            PpsCapture_Irq();PpsCapture_Get(&s);
            CHECK(s.valid);CHECK(s.edge_us==i*10000-50);CHECK(s.sequence==i/100);
        }
    }
    TIM1->CNT=(uint16_t)2300000;DWT->CYCCNT=2300000*72;
    TIM1->CCR1=(uint16_t)2299900;TIM1->SR=TIM_SR_CC1IF|TIM_SR_UIF;
    PpsCapture_Irq();PpsCapture_Get(&s);
    CHECK(s.now_us==2300000);CHECK(!s.valid);CHECK(s.errors==1); /* capture ambiguous after long IRQ mask */
    TIM1->CNT=(uint16_t)2310000;DWT->CYCCNT=2310000*72;
    TIM1->CCR1=(uint16_t)2309900;TIM1->SR=TIM_SR_CC1IF|TIM_SR_CC1OF;
    PpsCapture_Irq();PpsCapture_Get(&s);CHECK(!s.valid);CHECK(s.errors==2);
    /* DWT wrap with a concurrently wrapping TIM1; source time stays continuous. */
    last_cycles=0xfffffff0u;last_count=65530;clock_us=5000000;
    DWT->CYCCNT=0x2c0u;TIM1->CNT=4;TIM1->SR=0;
    CHECK(PpsCapture_NowUs()==5000010);
    TIM1->SR=TIM_SR_CC1IF;TIM1->CCR1=65534;
    PpsCapture_Irq();PpsCapture_Get(&s);CHECK(s.valid);CHECK(s.edge_us==5000004);
    /* A foreground clock read before the delayed IRQ must retain ambiguity. */
    TIM1->CNT=(uint16_t)(4+200000);DWT->CYCCNT+=200000*72;
    TIM1->SR=TIM_SR_CC1IF;TIM1->CCR1=(uint16_t)(TIM1->CNT-30);
    (void)PpsCapture_NowUs();CHECK(capture_ambiguous);
    PpsCapture_Irq();PpsCapture_Get(&s);CHECK(!s.valid);
    CHECK(errors==0);return 0;
}
