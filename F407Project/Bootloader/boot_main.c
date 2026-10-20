#include "boot_port.h"
#include <string.h>
#ifndef FACTORY_SIZE
#define FACTORY_SIZE 0
#define FACTORY_CRC 0
#define FACTORY_VERSION 0
#endif
static B_Context context;
static void watchdog_start(void) {
 RCC->CSR|=RCC_CSR_LSION;while(!(RCC->CSR&RCC_CSR_LSIRDY)) {}
 /* 先启动 IWDG，再配置并等待更新。仅打开 LSI 尚不足以让 SR 更新标志清零。 */
 IWDG->KR=0xCCCC;IWDG->KR=0x5555;IWDG->PR=6;IWDG->RLR=4095;
 while(IWDG->SR) {}IWDG->KR=0xAAAA;
}
#if !defined(BOOT_F407)
static uint16_t crc16(const uint8_t *p,unsigned n) {
 uint16_t c=0xFFFF;unsigned i;while(n--){c^=(uint16_t)*p++<<8;for(i=0;i<8;i++)c=(c&0x8000)?(uint16_t)((c<<1)^0x1021):(uint16_t)(c<<1);}return c;
}
static uint32_t u32(const uint8_t *p) {uint32_t n;memcpy(&n,p,4);return n;}
static void p32(uint8_t *p,uint32_t n) {memcpy(p,&n,4);}
static int receive(uint8_t *f,uint16_t *n) {
 unsigned i;uint16_t crc;
 if(!B_UartRead(f,20)||f[0]!=0xAA||!B_UartRead(f+1,20)||f[1]!=0x55)return 0;
 for(i=2;i<6;i++)if(!B_UartRead(f+i,20))return 0;
 *n=(uint16_t)(f[4]|f[5]<<8);if(f[2]!=0x60||*n==0||*n>256)return 0;
 for(i=6;i<8u+*n;i++)if(!B_UartRead(f+i,20))return 0;
 crc=crc16(f+2,*n+4);return f[*n+6]==(uint8_t)crc&&f[*n+7]==(uint8_t)(crc>>8);
}
static void reply(uint8_t seq,uint8_t *p,uint16_t n) {
 uint8_t f[80];uint16_t crc;f[0]=0xAA;f[1]=0x55;f[2]=0xE1;f[3]=seq;f[4]=(uint8_t)n;f[5]=0;
 memcpy(f+6,p,n);crc=crc16(f+2,n+4);f[6+n]=(uint8_t)crc;f[7+n]=(uint8_t)(crc>>8);(void)B_UartWrite(f,n+8);
}
/* F103 升级入口：启动后先等显式 HELLO，再允许接收镜像；复位后上传从零开始，候选不会自动激活。 */
static void uart_window(int ready) {
 uint8_t f[264],r[40],sub;uint16_t n;uint32_t start=B_Millis(),last=start;int held=0,activate=0,ok;
 /* Explicit HELLO within 700 ms enters loader. Silence exits after 15 s.
  * Upload is restart-from-zero after reset; candidate is never auto-activated. */
 for(;;) {
  if((uint32_t)(B_Millis()-last)>(held?15000u:700u))break;
  if(!receive(f,&n))continue;
  sub=f[6];r[0]=1;r[1]=sub;ok=0;
  if(sub==1&&n==1){held=1;last=B_Millis();r[0]=ready?0:3;r[2]=(uint8_t)B_LAYOUT.target;r[3]=1;
   p32(r+4,B_APP_ADDRESS);p32(r+8,B_APP_CAPACITY);p32(r+12,context.valid?context.r.state:0xFFFFFFFF);
   p32(r+16,context.r.current_version);p32(r+20,ready?0xEF4016:0);reply(f[3],r,24);continue;}
  if(!held||!ready){r[0]=3;reply(f[3],r,2);continue;}
  if(sub==0x40&&n==13)ok=B_Begin(&context,u32(f+7),u32(f+11),u32(f+15));
  else if(sub==0x41&&n>5)ok=B_Chunk(&context,u32(f+7),f+11,n-5);
  else if(sub==0x42&&n==1)ok=B_Verify(&context);
  else if(sub==0x43&&n==1){ok=B_Activate(&context);activate=ok;}
  else if(sub==0x44&&n==1){r[0]=0;reply(f[3],r,2);break;}
  r[0]=ok?0:6;reply(f[3],r,2);
  /* NOR 擦写处理时间不属于主机空闲时间；完成回复后重新计 15s 收包窗口。 */
  last=B_Millis();if(activate)break;
 }
}
#endif
int main(void) {
 int ready=B_PortInit();
 if(ready)ready=B_Load(&context,&B_LAYOUT);
 if(ready&&!context.valid&&FACTORY_SIZE) (void)B_Factory(&context,FACTORY_SIZE,FACTORY_CRC,FACTORY_VERSION);
#if !defined(BOOT_F407)
 uart_window(ready);
#endif
 /* 仅状态机验证通过后启动看门狗并跳转；应用初始化健康后负责确认试运行镜像。 */
 if(ready&&B_Run(&context)){watchdog_start();B_Jump();}
 /* Invalid images never execute. F103 exposes UART recovery after reset;
  * F407 recovery uses SWD if neither installed image can be validated. */
 /* 无有效镜像时留在引导程序，不跳入未验证地址；F103 可复位后重进串口恢复窗口。 */
 for(;;){}
}
