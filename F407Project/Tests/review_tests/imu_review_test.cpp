#include "imu_vqf.cpp"
volatile unsigned tests_run, failures;
static unsigned init_calls, deinit_calls;
static uint32_t ms;
static uint16_t test_gpio=GPIO_PIN_6|GPIO_PIN_7;
extern "C" {
I2C_HandleTypeDef hi2c1;
uint32_t SystemCoreClock=72000000;
uint32_t HAL_GetTick(void){return ms;}
void HAL_GPIO_Init(GPIO_TypeDef *p,GPIO_InitTypeDef *c){(void)p;(void)c;}
void HAL_GPIO_WritePin(GPIO_TypeDef *p,uint16_t pins,GPIO_PinState v){(void)p;if(v==GPIO_PIN_SET)test_gpio|=pins;else test_gpio&=(uint16_t)~pins;}
GPIO_PinState HAL_GPIO_ReadPin(GPIO_TypeDef *p,uint16_t pin){(void)p;return (test_gpio&pin)?GPIO_PIN_SET:GPIO_PIN_RESET;}
void HAL_NVIC_ClearPendingIRQ(IRQn_Type irq){(void)irq;}
uint64_t PpsCapture_NowUs(void){return (uint64_t)ms*1000;}
void PpsCapture_Init(void){}
HAL_StatusTypeDef HAL_I2C_DeInit(I2C_HandleTypeDef *h){deinit_calls++;return HAL_OK;}
HAL_StatusTypeDef HAL_I2C_Init(I2C_HandleTypeDef *h){init_calls++;return HAL_OK;}
HAL_StatusTypeDef HAL_I2C_Mem_Read_IT(I2C_HandleTypeDef *h,uint16_t a,uint16_t b,uint16_t c,uint8_t *p,uint16_t n){return HAL_OK;}
uint32_t HAL_I2C_GetError(I2C_HandleTypeDef *h){return 0;}
}
#define CHECK(x) do {tests_run++;if(!(x))failures++;}while(0)
int main(void){
 hi2c1.Instance=I2C1;g_status.enabled=1;g_status.valid=1;g_status.sample_count=42;
 g_startup_acquiring=0;g_io_state=IMU_IO_IN_FLIGHT;g_i2c_start_cycles=0;
 DWT->CYCCNT=72*9000;ImuVqf_Process();CHECK(g_io_state==IMU_IO_IN_FLIGHT);CHECK(!deinit_calls);
 DWT->CYCCNT=72*10000;ImuVqf_Process();CHECK(g_io_state!=IMU_IO_IN_FLIGHT);
 CHECK(deinit_calls==1);CHECK(init_calls==1);CHECK(!g_status.valid);CHECK(g_status.sample_count==42);
 /* A late callback for the abandoned transfer must not publish a sample. */
 HAL_I2C_MemRxCpltCallback(&hi2c1);CHECK(g_io_state!=IMU_IO_READY);
 /* Same timeout crossing the CYCCNT wrap, outside the100ms recovery throttle. */
 ms=100;
 g_status.enabled=1;g_io_state=IMU_IO_IN_FLIGHT;g_i2c_start_cycles=0xfffffff0u;DWT->CYCCNT=g_i2c_start_cycles+72*10000;
 ImuVqf_Process();CHECK(g_io_state!=IMU_IO_IN_FLIGHT);CHECK(deinit_calls==2);
 /* Completed read with excessive acquisition duration is not a fresh IMU observation. */
 g_status.valid=1;g_io_state=IMU_IO_READY;g_i2c_start_cycles=1000000;g_i2c_end_cycles=1000000+72*15000;
 DWT->CYCCNT=g_i2c_end_cycles;ImuVqf_Process();CHECK(!g_status.valid);CHECK(g_status.sample_count==42);
 return failures;
}
