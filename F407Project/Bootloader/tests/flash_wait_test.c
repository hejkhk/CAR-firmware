#include <stdint.h>
#define BOOT_F407
#define BOOT_APPLICATION
#include "../boot_port.c"
uint32_t SystemCoreClock=168000000u;
volatile uint32_t test_mode;
int main(void) {
 uint32_t word=0x12345678u;
 begin_timing(SystemCoreClock);
 if(test_mode==1) return B_Erase(0x08040000u,0x20000u);
 if(test_mode==2) return B_Write(0x08008000u,&word,4);
 return flash_wait();
}
