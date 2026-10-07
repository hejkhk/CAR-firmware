#include "main.h"
#include "pps_capture.h"
#include "pps_core.h"
#include <string.h>
extern TIM_HandleTypeDef htim1;
static uint64_t clock_us;
static uint32_t last_cycles;
static uint16_t last_count;
static uint8_t capture_ambiguous;
static PpsCaptureSnapshot snapshot;
/* TIM1 and DWT derive from the same 72 MHz source. The DWT only resolves
   wrap count; the low microsecond bits and capture edge both come from TIM1. */
/* TIM1 为 16 位微秒计数器；DWT 辅助判定经过的回绕次数，低位仍取自 TIM1。 */
static uint32_t advance(uint16_t *count) {
    uint32_t cycles=DWT->CYCCNT, elapsed=cycles-last_cycles;
    *count=(uint16_t)TIM1->CNT;
    if(elapsed/(SystemCoreClock/1000000u)>=65536u && (TIM1->SR&TIM_SR_CC1IF))
        capture_ambiguous=1u;
    clock_us+=PpsClock_Delta(last_count,*count,elapsed,SystemCoreClock/1000000u);
    last_count=*count;last_cycles=cycles;return elapsed;
}
void PpsCapture_Init(void) {
    GPIO_InitTypeDef gpio={0};
    uint32_t key=__get_PRIMASK();__disable_irq();
    /* CubeMX emits floating AF input on F1. Bias the input here so an absent
       sync cable cannot create a high-priority capture interrupt storm. */
    /* PPS 线未连接时给输入确定的低电平，减少悬空噪声导致的捕获中断。 */
    gpio.Pin=GPIO_PIN_8;gpio.Mode=GPIO_MODE_INPUT;gpio.Pull=GPIO_PULLDOWN;
    HAL_GPIO_Init(GPIOA,&gpio);
    memset(&snapshot,0,sizeof(snapshot));capture_ambiguous=0;clock_us=(uint64_t)HAL_GetTick()*1000u;
    TIM1->CNT=0;TIM1->SR=0;last_count=0;last_cycles=DWT->CYCCNT;
    if(HAL_TIM_IC_Start_IT(&htim1,TIM_CHANNEL_1)!=HAL_OK)Error_Handler();
    __HAL_TIM_ENABLE_IT(&htim1,TIM_IT_UPDATE);
    if(!key)__enable_irq();
}
uint64_t PpsCapture_NowUs(void) {
    uint32_t key=__get_PRIMASK();uint16_t count;uint64_t now;
    __disable_irq();(void)advance(&count);now=clock_us;if(!key)__enable_irq();return now;
}
void PpsCapture_Irq(void) {
    uint32_t key=__get_PRIMASK(),flags,elapsed;uint16_t capture,count;uint64_t edge;
    __disable_irq();
    flags=TIM1->SR;capture=0;
    if(flags&TIM_SR_CC1IF)capture=(uint16_t)TIM1->CCR1;
    flags|=TIM1->SR&TIM_SR_CC1OF;
    /* Clear only observed update/overcapture bits. Reading SR then CCR1
       clears CC1IF; a later edge must remain pending. */
    /* 只清本次已观察到的更新/过捕获标志，保留读取期间新到的边沿事件。 */
    TIM1->SR=~(flags&(TIM_SR_UIF|TIM_SR_CC1OF));
    elapsed=advance(&count);
    if(flags&TIM_SR_CC1IF) {
        snapshot.sequence++;
        /* 捕获延迟跨过一个 16 位周期或发生过捕获时，标为无效而不猜测边沿所属周期。 */
        if(PpsCapture_Extend(clock_us,count,capture,
           capture_ambiguous || (flags&TIM_SR_CC1OF)!=0u || elapsed/(SystemCoreClock/1000000u)>=65536u,&edge)) {
            snapshot.edge_us=edge;snapshot.valid=1;
        } else {snapshot.valid=0;snapshot.errors++;}
        capture_ambiguous=0;
    }
    if(!key)__enable_irq();
}
/* 原子复制同一时基下的边沿和当前时刻；valid 不代表接收端的 PPS 同步模型已锁定。 */
void PpsCapture_Get(PpsCaptureSnapshot *s) {
    uint32_t key=__get_PRIMASK();uint16_t count;
    __disable_irq();(void)advance(&count);*s=snapshot;s->now_us=clock_us;
    if(!key)__enable_irq();
}
