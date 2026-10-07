#include "../Core/Src/pps_output.c"
volatile unsigned tests_run;
TIM_HandleTypeDef htim5;
static uint64_t sim_now;
static unsigned errors;
void Error_Handler(void){errors++;}
uint64_t VehicleTime_NowUs(void){return sim_now;}
HAL_StatusTypeDef HAL_TIM_OC_Start_IT(TIM_HandleTypeDef *h,uint32_t c){return HAL_OK;}
#define CHECK(x) do {tests_run++;if(!(x))return __LINE__;}while(0)
int main(void) {
    PpsOutputSnapshot s;unsigned i;
    sim_now=0;PpsOutput_Init();CHECK(TIM5->CCR2==1000000);
    for(i=1;i<=5000;i++) {
        sim_now=(uint64_t)i*1000000+30;PpsOutput_CompareIrq();PpsOutput_Get(&s);
        CHECK(s.valid && s.sequence==i);CHECK(s.edge_us==(uint64_t)i*1000000);
        CHECK(TIM5->CCR2==(uint32_t)((uint64_t)i*1000000+10000));
        sim_now=(uint64_t)i*1000000+10030;PpsOutput_CompareIrq();
        CHECK(TIM5->CCR2==(uint32_t)((uint64_t)(i+1)*1000000));
    } /* crosses the 32-bit counter wrap */
    sim_now=next_edge+5000;PpsOutput_CompareIrq();PpsOutput_Get(&s);
    CHECK(!s.valid);CHECK(s.faults==1);CHECK(!high);CHECK(next_edge>sim_now+20000);
    sim_now=next_edge+10;PpsOutput_CompareIrq();PpsOutput_Get(&s);CHECK(s.valid);
    sim_now=999999;PpsOutput_Init();CHECK(TIM5->CCR2==2000000); /* startup lead time */
    CHECK(errors==0);return 0;
}
