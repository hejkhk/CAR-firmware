/* 103-2 v1.0.2: six-node acquisition and OTA. Mechanical commissioning is
 * deliberately fail-closed: no joint conversion, homing or motion is armed.
 * Read-only raw commands cannot bypass the physical-parameter interlock. */
#include "main.h"
#include "arm_node.h"
#include "arm_motor.h"
#include "vehicle_wire.h"
#include "pps_capture.h"
#include "ota_health.h"
#include <string.h>
extern CAN_HandleTypeDef hcan;
extern UART_HandleTypeDef huart1;
extern TIM_HandleTypeDef htim2;
static uint64_t boot_id,last_host,debug_until,tx_started,next_query,deadline,last_loop;
static uint8_t dma_rx[256],uart_ring[1024],tx[272],reply[96];
static volatile uint16_t uh,ut,dp;
static volatile uint8_t tx_busy,uart_error,stop_pending;
static uint8_t reply_len,reply_seq,host_lost,debug_mode,query_node=1,slow_node=1,slow_index,fast_turn;
static uint8_t echo_node=1,stop_node=1,waiting,expect_node,expect_fn,raw_wait,raw_seq,raw_node,raw_fn;
static uint8_t assembled[64],used,expected;
static uint32_t reply_can,record_seq,uart_errors,telemetry_drops,timeouts;
static volatile uint32_t can_errors;
static uint64_t query_started_us,fragment_us,node_quarantine_until[6];
static uint8_t raw_reply[96],raw_reply_len,raw_reply_seq;
static uint64_t system_at[6];
static uint8_t system_data[6][46];
static VW_Parser parser;
static VW_Message message;
typedef struct {uint64_t us;uint32_t id;uint8_t n,p[8];} CanRx;
static CanRx cr[32];static volatile uint8_t ch,ct;
typedef struct {uint8_t n,p[96];} Record;
static Record records[12];static uint8_t rh,rt;
static uint32_t lock(void){uint32_t k=__get_PRIMASK();__disable_irq();return k;}
static void unlock(uint32_t k){if(!k)__enable_irq();}
/* ISR 与前台共享计数：volatile 不能保护 read-modify-write。 */
static void can_error(void){uint32_t k=lock();can_errors++;unlock(k);}
static uint8_t home_bits(void){
 static const uint16_t pins[6]={GPIO_PIN_0,GPIO_PIN_1,GPIO_PIN_10,GPIO_PIN_11,GPIO_PIN_12,GPIO_PIN_13};
 unsigned i;uint8_t b=0;for(i=0;i<6;i++)if(HAL_GPIO_ReadPin(GPIOB,pins[i])==GPIO_PIN_RESET)b|=(uint8_t)(1u<<i);return b;
}
static int emit(uint8_t cmd,uint8_t seq,const uint8_t *p,uint16_t n,uint64_t now){
 uint16_t size;if(tx_busy)return 0;size=VW_Encode(tx,cmd,seq,p,n);tx_busy=1;tx_started=PpsCapture_NowUs();(void)now;
 if(HAL_UART_Transmit_DMA(&huart1,tx,size)!=HAL_OK){tx_busy=0;uart_error=1;return 0;}return 1;
}
static void ack(uint8_t seq,uint8_t sub,uint8_t status,uint8_t n){reply_seq=seq;reply[0]=status;reply[1]=sub;reply_len=n;}
/* 异步 CAN 查询完成与普通 BUSY/STOP ACK 各有一个槽，禁止互相覆盖。 */
static void raw_ack(uint8_t status,uint8_t n){raw_reply_seq=raw_seq;raw_reply[0]=status;raw_reply[1]=0x20;raw_reply_len=n;}
static void promote_raw(void){if(!reply_len&&raw_reply_len){memcpy(reply,raw_reply,raw_reply_len);reply_len=raw_reply_len;reply_seq=raw_reply_seq;raw_reply_len=0;}}
static void stop_all(void){
 (void)HAL_CAN_AbortTxRequest(&hcan,CAN_TX_MAILBOX0|CAN_TX_MAILBOX1|CAN_TX_MAILBOX2);
 waiting=0;used=0;stop_node=1;
 if(raw_wait){raw_ack(2,2);raw_wait=0;}
}
static int send_can(uint8_t node,uint8_t fn,uint64_t now){
 CAN_TxHeaderTypeDef h={0};uint32_t mb;uint8_t p[8];
 now=PpsCapture_NowUs();
 /* 无事务 ID 的电机协议在超时后隔离该节点 250ms，STOP 不受隔离阻挡。 */
 if(fn!=0xFC&&now<node_quarantine_until[node-1])return 0;
 if(HAL_CAN_GetTxMailboxesFreeLevel(&hcan)==0)return 0;
 h.IDE=CAN_ID_EXT;h.ExtId=0x1000;h.RTR=CAN_RTR_DATA;h.DLC=ArmMotor_Command(p,node,fn);
 if(HAL_CAN_AddTxMessage(&hcan,&h,p,&mb)!=HAL_OK){can_error();return 0;}
 expect_node=node;expect_fn=fn;used=expected=0;waiting=1;query_started_us=now;fragment_us=now;deadline=now+40000;return 1;
}
static void record(const uint8_t *p,uint8_t n,uint32_t id,uint64_t us){
 Record *r;uint8_t next=(uint8_t)((rh+1)%12);
 if(next==rt){telemetry_drops++;return;}
 r=&records[rh];r->n=(uint8_t)(32+n);r->p[0]=1;r->p[1]=p[1];r->p[2]=p[2];r->p[3]=n;
 VW_P32(r->p+4,++record_seq);VW_P64(r->p+8,us);VW_P64(r->p+16,boot_id);
 VW_P32(r->p+24,id);VW_P32(r->p+28,telemetry_drops);memcpy(r->p+32,p,n);rh=next;
}
/* 同一查询的 CAN 分片按顺序拼接，并检查节点、功能码、长度与校验和后才形成记录。 */
static void can_receive(const CanRx *c){
 unsigned i;
 if(!waiting||!c->n)return;
 /* 窗口按 ISR 接收时刻校验；及时入队但前台迟处理的回复仍可接受。 */
 if(c->us<query_started_us||c->us>=deadline||(used&&c->us<fragment_us))return;
 fragment_us=c->us;
 /* A transaction owns one complete official reply; fragments must retain ID.
  * Do not scan payload bytes for C5: binary float/integer data may contain it. */
 if(!used){
  if(c->n<3||c->p[0]!=0xC5||c->p[1]!=expect_node||c->p[2]!=expect_fn)return;
  reply_can=c->id;expected=ArmMotor_Length(expect_fn);
 }else if(c->id!=reply_can)return;
 if((unsigned)used+c->n>sizeof(assembled)){used=0;can_error();return;}
 for(i=0;i<c->n;i++)assembled[used++]=c->p[i];
 if(used>=4&&assembled[3]!=1)expected=6;
 if(!expected||used<expected)return;
 if(used!=expected||!ArmMotor_Valid(assembled,used)){used=0;can_error();return;}
 waiting=0;next_query=c->us+5000;
 if(expect_fn==0x31&&used==46&&assembled[3]==1){memcpy(system_data[expect_node-1],assembled,46);system_at[expect_node-1]=c->us;}
 /* 记录采用最后一个分片在本机 CAN 回调中的取时，不等于电机内部的实际采样时刻。 */
 if(debug_mode||expect_fn==0x31)record(assembled,used,c->id,c->us);
 if(raw_wait==1){raw_reply[2]=expect_node;raw_reply[3]=used;memcpy(raw_reply+4,assembled,used);raw_ack(0,(uint8_t)(used+4));raw_wait=0;promote_raw();}
 used=0;
}
/* 只有已知业务命令且长度/参数有效才续在线时间，CRC 正确不代表有效心跳。 */
static int request_valid(const VW_Message *m){
 const uint8_t *p=m->data;
 switch(p[0]){
 case 1:case 3:case 4:case 5:case 0x12:return m->len==1;
 case 2:return m->len==9;
 case 0x14:return m->len==2&&p[1]<=1;
 case 0x13:return m->len==3&&VW_U16(p+1)<=350;
 case 0x10:return m->len==41;
 case 0x11:return m->len==2&&p[1]&&!(p[1]&0xC0);
 case 0x20:return m->len==8&&p[1]>=1&&p[1]<=6&&p[2]==5&&p[4]==p[1]&&ArmMotor_ReadOnly(p+3,5);
 default:return 0;
 }
}
static void request(const VW_Message *m,uint64_t now){
 const uint8_t *p=m->data;uint8_t sub;unsigned i;PpsCaptureSnapshot cap;
 if(m->cmd!=0x50||!m->len||reply_len)return;
 sub=p[0];if(request_valid(m)){last_host=now;host_lost=0;}
 if(sub==0x12&&m->len==1){stop_all();ack(m->seq,sub,0,2);return;}
 if(raw_wait||raw_reply_len){ack(m->seq,sub,4,2);return;}
 memset(reply,0,sizeof(reply));ack(m->seq,sub,1,2);
 if(sub==1&&m->len==1){reply[2]=1;reply[3]=6;VW_P64(reply+4,boot_id);VW_P32(reply+12,0x3F);ack(m->seq,sub,0,16);}
 else if(sub==2&&m->len==9){memcpy(reply+2,p+1,8);VW_P64(reply+10,now);VW_P64(reply+18,PpsCapture_NowUs());ack(m->seq,sub,0,26);}
 else if(sub==3&&m->len==1){
  VW_P64(reply+2,boot_id);VW_P64(reply+10,now);reply[18]=0;
  reply[19]=0x40; /* mechanical parameters not commissioned */
  if(HAL_GPIO_ReadPin(GPIOB,ESTOP_IN_Pin)==GPIO_PIN_RESET)reply[19]|=1;
  if(hcan.ErrorCode&HAL_CAN_ERROR_BOF)reply[19]|=2;
  for(i=0;i<6;i++)if(system_at[i]&&now-system_at[i]<250000)reply[20]|=(uint8_t)(1u<<i);
  reply[21]=6;ack(m->seq,sub,0,70); /* q/dq are invalid while 0x40 is set */
 }else if(sub==4&&m->len==1){
  /* 上报本地捕获边沿、当前时刻与启动代次；跨板时间映射及锁定状态由 407 维护。 */
  PpsCapture_Get(&cap);VW_P64(reply+2,boot_id);VW_P64(reply+10,cap.edge_us);VW_P64(reply+18,cap.now_us);
  VW_P32(reply+26,cap.sequence);VW_P32(reply+30,cap.errors);reply[34]=cap.valid;reply[35]=1;ack(m->seq,sub,0,36);
 }else if(sub==5&&m->len==1){
  VW_P64(reply+2,boot_id);VW_P32(reply+10,0x010002);VW_P32(reply+14,can_errors);VW_P32(reply+18,uart_errors);
  VW_P32(reply+22,timeouts);VW_P32(reply+26,telemetry_drops);reply[30]=home_bits();reply[31]=debug_mode;reply[32]=0;
  ack(m->seq,sub,0,33);
 }else if(sub==0x14&&m->len==2&&p[1]<=1){debug_mode=p[1];debug_until=now+2000000;ack(m->seq,sub,0,2);}
 else if(sub==0x13&&m->len==3&&VW_U16(p+1)<=350){ack(m->seq,sub,0,2);}
 /* 机械参数尚未标定：运动及回零请求保持拒绝；下面的原始透传也只允许查询白名单。 */
 else if(sub==0x10||sub==0x11){ack(m->seq,sub,2,2);}
 else if(sub==0x20&&m->len>=8&&p[1]>=1&&p[1]<=6&&p[2]==m->len-3&&p[4]==p[1]){
  if(!ArmMotor_ReadOnly(p+3,p[2])){ack(m->seq,sub,2,2);return;}
  if(now<node_quarantine_until[p[1]-1]){ack(m->seq,sub,4,2);return;}
  if(waiting){raw_wait=2;raw_seq=m->seq;raw_node=p[1];raw_fn=p[5];reply_len=0;return;}
  if(send_can(p[1],p[5],now)){raw_wait=1;raw_seq=m->seq;reply_len=0;}else ack(m->seq,sub,4,2);
 }
}
void ArmNode_Init(void){
 CAN_FilterTypeDef f={0};uint32_t epoch;
 OtaHealth_Init(); /* initializes DWT before the TIM1 clock is established */
 CoreDebug->DEMCR|=CoreDebug_DEMCR_TRCENA_Msk;DWT->CTRL|=DWT_CTRL_CYCCNTENA_Msk;PpsCapture_Init();
 __HAL_RCC_PWR_CLK_ENABLE();__HAL_RCC_BKP_CLK_ENABLE();HAL_PWR_EnableBkUpAccess();
 epoch=(BKP->DR1&0xFFFFu)|((BKP->DR2&0xFFFFu)<<16);epoch++;if(!epoch)epoch=1;
 BKP->DR1=epoch&0xFFFFu;BKP->DR2=epoch>>16;
 boot_id=((uint64_t)(*(volatile uint32_t *)0x1FFFF7E8u^*(volatile uint32_t *)0x1FFFF7ECu)<<32)|epoch;
 f.FilterBank=0;f.FilterMode=CAN_FILTERMODE_IDMASK;f.FilterScale=CAN_FILTERSCALE_32BIT;
 f.FilterFIFOAssignment=CAN_FILTER_FIFO0;f.FilterActivation=ENABLE;
 if(HAL_CAN_ConfigFilter(&hcan,&f)!=HAL_OK||HAL_CAN_Start(&hcan)!=HAL_OK)Error_Handler();
 if(HAL_CAN_ActivateNotification(&hcan,CAN_IT_RX_FIFO0_MSG_PENDING|CAN_IT_RX_FIFO0_OVERRUN|CAN_IT_BUSOFF|CAN_IT_ERROR)!=HAL_OK)Error_Handler();
 if(HAL_UARTEx_ReceiveToIdle_DMA(&huart1,dma_rx,sizeof(dma_rx))!=HAL_OK)uart_error=1;
 last_host=last_loop=PpsCapture_NowUs();stop_pending=1;
 if(HAL_TIM_Base_Start_IT(&htim2)!=HAL_OK)Error_Handler();
}
/* 跳过隔离节点只推进对应扫描游标；邮箱忙/HAL失败仍保留健康节点重试。 */
static void advance_scan(void){
 if(debug_mode&&fast_turn){if(++slow_node>6){slow_node=1;slow_index=(uint8_t)((slow_index+1)%ARM_QUERY_COUNT);}}
 else {if(++query_node>6)query_node=1;}
}
static void scan_background(void){
 unsigned budget;uint8_t node,fn;uint64_t now;
 for(budget=0;budget<6;budget++){
  now=PpsCapture_NowUs();
  if(debug_mode&&fast_turn){node=slow_node;fn=arm_queries[slow_index];}
  else {node=query_node;fn=0x31;}
  if(now<node_quarantine_until[node-1]){advance_scan();continue;}
  if(send_can(node,fn,now)){advance_scan();fast_turn^=1;}
  return;
 }
 /* 六节点均隔离：有界返回并等待，不忙转，也不阻塞UART/STOP/OTA。 */
 next_query=PpsCapture_NowUs()+5000;
 if(debug_mode)fast_turn^=1;
}
void ArmNode_Process(void){
 uint64_t now=PpsCapture_NowUs();unsigned budget=512;CanRx c;
 if(now-last_loop>50000)stop_pending=1;last_loop=now;
 if(stop_pending){uint32_t k=lock();stop_pending=0;unlock(k);stop_all();}
 if(uart_error||(tx_busy&&now-tx_started>100000)){
  uint32_t k;stop_all();uart_errors++;
  if(HAL_UART_Abort(&huart1)==HAL_OK){
   k=lock();uh=ut=dp=0;uart_error=0;tx_busy=0;unlock(k);memset(&parser,0,sizeof(parser));reply_len=raw_reply_len=0;
   if(HAL_UARTEx_ReceiveToIdle_DMA(&huart1,dma_rx,sizeof(dma_rx))!=HAL_OK)uart_error=1;
  }
 }
 if(now-last_host>350000){debug_mode=0;debug_until=0;if(!host_lost){host_lost=1;stop_all();}}
 if(now>=debug_until)debug_mode=0;
 while(budget--&&ut!=uh&&!reply_len){uint8_t b=uart_ring[ut];ut=(uint16_t)((ut+1)%sizeof(uart_ring));if(VW_Feed(&parser,b,&message))request(&message,PpsCapture_NowUs());}
 now=PpsCapture_NowUs();
 if(now-last_host>350000){debug_mode=0;debug_until=0;if(!host_lost){host_lost=1;stop_all();}}
 if(now>=debug_until)debug_mode=0;
 budget=32;while(budget--&&ct!=ch){c=cr[ct];ct=(uint8_t)((ct+1)%32);can_receive(&c);}
 now=PpsCapture_NowUs();
 if(waiting&&now>=deadline){
  node_quarantine_until[expect_node-1]=now+250000;
  waiting=0;used=0;timeouts++;next_query=now+5000;
  (void)HAL_CAN_AbortTxRequest(&hcan,CAN_TX_MAILBOX0|CAN_TX_MAILBOX1|CAN_TX_MAILBOX2);
  if(raw_wait==1){raw_ack(7,2);raw_wait=0;}
 }
 now=PpsCapture_NowUs();
 if(!waiting&&now>=next_query){
  if(stop_node<=6){if(send_can(stop_node,0xFC,now))stop_node++;}
  else if(raw_wait==2){
   /* 后台查询刚超时且原始请求指向同节点：立即返回 BUSY，不让 UART 等待250ms隔离期。 */
   if(now<node_quarantine_until[raw_node-1]){raw_ack(4,2);raw_wait=0;}
   else if(send_can(raw_node,raw_fn,now))raw_wait=1;
  }
  else if(echo_node<=6){
   /* 启动echo也跳过隔离项，否则进入正式扫描前仍可能卡住。 */
   while(echo_node<=6&&PpsCapture_NowUs()<node_quarantine_until[echo_node-1])echo_node++;
   if(echo_node<=6&&send_can(echo_node,0x6F,now))echo_node++;
  }
  else scan_background();
 }
 promote_raw();
 now=PpsCapture_NowUs();
 if(reply_len){if(emit(0xD0,reply_seq,reply,reply_len,now))reply_len=0;}
 else if(rt!=rh){Record *r=&records[rt];if(emit(0xD1,0,r->p,r->n,now))rt=(uint8_t)((rt+1)%12);}
 /* 本层仅轮询 OTA 试运行健康确认和喂狗；镜像校验、切换与回滚由 OTA/Bootloader 层负责。 */
 OtaHealth_Poll();
}
void HAL_UARTEx_RxEventCallback(UART_HandleTypeDef *h,uint16_t n){
 uint16_t i,next;if(h!=&huart1||n>sizeof(dma_rx))return;
 if(HAL_UARTEx_GetRxEventType(h)==HAL_UART_RXEVENT_IDLE&&n==sizeof(dma_rx))return;
 i=dp;while(i!=n){if(i==sizeof(dma_rx)){i=0;if(n==sizeof(dma_rx))break;}
 next=(uint16_t)((uh+1)%sizeof(uart_ring));if(next==ut){uart_error=1;break;}uart_ring[uh]=dma_rx[i++];__DMB();uh=next;}
 dp=n==sizeof(dma_rx)?0:n;
}
void HAL_UART_TxCpltCallback(UART_HandleTypeDef *h){if(h==&huart1)tx_busy=0;}
void HAL_UART_ErrorCallback(UART_HandleTypeDef *h){if(h==&huart1)uart_error=1;}
/* 限位或急停中断只置停止标志，主循环再中止待发 CAN 并逐节点发送停止请求；并非硬件断能。 */
void HAL_GPIO_EXTI_Callback(uint16_t pin){(void)pin;stop_pending=1;}
void HAL_CAN_RxFifo0MsgPendingCallback(CAN_HandleTypeDef *h){
 unsigned budget=3;CAN_RxHeaderTypeDef header;uint8_t p[8],next;
 while(budget--&&HAL_CAN_GetRxFifoFillLevel(h,CAN_RX_FIFO0)){
  if(HAL_CAN_GetRxMessage(h,CAN_RX_FIFO0,&header,p)!=HAL_OK){can_error();break;}
  if(header.RTR!=CAN_RTR_DATA||header.DLC>8)continue;
  next=(uint8_t)((ch+1)%32);if(next==ct){can_error();continue;}
  cr[ch].us=PpsCapture_NowUs();cr[ch].id=header.IDE==CAN_ID_EXT?header.ExtId:header.StdId;
  cr[ch].n=(uint8_t)header.DLC;memcpy(cr[ch].p,p,8);__DMB();ch=next;
 }
}
void HAL_CAN_ErrorCallback(CAN_HandleTypeDef *h){(void)h;can_error();stop_pending=1;}
