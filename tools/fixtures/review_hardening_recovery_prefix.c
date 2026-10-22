#include <stdint.h>
volatile unsigned tests_run,failure_line;
#define CHECK(x) do{tests_run++;if(!(x)){failure_line=__LINE__;return 1;}}while(0)
#define IMU_IO_ERROR 3
#define IMU_IO_IDLE 0
#define IMU_MAX_CATCHUP_STEPS 12
#define I2C_STARTUP_RETRY_MS 10
#define I2C_RETRY_DELAY_MS 1
static uint32_t test_ms=1000,recoveries;
static uint32_t SystemCoreClock=72000000;
static struct {uint32_t CYCCNT;} cycles;
#define DWT (&cycles)
static struct {uint8_t valid,i2c_fault;uint32_t read_fail_count;} g_status;
static uint8_t g_io_state,g_startup_acquiring,g_retry_pending,g_i2c_recovery_seen;
static uint32_t g_i2c_recovery_ms,g_gap_prediction_steps,g_pending_missed,g_next_sample_cycles;
static uint32_t HAL_GetTick(void){return test_ms;}
static void recoverI2cBus(void){recoveries++;}
