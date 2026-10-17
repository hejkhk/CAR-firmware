#include "boot_port.h"
#include <string.h>
#ifndef BOOT_NODE
#define BOOT_NODE 0
#endif
#if defined(BOOT_F407)
const B_Layout B_LAYOUT={B_APP_ADDRESS,0x08040000,0x08060000,B_APP_CAPACITY,{0x08008000,0x0800C000},0x4000,0x20020000,0};
#else
const B_Layout B_LAYOUT={B_APP_ADDRESS,0x90010000,0x90020000,B_APP_CAPACITY,{0x90000000,0x90001000},0x1000,0x20005000,BOOT_NODE};
#endif
static uint32_t cycles_per_ms,last_cycles,cycle_remainder,total_ms;
void B_FeedWatchdog(void) { IWDG->KR=0xAAAA; }
uint32_t B_Millis(void) { uint32_t now=DWT->CYCCNT,delta=now-last_cycles;last_cycles=now;total_ms+=delta/cycles_per_ms;cycle_remainder+=delta%cycles_per_ms;total_ms+=cycle_remainder/cycles_per_ms;cycle_remainder%=cycles_per_ms;return total_ms; }
void B_Reset(void) { NVIC_SystemReset(); }
static void begin_timing(uint32_t hz) {
 cycles_per_ms=hz/1000;CoreDebug->DEMCR|=CoreDebug_DEMCR_TRCENA_Msk;DWT->CTRL|=DWT_CTRL_CYCCNTENA_Msk;
}
#if defined(BOOT_F407) || !defined(BOOT_APPLICATION)
static int flash_wait(void) {
#if defined(BOOT_F407)
 /* IRQ屏蔽期间SysTick不可靠；用已启用的DWT按真实CPU周期计时。
  * x32擦128KiB的数据手册上限为2s，留4s预算；旧固定循环在实机约0.5s即误报。
  * 16/168MHz均小于一次32位CYCCNT回绕周期，减法也覆盖起点跨回绕。 */
 uint32_t start=DWT->CYCCNT,limit=cycles_per_ms*4000u;
 while(FLASH->SR&FLASH_SR_BSY) {
  if((uint32_t)(DWT->CYCCNT-start)>=limit) return 0;
 }
#else
 uint32_t attempts=10000000;
 while(FLASH->SR&FLASH_SR_BSY) { if(!--attempts) return 0; }
#endif
#if defined(BOOT_F407)
 return !(FLASH->SR&0xF2u);
#else
 return !(FLASH->SR&(FLASH_SR_PGERR|FLASH_SR_WRPRTERR));
#endif
}
static void flash_unlock(void) {
 if(FLASH->CR&FLASH_CR_LOCK) { FLASH->KEYR=0x45670123;FLASH->KEYR=0xCDEF89AB; }
#if defined(BOOT_F407)
 FLASH->SR=0xF3;
#else
 FLASH->SR=FLASH_SR_EOP|FLASH_SR_PGERR|FLASH_SR_WRPRTERR;
#endif
}
#endif
#if defined(BOOT_F407)
static void cache_flush(void) {
 uint32_t acr=FLASH->ACR;FLASH->ACR=acr&~(FLASH_ACR_ICEN|FLASH_ACR_DCEN);
 FLASH->ACR|=FLASH_ACR_ICRST|FLASH_ACR_DCRST;FLASH->ACR=acr;__DSB();__ISB();
}
int B_PortInit(void) {
#ifndef BOOT_APPLICATION
 RCC->CR|=RCC_CR_HSION;while(!(RCC->CR&RCC_CR_HSIRDY)) {}
 RCC->CFGR=0;while(RCC->CFGR&RCC_CFGR_SWS) {}
 RCC->CR&=~RCC_CR_PLLON;SystemCoreClock=16000000;
#endif
 begin_timing(SystemCoreClock);return 1;
}
static int writable(uint32_t a,uint32_t n) {
 if(a<0x08008000||a>0x08080000||n>0x08080000-a) return 0;
#ifdef BOOT_APPLICATION
 if(a<0x08020000) return a+n<=0x08010000;
 return a>=0x08040000&&a+n<=0x08060000;
#else
 return 1;
#endif
}
int B_Read(uint32_t a,void *p,uint32_t n) {
 if(a<0x08000000||a>0x08080000||n>0x08080000-a) return 0;
 memcpy(p,(const void *)a,n);return 1;
}
int B_Erase(uint32_t a,uint32_t n) {
 uint32_t sector,key;int ok;
 if(!writable(a,n)) return 0;
 if(a==0x08008000&&n==0x4000) sector=2;
 else if(a==0x0800C000&&n==0x4000) sector=3;
 else if(a==0x08020000&&n==0x20000) sector=5;
 else if(a==0x08040000&&n==0x20000) sector=6;
 else if(a==0x08060000&&n==0x20000) sector=7;
 else return 0;
 key=__get_PRIMASK();__disable_irq();B_FeedWatchdog();flash_unlock();ok=flash_wait();
 if(ok) { FLASH->CR=(2u<<8)|FLASH_CR_SER|(sector<<3);FLASH->CR|=FLASH_CR_STRT;ok=flash_wait(); }
 /* 超时且仍忙时不改控制寄存器、不复位缓存；保留失败返回及原IRQ状态。
  * 不把“等待超时”当成已经取消了芯片内部擦写。 */
 if(!(FLASH->SR&FLASH_SR_BSY)) { FLASH->CR=FLASH_CR_LOCK;cache_flush(); }
 if(!key) __enable_irq();return ok;
}
int B_Write(uint32_t a,const void *data,uint32_t n) {
 const uint8_t *p=data;uint32_t word,key;int ok=1;
 if(!writable(a,n)) return 0;
 key=__get_PRIMASK();__disable_irq();flash_unlock();ok=flash_wait();
 while(n&&ok) {
  if(!(a&3)&&n>=4) { memcpy(&word,p,4);FLASH->CR=(2u<<8)|FLASH_CR_PG;*(volatile uint32_t *)a=word;a+=4;p+=4;n-=4; }
  else { FLASH->CR=FLASH_CR_PG;*(volatile uint8_t *)a=*p++;a++;n--; }
  ok=flash_wait();B_FeedWatchdog();
 }
 /* 超时且仍忙时不改控制寄存器、不复位缓存；保留失败返回及原IRQ状态。
  * 不把“等待超时”当成已经取消了芯片内部擦写。 */
 if(!(FLASH->SR&FLASH_SR_BSY)) { FLASH->CR=FLASH_CR_LOCK;cache_flush(); }
 if(!key) __enable_irq();return ok;
}
int B_UartRead(uint8_t *b,uint32_t ms) { (void)b;(void)ms;return 0; }
int B_UartWrite(const uint8_t *b,uint32_t n) { (void)b;(void)n;return 0; }
#else
static int spi_byte(uint8_t out,uint8_t *in) {
 uint32_t n=1000000;while(!(SPI1->SR&SPI_SR_TXE)) if(!--n) return 0;
 *(volatile uint8_t *)&SPI1->DR=out;n=1000000;
 while(!(SPI1->SR&SPI_SR_RXNE)) if(!--n) return 0;
 *in=(uint8_t)SPI1->DR;return 1;
}
static void cs(int selected) { if(selected) GPIOA->BRR=1u<<4;else GPIOA->BSRR=1u<<4; }
static int command(uint8_t cmd) { uint8_t x;int ok;cs(1);ok=spi_byte(cmd,&x);cs(0);return ok; }
static int nor_ready(void) {
 uint32_t start=B_Millis();uint8_t sr=1,x;
 do {cs(1);if(!spi_byte(5,&x)||!spi_byte(0xFF,&sr)) {cs(0);return 0;}cs(0);B_FeedWatchdog();} while((sr&1)&&(uint32_t)(B_Millis()-start)<3000);
 return !(sr&1);
}
static int nor_address(uint8_t cmd,uint32_t a) {
 uint8_t x;return spi_byte(cmd,&x)&&spi_byte((uint8_t)(a>>16),&x)&&spi_byte((uint8_t)(a>>8),&x)&&spi_byte((uint8_t)a,&x);
}
int B_PortInit(void) {
 uint8_t id[3],x;int ok;
#ifndef BOOT_APPLICATION
 RCC->CR|=RCC_CR_HSION;while(!(RCC->CR&RCC_CR_HSIRDY)) {}
 RCC->CFGR=0;while(RCC->CFGR&RCC_CFGR_SWS) {}
 RCC->CR&=~RCC_CR_PLLON;FLASH->ACR=FLASH_ACR_PRFTBE|FLASH_ACR_LATENCY_2;
 RCC->CFGR=RCC_CFGR_PLLMULL16|RCC_CFGR_PPRE1_DIV2;RCC->CR|=RCC_CR_PLLON;
 while(!(RCC->CR&RCC_CR_PLLRDY)) {}RCC->CFGR|=RCC_CFGR_SW_PLL;
 while((RCC->CFGR&RCC_CFGR_SWS)!=RCC_CFGR_SWS_PLL) {}SystemCoreClock=64000000;
#endif
 begin_timing(SystemCoreClock);
 RCC->APB2ENR|=RCC_APB2ENR_IOPAEN|RCC_APB2ENR_SPI1EN|RCC_APB2ENR_AFIOEN;
 GPIOA->BSRR=1u<<4;GPIOA->CRL=(GPIOA->CRL&0x0000FFFFu)|0xB4B30000u;
 SPI1->CR1=SPI_CR1_MSTR|SPI_CR1_SSM|SPI_CR1_SSI|SPI_CR1_BR_1|SPI_CR1_BR_0|SPI_CR1_SPE;
#ifndef BOOT_APPLICATION
 RCC->APB2ENR|=RCC_APB2ENR_USART1EN;
 GPIOA->CRH=(GPIOA->CRH&~0xFF0u)|0x4B0u;
 USART1->BRR=(BOOT_NODE==2)?64:139;USART1->CR1=USART_CR1_UE|USART_CR1_TE|USART_CR1_RE;
#endif
 cs(1);ok=spi_byte(0x9F,&x)&&spi_byte(0xFF,id)&&spi_byte(0xFF,id+1)&&spi_byte(0xFF,id+2);cs(0);
 return ok&&id[0]==0xEF&&id[1]==0x40&&id[2]==0x16&&nor_ready();
}
int B_Read(uint32_t a,void *out,uint32_t n) {
 uint8_t *p=out,x;int ok=1;
 if(a>=0x08000000&&a<=0x08010000&&n<=0x08010000-a) {memcpy(p,(const void *)a,n);return 1;}
 if(a<0x90000000||a>0x90400000||n>0x90400000-a) return 0;
 cs(1);ok=nor_address(3,a-0x90000000);
 while(n--&&ok) {ok=spi_byte(0xFF,&x);*p++=x;}cs(0);return ok;
}
int B_Erase(uint32_t a,uint32_t n) {
 uint32_t end,key;int ok=1;uint8_t x;
 if(a==B_APP_ADDRESS&&n==B_APP_CAPACITY) {
#ifdef BOOT_APPLICATION
  return 0;
#else
  key=__get_PRIMASK();__disable_irq();flash_unlock();end=a+n;
  for(;a<end&&ok;a+=1024) {FLASH->CR=FLASH_CR_PER;FLASH->AR=a;FLASH->CR|=FLASH_CR_STRT;ok=flash_wait();B_FeedWatchdog();}
  FLASH->CR=FLASH_CR_LOCK;if(!key) __enable_irq();return ok;
#endif
 }
 if(!((a==0x90000000||a==0x90001000)&&n==4096)&&
    !((a==0x90010000||a==0x90020000)&&n==B_APP_CAPACITY)) return 0;
 end=a+n;a-=0x90000000;end-=0x90000000;
 for(;a<end;a+=4096) {
  if(!nor_ready()||!command(6)) return 0;
  cs(1);ok=nor_address(0x20,a);cs(0);if(!ok||!nor_ready()) return 0;
 }
 (void)key;(void)x;return 1;
}
int B_Write(uint32_t a,const void *in,uint32_t n) {
 const uint8_t *p=in;uint32_t key,k,i;uint16_t half;uint8_t x;int ok=1;
 if(a>=B_APP_ADDRESS&&a<0x0800FC00&&n<=0x0800FC00-a) {
#ifdef BOOT_APPLICATION
  return 0;
#else
  if(a&1) return 0;key=__get_PRIMASK();__disable_irq();flash_unlock();
  while(n&&ok) {half=p[0];if(n>1) half|=(uint16_t)p[1]<<8;else half|=0xFF00;
   FLASH->CR=FLASH_CR_PG;*(volatile uint16_t *)a=half;ok=flash_wait();k=n>1?2:1;a+=2;p+=k;n-=k;B_FeedWatchdog();}
  FLASH->CR=FLASH_CR_LOCK;if(!key) __enable_irq();return ok;
#endif
 }
 if(a<0x90000000||a>0x90030000||n>0x90030000-a) return 0;
 a-=0x90000000;
 while(n) {
  k=256-(a&255);if(k>n) k=n;if(!nor_ready()||!command(6)) return 0;
  cs(1);ok=nor_address(2,a);for(i=0;i<k&&ok;i++) ok=spi_byte(p[i],&x);cs(0);
  if(!ok||!nor_ready()) return 0;a+=k;p+=k;n-=k;
 }
 (void)key;(void)half;return 1;
}
int B_UartRead(uint8_t *b,uint32_t ms) {
 uint32_t start=DWT->CYCCNT,limit=ms*cycles_per_ms;
 while(!(USART1->SR&USART_SR_RXNE)) { if((uint32_t)(DWT->CYCCNT-start)>=limit) return 0;B_FeedWatchdog(); }
 *b=(uint8_t)USART1->DR;return 1;
}
int B_UartWrite(const uint8_t *p,uint32_t n) {
 uint32_t start;
 while(n--) {start=DWT->CYCCNT;while(!(USART1->SR&USART_SR_TXE)) if((uint32_t)(DWT->CYCCNT-start)>cycles_per_ms*100) return 0;USART1->DR=*p++;}
 start=DWT->CYCCNT;while(!(USART1->SR&USART_SR_TC)) if((uint32_t)(DWT->CYCCNT-start)>cycles_per_ms*100) return 0;return 1;
}
#endif
__asm void B_JumpAddress(uint32_t address) {
 LDR R1,[R0]
 LDR R2,[R0,#4]
 MSR MSP,R1
 MOV LR,#0xFFFFFFFF
 CPSIE I
 BX R2
}
void B_Jump(void) {
 unsigned i;__disable_irq();SysTick->CTRL=0;SysTick->LOAD=0;SysTick->VAL=0;
 for(i=0;i<8;i++) {NVIC->ICER[i]=0xFFFFFFFF;NVIC->ICPR[i]=0xFFFFFFFF;}
#if !defined(BOOT_F407)
 USART1->CR1=0;SPI1->CR1=0;
 /* F103应用的SystemInit不复位RCC。先切回HSI，再关闭旧PLL，最后清分频/PLL配置；
  * 否则HAL_RCC_OscConfig会拒绝把正在供SYSCLK的64MHz PLL改为应用的72MHz PLL。
  * 不关闭LSI/IWDG；若时钟就绪异常则不跳应用，已启动的独立看门狗负责复位。 */
 RCC->CR|=RCC_CR_HSION;while(!(RCC->CR&RCC_CR_HSIRDY)) {}
 RCC->CFGR&=~RCC_CFGR_SW;while((RCC->CFGR&RCC_CFGR_SWS)!=RCC_CFGR_SWS_HSI) {}
 RCC->CR&=~RCC_CR_PLLON;while(RCC->CR&RCC_CR_PLLRDY) {}
 RCC->CFGR=0;SystemCoreClock=8000000u;
 __DSB();__ISB();
#endif
 SCB->VTOR=B_APP_ADDRESS;__DSB();__ISB();B_JumpAddress(B_APP_ADDRESS);
}
