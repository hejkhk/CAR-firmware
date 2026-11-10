#include "main.h"
#include "ota_health.h"
#include "../../../F407Project/Bootloader/boot_port.h"
static B_Context boot;
static uint32_t start,loops;
static uint8_t ready,confirmed;
void OtaHealth_Init(void){start=HAL_GetTick();ready=(uint8_t)(B_PortInit()&&B_Load(&boot,&B_LAYOUT)&&boot.valid);confirmed=ready&&boot.r.state==B_STABLE;}
void OtaHealth_Poll(void){
 loops++;
 if(ready&&!confirmed&&HAL_GetTick()-start>=5000&&HAL_GetTick()-start<10000&&loops>=1000)confirmed=(uint8_t)B_Confirm(&boot);
 /* A trial must either confirm or reset; never feed a failed trial forever. */
 if(confirmed||HAL_GetTick()-start<10000)B_FeedWatchdog();
}
