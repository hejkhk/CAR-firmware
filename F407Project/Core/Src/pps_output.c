#include "main.h"
#include "vehicle_time.h"
#include "pps_output.h"
#include <string.h>
extern TIM_HandleTypeDef htim5;
static PpsOutputSnapshot snapshot;
/* next_edge 是硬件比较边沿在 F407 主时钟中的计划时刻，而不是 ISR 进入时刻。 */
static uint64_t next_edge;
static uint8_t high;
static void force_low(void) {
    TIM5->CCMR1=(TIM5->CCMR1&~TIM_CCMR1_OC2M)|TIM_OCMODE_FORCED_INACTIVE<<8;
    TIM5->CCMR1=(TIM5->CCMR1&~TIM_CCMR1_OC2M)|TIM_OCMODE_TOGGLE<<8;
    high=0;
}
void PpsOutput_Init(void) {
    uint64_t now=VehicleTime_NowUs();
    memset(&snapshot,0,sizeof(snapshot));force_low();
    /* 留出比较寄存器装载余量，首个有效上升沿对齐到后续整秒。 */
    next_edge=((now+20000u)/1000000u+1u)*1000000u;
    TIM5->CCR2=(uint32_t)next_edge;
    __HAL_TIM_CLEAR_FLAG(&htim5,TIM_FLAG_CC2);
    if(HAL_TIM_OC_Start_IT(&htim5,TIM_CHANNEL_2)!=HAL_OK)Error_Handler();
}
void PpsOutput_CompareIrq(void) {
    uint64_t now=VehicleTime_NowUs();
    /* CCR match drives the physical edge, not entry into this ISR. If we
       missed the next deadline, drop the sample and restart at a future second. */
    /* 调度迟到达到 5 ms 时废弃本次脉冲身份并重新起步，避免节点继续配对错误边沿。 */
    if(now<next_edge || now-next_edge>=5000u) {
        snapshot.faults++;snapshot.valid=0;force_low();
        next_edge=((now+20000u)/1000000u+1u)*1000000u;
    } else {
        /* 每秒一个上升沿；10 ms 后拉低，再等待 990 ms。只有上升沿递增同步序号。 */
        high^=1u;
        if(high) {snapshot.edge_us=next_edge;snapshot.sequence++;snapshot.valid=1;next_edge+=10000u;}
        else next_edge+=990000u;
    }
    TIM5->CCR2=(uint32_t)next_edge;
}
void PpsOutput_Get(PpsOutputSnapshot *s) {
    uint32_t key=__get_PRIMASK();__disable_irq();*s=snapshot;if(!key)__enable_irq();
}
