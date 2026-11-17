#include "wifi_core.h"
#include <stdio.h>
#include <string.h>
enum {RESET_LOW,BOOT_WAIT,COMMAND,WAIT_OK,LISTEN,WAIT_PROMPT,WAIT_SEND,WAIT_CLOSE,SEND_PAYLOAD};
/* Same AP credentials as the supplied tested handover. Change here for deployment. */
static const char *const commands[]={"AT\r\n","ATE0\r\n","AT+CWMODE=2\r\n",
 "AT+CWSAP=\"F407_Debug\",\"12345678\",5,3\r\n","AT+CIPSERVER=0\r\n","AT+CIPMUX=0\r\n","AT+CIPMODE=0\r\n","AT+CIPMUX=1\r\n","AT+CIPSERVER=1,3333\r\n"};
/* Old AT rejects CIPMODE even when setting 0 while MUX/server is active.
 * Reinitialization must clear the old server before changing connection mode. */
#define SERVER_DELETE_STEP 4u
#define SERVER_START_STEP (sizeof(commands)/sizeof(commands[0])-1u)
static void restart(WifiCore *w,uint32_t now){
 if(w->announced)w->ops.session(0);
 w->phase=RESET_LOW;w->deadline=now+100;w->now=now;w->line_len=w->ipd_left=w->tx_len=0;
 w->step=w->connected=w->announced=w->tx_pending=0;w->owner=w->ipd_owner=w->drop_client=255;w->ops.reset(1);
}
void WifiCore_Init(WifiCore *w,const WifiOps *ops,uint32_t now){memset(w,0,sizeof(*w));w->ops=*ops;restart(w,now);}
void WifiCore_FaultReason(WifiCore *w,uint32_t now,WifiFault reason){
 if((unsigned)reason>=WIFI_FAULT_COUNT)reason=WIFI_FAULT_EXTERNAL;
 w->diag.faults[reason]++;w->diag.last_fault=(uint8_t)reason;
 w->diag.last_phase=w->phase;w->diag.last_step=w->step;w->diag.last_fault_ms=now;
 w->errors++;restart(w,now);
}
void WifiCore_Fault(WifiCore *w,uint32_t now){WifiCore_FaultReason(w,now,WIFI_FAULT_EXTERNAL);}
static uint8_t waiting(const WifiCore *w){return w->phase==WAIT_OK||w->phase==WAIT_PROMPT||w->phase==WAIT_SEND||w->phase==WAIT_CLOSE||w->phase==SEND_PAYLOAD;}
static void timeout(WifiCore *w,uint32_t now){
 WifiFault reason=WIFI_FAULT_AT_TIMEOUT;
 if(w->phase==WAIT_PROMPT)reason=WIFI_FAULT_PROMPT_TIMEOUT;
 else if(w->phase==WAIT_SEND)reason=WIFI_FAULT_SEND_TIMEOUT;
 else if(w->phase==WAIT_CLOSE)reason=WIFI_FAULT_CLOSE_TIMEOUT;
 else if(w->phase==SEND_PAYLOAD)reason=WIFI_FAULT_PAYLOAD_TIMEOUT;
 WifiCore_FaultReason(w,now,reason);
}
static void announce(WifiCore *w){if(w->connected&&!w->announced){w->announced=1;w->sessions++;w->ops.session(1);}}
void WifiCore_Tick(WifiCore *w,uint32_t now){
 char cmd[48];w->now=now;
 if(waiting(w)&&(int32_t)(now-w->deadline)>=0){timeout(w,now);return;}
 if(w->phase==RESET_LOW&&(int32_t)(now-w->deadline)>=0){w->ops.reset(0);w->phase=BOOT_WAIT;w->deadline=now+1500;}
 else if(w->phase==BOOT_WAIT&&(int32_t)(now-w->deadline)>=0)w->phase=COMMAND;
 if(w->phase==COMMAND){
  if(w->step==sizeof(commands)/sizeof(commands[0])){w->phase=LISTEN;announce(w);}
  else if(w->ops.write((const uint8_t*)commands[w->step],(uint16_t)strlen(commands[w->step]))){w->phase=WAIT_OK;w->deadline=now+2500;}
 }
 if(w->phase==LISTEN){
  if(w->drop_client!=255){
   int n=snprintf(cmd,sizeof(cmd),"AT+CIPCLOSE=%u\r\n",w->drop_client);
   if(w->ops.write((const uint8_t*)cmd,(uint16_t)n)){w->drop_client=255;w->phase=WAIT_CLOSE;w->deadline=now+1000;}
  }else if(w->connected&&w->announced&&w->tx_pending){
   int n=snprintf(cmd,sizeof(cmd),"AT+CIPSEND=%u,%u\r\n",w->owner,w->tx_len);
   if(w->ops.write((const uint8_t*)cmd,(uint16_t)n)){w->phase=WAIT_PROMPT;w->deadline=now+1000;w->diag.send_started_ms=now;}
  }
 }
 /* The port calls Tick only after draining published RX spans. Do not accept
  * a pre-buffered SEND OK as confirmation of bytes not yet submitted to UART. */
 /* Drained RX can still leave a partial AT line or IPD payload in the parser.
  * Finish it before submission; its trailing newline cannot confirm this TX.
  * Tick's existing preparation deadline bounds an unfinished fragment. */
 if(w->phase==SEND_PAYLOAD&&!w->line_len&&!w->ipd_left){
  if(w->ops.write(w->tx,w->tx_len)){w->phase=WAIT_SEND;w->deadline=now+1500;}
  else WifiCore_FaultReason(w,now,WIFI_FAULT_UART);
 }
}
static void line(WifiCore *w){
 char *s=w->line;unsigned n=w->line_len;
 s[n]=0;w->line_len=0;
 if(n==9&&s[0]>='0'&&s[0]<='4'&&!strcmp(s+1,",CONNECT")){
  uint8_t id=(uint8_t)(s[0]-'0');
  if(!w->connected&&(w->phase==LISTEN||(w->phase==WAIT_OK&&w->step==SERVER_START_STEP))){w->owner=id;w->connected=1;if(w->phase==LISTEN)announce(w);}
  else if(id!=w->owner)w->drop_client=id;return;
 }
 if(n==8&&s[0]>='0'&&s[0]<='4'&&!strcmp(s+1,",CLOSED")){
  if(w->connected&&(uint8_t)(s[0]-'0')==w->owner){
   /* Only a settled AT channel can retain the AP. Pending/partial sends remain
    * unknown and use hard recovery; no command is replayed across sessions. */
   if(w->phase==LISTEN&&!w->tx_pending&&w->drop_client==255){
    w->connected=w->announced=0;w->owner=w->ipd_owner=255;w->tx_len=0;
    w->diag.soft_closes++;w->ops.session(0);
   }else WifiCore_FaultReason(w,w->now,WIFI_FAULT_BUSY_CLOSE);
  }return;
 }
 if(!strcmp(s,"ready")){if(w->phase!=BOOT_WAIT&&w->phase!=RESET_LOW)WifiCore_FaultReason(w,w->now,WIFI_FAULT_UNEXPECTED_READY);return;}
 /* Deleting an absent server may return ERROR on old AT. This is optional
    cleanup only: the following MUX=0 and MODE=0 must both acknowledge OK. */
 if(w->phase==WAIT_OK&&w->step==SERVER_DELETE_STEP&&!strcmp(s,"ERROR")){w->step++;w->phase=COMMAND;return;}
 if(!strcmp(s,"ERROR")||!strcmp(s,"FAIL")||!strcmp(s,"SEND FAIL")||!strcmp(s,"WIFI DISCONNECT")){WifiCore_FaultReason(w,w->now,WIFI_FAULT_AT_ERROR);return;}
 if(w->phase==WAIT_CLOSE&&!strcmp(s,"OK")){w->phase=LISTEN;return;}
 if(w->phase==WAIT_OK&&!strcmp(s,"OK")){w->step++;w->phase=COMMAND;return;}
 if(w->phase==WAIT_SEND&&!strcmp(s,"SEND OK")){
  uint32_t elapsed=w->now-w->diag.send_started_ms;
  w->diag.last_send_ms=elapsed;if(elapsed>w->diag.max_send_ms)w->diag.max_send_ms=elapsed;
  w->diag.send_batches++;w->diag.send_bytes+=w->tx_len;
  w->phase=LISTEN;w->tx_pending=0;w->tx_len=0;w->ops.sent();
 }
}
static uint8_t ipd(WifiCore *w){
 unsigned i=5,id=0,length=0,digits=0;
 if(w->line_len<8||memcmp(w->line,"+IPD,",5))return 0;
 if(w->line[i]<'0'||w->line[i]>'4'||w->line[++i]!=',')return 0;
 id=(unsigned)(w->line[5]-'0');i++;
 for(;i<w->line_len;i++){
  unsigned char c=(unsigned char)w->line[i];if(c<'0'||c>'9'||++digits>4)return 0;
  length=length*10u+c-'0';
 }
 if(!digits||length>4096)return 0;
 w->ipd_left=(uint16_t)length;w->ipd_owner=(uint8_t)id;w->line_len=0;return 1;
}
void WifiCore_Byte(WifiCore *w,uint8_t b){
 if(w->phase==RESET_LOW||w->phase==BOOT_WAIT)return;
 if(w->ipd_left){
  w->ipd_left--;if(w->announced&&w->connected&&w->ipd_owner==w->owner)w->ops.received(b);return;
 }
 if(b==':'&&w->line_len>=5&&!memcmp(w->line,"+IPD,",5)){
  if(!ipd(w))WifiCore_FaultReason(w,w->now,WIFI_FAULT_IPD);return;
 }
 if(b=='>'&&w->phase==WAIT_PROMPT){
  w->phase=SEND_PAYLOAD;w->deadline=w->now+1000;w->line_len=0;return;
 }
 if(b==' '&&!w->line_len)return; /* ESP prompt may include a trailing space; never trim IPD binary. */
 if(b=='\r')return;
 if(b=='\n'){if(w->line_len)line(w);return;}
 if(w->line_len>=sizeof(w->line)-1){WifiCore_FaultReason(w,w->now,WIFI_FAULT_LINE_OVERFLOW);return;}
 w->line[w->line_len++]=(char)b;
}
void WifiCore_Receive(WifiCore *w,uint8_t b,uint32_t received_ms,uint32_t now){
 w->now=now;
 /* Complete replies must have reached the UART callback before the existing
  * deadline. Late bytes never rescue an expired transaction. Wrap-safe <2^31. */
 if(waiting(w)&&(int32_t)(received_ms-w->deadline)>=0){timeout(w,now);return;}
 WifiCore_Byte(w,b);
}
uint8_t WifiCore_Send(WifiCore *w,const uint8_t *p,uint16_t n){
 if(!p||!n||n>WIFI_FRAME_MAX||!w->announced||!w->connected||w->phase!=LISTEN||w->tx_pending)return 0;
 memcpy(w->tx,p,n);w->tx_len=n;w->tx_pending=1;return 1;
}
