#include "wifi_hal.h"
#include "wifi_port.c"
UART_HandleTypeDef huart1={USART1};
uint32_t fake_ms;
unsigned resets,low,delivered,completed,writes,selector,tx_error,rx_error,rx_event;
uint8_t tx[600];uint16_t tx_length;
volatile unsigned tests_run,cases[29];
#define CHECK(x) do{tests_run++;if(!(x))return __LINE__;}while(0)
uint32_t HAL_GetTick(void){return fake_ms;}
void HAL_Delay(unsigned ms){fake_ms+=ms;}
int HAL_GPIO_ReadPin(void *g,unsigned p){(void)g;(void)p;return selector;}
void HAL_GPIO_WritePin(void *g,unsigned p,int v){(void)g;(void)p;low=v==GPIO_PIN_RESET;}
int HAL_UART_DeInit(UART_HandleTypeDef *h){(void)h;return 0;}
int HAL_UART_Abort(UART_HandleTypeDef *h){(void)h;return 0;}
int HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n){
 (void)h;if(tx_error)return 1;writes++;tx_length=n;memcpy(tx,p,n);WifiPort_TxComplete();return HAL_OK;
}
int HAL_UARTEx_ReceiveToIdle_DMA(UART_HandleTypeDef *h,uint8_t *p,uint16_t n){(void)h;(void)p;(void)n;return rx_error?1:0;}
int HAL_UARTEx_GetRxEventType(UART_HandleTypeDef *h){(void)h;return (int)rx_event;}
void F103Link_UsbRxBytes(const uint8_t *p,uint32_t n){(void)p;delivered+=n;}
void F103Link_UsbTxComplete(void){completed++;}
void VehicleApp_UsbReset(void){resets++;}
static void tick(uint32_t now){fake_ms=now;WifiPort_Tick();}
static void enqueue(const char *p,uint32_t at){
 uint16_t pos=rx_pos;fake_ms=at;
 while(*p){rx_dma[pos++]=(uint8_t)*p++;if(pos==sizeof(rx_dma)){
  rx_event=0;WifiPort_RxEvent(&huart1,pos);pos=0;
 }}
 if(pos!=rx_pos){rx_event=HAL_UART_RXEVENT_IDLE;WifiPort_RxEvent(&huart1,pos);}
}
static void feed(const char *p,uint32_t at){enqueue(p,at);tick(at);}
static void init(void){
 fake_ms=0;selected=selector=1;started=0;resets=low=delivered=completed=writes=tx_error=rx_error=0;
 WifiPort_Start();tick(100);tick(1600);
}
static void ready(void){unsigned i;init();for(i=0;i<9;i++)feed("OK\r\n",1601+i);feed("0,CONNECT\r\n",1610);}
static void send(void){WifiPort_Send((const uint8_t*)"test",4);tick(2000);}
static int idle_close(void){unsigned n,b;ready();n=resets;b=writes;
 feed("0,CLOSED\r\n",1700);CHECK(!core.connected&&!core.announced&&!low&&!core.errors);
 CHECK(resets==n+1&&writes==b);CHECK(!WifiPort_Send((const uint8_t*)"old",3));
 feed("+IPD,0,3:old",1701);CHECK(!delivered);
 feed("1,CONNECT\r\n+IPD,1,3:new",1702);CHECK(core.owner==1&&core.announced&&core.sessions==2);
 CHECK(resets==n+2&&delivered==3&&!low);return 0;
}
static int queued_close(void){ready();CHECK(WifiPort_Send((const uint8_t*)"test",4));
 feed("0,CLOSED\r\n",1700);CHECK(core.errors==1&&low&&!core.tx_pending&&!completed);return 0;}
static int prompt_close(void){ready();send();feed("0,CLOSED\r\n",2001);CHECK(core.errors==1&&low&&!completed);return 0;}
static int send_close(void){ready();send();feed(">",2001);feed("0,CLOSED\r\n",2002);
 CHECK(core.errors==1&&low&&!completed);feed("SEND OK\r\n",2003);CHECK(!completed);return 0;}
static int prompt_timely(void){unsigned n;ready();send();n=writes;enqueue(">",2999);tick(3100);
 CHECK(!core.errors&&!low&&writes==n+1&&tx_length==4);CHECK(core.deadline==4600);return 0;}
static int prompt_late(void){unsigned n;ready();send();n=writes;enqueue(">",3000);tick(3100);
 CHECK(core.errors==1&&low&&writes==n&&!completed);return 0;}
static int send_timely(void){ready();send();feed(">",2001);enqueue("SEND OK\r\n",3500);tick(3600);
 CHECK(!core.errors&&completed==1&&!core.tx_pending);return 0;}
static int split_late(void){ready();send();feed(">",2001);enqueue("SEND OK\r",3500);enqueue("\n",3501);tick(3600);
 CHECK(core.errors==1&&low&&!completed);return 0;}
static int init_timely(void){init();enqueue("OK\r\n",4099);tick(4200);
 CHECK(!core.errors&&core.step==1&&tx_length==6&&!memcmp(tx,"ATE0\r\n",6));return 0;}
static int budget(void){char payload[601];unsigned i;ready();send();feed(">",2001);
 for(i=0;i<600;i++)payload[i]='a';payload[600]=0;
 enqueue("+IPD,0,600:",3499);enqueue(payload,3499);enqueue("SEND OK\r\n",3500);tick(3600);
 CHECK(!core.errors&&!completed&&delivered<600);tick(3601);
 CHECK(!core.errors&&completed==1&&delivered==600);return 0;}
static int no_reply(void){ready();send();tick(3000);CHECK(core.errors==1&&low&&!completed);return 0;}
static int wrap(void){ready();CHECK(WifiPort_Send((const uint8_t*)"test",4));tick(0xfffffff0u);
 enqueue(">",0x3d7u);tick(0x400u);CHECK(!core.errors&&core.deadline==0x9dcu);
 feed("SEND OK\r\n",0x401u);CHECK(completed==1);return 0;}
static int overflow(void){char p[501];unsigned i;ready();for(i=0;i<500;i++)p[i]='x';p[500]=0;
 for(i=0;i<5;i++)enqueue(p,1700);CHECK(failed);tick(1700);
 CHECK(core.errors==1&&low&&!core.connected&&!delivered);return 0;}
static int mark_overflow(void){unsigned i;ready();for(i=0;i<70;i++)enqueue("\r",1700+i);
#ifdef WIFI_TIMED_RX
 CHECK(failed&&rx_mark_overflows);tick(1800);CHECK(core.errors==1&&core.diag.last_fault==WIFI_FAULT_RX_EVENTS);
#else
 CHECK(failed);
#endif
 return 0;}
static int cycles(void){unsigned i;ready();for(i=0;i<500;i++)feed("+IPD,0,3:abc",1700+i);
 CHECK(delivered==1500&&!failed&&!core.errors);return 0;}
static int selector_stop(void){unsigned n;ready();n=resets;selector=0;tick(1700);
 CHECK(locked&&low&&resets==n+1);selector=1;tick(1701);CHECK(locked&&!WifiPort_Send((const uint8_t*)"x",1));return 0;}
static int uart_error(void){ready();send();WifiPort_Error();tick(2100);
 CHECK(core.errors==1&&low&&!completed&&!failed);return 0;}
static int diagnostics(void){ready();send();feed(">",2005);feed("SEND OK\r\n",2015);
#ifdef WIFI_TIMED_RX
 CHECK(core.diag.send_batches==1&&core.diag.send_bytes==4&&core.diag.last_send_ms==15);
 CHECK(core.diag.max_send_ms==15&&rx_bytes&&rx_peak&&rx_mark_peak);
 feed("ERROR\r\n",2020);CHECK(core.diag.last_fault==WIFI_FAULT_AT_ERROR);
 CHECK(core.diag.faults[WIFI_FAULT_AT_ERROR]==1&&core.diag.last_fault_ms==2020);
#else
 CHECK(core.errors==999u);
#endif
 return 0;}
static int early_send_ok(void){ready();send();enqueue(">\r\nSEND OK\r\n",2999);tick(3100);
 CHECK(!core.errors&&!completed&&core.tx_pending&&tx_length==4);
 feed("SEND OK\r\n",3101);CHECK(completed==1&&!core.tx_pending);return 0;}
static int prompt_then_close(void){ready();send();feed(">\r\n0,CLOSED\r\n",2001);
 CHECK(core.errors==1&&low&&!completed&&tx_length!=4);return 0;}
static int init_late(void){init();enqueue("OK\r\n",4100);tick(4200);
 CHECK(core.errors==1&&low&&core.step==0);return 0;}
static int secondary_close(void){unsigned n;ready();n=resets;feed("1,CONNECT\r\n",1700);
 CHECK(core.announced&&core.owner==0);feed("1,CLOSED\r\nOK\r\n",1701);
 CHECK(core.announced&&resets==n&&!core.errors);return 0;}
static int send_timeout(void){ready();send();feed(">",2001);tick(3501);
 CHECK(core.errors==1&&low&&!completed);
#ifdef WIFI_TIMED_RX
 CHECK(core.diag.last_fault==WIFI_FAULT_SEND_TIMEOUT&&core.diag.faults[WIFI_FAULT_SEND_TIMEOUT]==1);
#endif
 return 0;}
static int mandatory_error(void){init();feed("ERROR\r\n",1601);CHECK(core.errors==1&&low&&!core.connected);return 0;}
static int uart_tx_fail(void){ready();tx_error=1;send();CHECK(failed);tick(2001);
 CHECK(core.errors==1&&low&&!completed&&!core.connected);
#ifdef WIFI_TIMED_RX
 CHECK(core.diag.last_fault==WIFI_FAULT_UART);
#endif
 return 0;}
static int no_replay(void){unsigned n;ready();send();feed(">",2001);feed("0,CLOSED\r\n",2002);
 n=writes;feed("0,CONNECT\r\nSEND OK\r\n",2003);CHECK(writes==n&&!core.announced&&!completed&&!core.tx_pending);
 tick(2102);tick(3602);CHECK(tx_length==4&&!memcmp(tx,"AT\r\n",4));return 0;}
static int partial_send_ok(void){unsigned n,before;ready();send();n=writes;
 feed(">\r\nSEND OK\r",2001);before=writes;
 feed("\n",2002);CHECK(!completed&&core.tx_pending);
 CHECK(before==n&&writes==n+1);
 feed("SEND OK\r\n",2003);CHECK(completed==1&&!core.tx_pending);return 0;}
static int partial_ipd(void){unsigned n;ready();send();n=writes;
 feed(">\r\n+IPD,0,3:a",2001);CHECK(writes==n&&delivered==1&&!completed);
 feed("bc",2002);CHECK(writes==n+1&&delivered==3&&!completed);
 feed("SEND OK\r\n",2003);CHECK(completed==1);return 0;}
static int partial_stalls(void){unsigned n;ready();send();n=writes;
 feed(">\r\nSEND OK\r",2001);tick(3001);
 CHECK(core.errors==1&&low&&writes==n&&!completed&&!core.tx_pending);return 0;}
int main(void){unsigned i,result=0;int (*tests[])(void)={idle_close,queued_close,prompt_close,send_close,prompt_timely,prompt_late,
 send_timely,split_late,init_timely,budget,no_reply,wrap,overflow,mark_overflow,cycles,selector_stop,uart_error,diagnostics,
 early_send_ok,prompt_then_close,init_late,secondary_close,send_timeout,mandatory_error,uart_tx_fail,no_replay,
 partial_send_ok,partial_ipd,partial_stalls};
 for(i=0;i<29;i++){cases[i]=(unsigned)tests[i]();result|=cases[i];}return (int)result;
}
