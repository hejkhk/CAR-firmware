#include "arm_link.h"
#include "ota_node.h"
#include "pps_core.h"
#include "pps_output.h"
#include "vehicle_wire.h"
#include "vehicle_time.h"
#include "vehicle_app.h"
#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#include <string.h>
extern UART_HandleTypeDef huart2;
typedef struct { uint16_t n; uint8_t p[72]; } ArmRequest;
static StaticQueue_t queue_cb;
static uint8_t queue_mem[8*sizeof(ArmRequest)];
static QueueHandle_t requests;
static uint8_t dma_rx[256],rx_ring[2048],tx[272];
static volatile uint16_t head,tail;
static uint16_t dma_pos;
static volatile uint8_t tx_busy,recover=1,stop_requested;
static uint64_t retry_us,next_discover,next_sync,next_poll,started_us;
static uint64_t last_sync_us,next_lease_us;
static uint8_t seq,pending,good_sync,ota_was_active;
static uint8_t pending_seq;
static uint32_t pending_token;
static uint8_t pending_node, pending_function, pending_home_mask;
static uint8_t raw_data[80];
static uint16_t raw_length;
static ArmLink_Status status,published_status;
static uint64_t published_sync_us;
static float lower[6],upper[6];
typedef struct { uint16_t n; uint8_t p[116]; } ArmTelemetry;
static StaticQueue_t telemetry_cb;
static uint8_t telemetry_mem[16*sizeof(ArmTelemetry)];
static QueueHandle_t telemetry_queue;
static PpsFit arm_pps;
static PpsOutputSnapshot pps_query;
static uint32_t pps_queried, telemetry_seq, telemetry_drops;
static uint64_t next_mode, last_local_sync;
static volatile uint8_t desired_debug;
static VW_Parser parser;
static VW_Message message;
static uint32_t lock(void) { uint32_t k=__get_PRIMASK(); __disable_irq(); return k; }
static void unlock(uint32_t k) { if(!k) __enable_irq(); }
/* 离线/重启时同时撤销时钟、回零与待发请求，避免新节点继承旧节点的控制或时间状态。 */
static void offline(void) {
 status.online=0; status.synced=0; status.homed=0; good_sync=0;
 status.pps_source=0;status.fresh_mask=0;status.configured=0;status.node_debug=0;
 PpsFit_Reset(&arm_pps);pps_queried=0;telemetry_seq=0;last_local_sync=0;next_mode=0;
 if(telemetry_queue)xQueueReset(telemetry_queue);
 if(requests) xQueueReset(requests);
}
void ArmLink_Init(void) { requests=xQueueCreateStatic(8,sizeof(ArmRequest),queue_mem,&queue_cb); configASSERT(requests);
 telemetry_queue=xQueueCreateStatic(16,sizeof(ArmTelemetry),telemetry_mem,&telemetry_cb);configASSERT(telemetry_queue); }
void ArmLink_SetDebug(uint8_t enabled){desired_debug=enabled?1:0;}
uint16_t ArmLink_ReadTelemetry(uint8_t *p){ArmTelemetry t;if(xQueueReceive(telemetry_queue,&t,0)!=pdPASS)return 0;memcpy(p,t.p,t.n);return t.n;}
uint16_t ArmLink_Diagnostics(uint8_t *p){uint32_t k=lock();
 p[0]=1;p[1]=published_status.pps_source;p[2]=published_status.fresh_mask;p[3]=0;VW_P32(p+4,published_status.pps_accepted);VW_P32(p+8,published_status.pps_rejected);
 VW_P32(p+12,(uint32_t)published_status.pps_rate);VW_P32(p+16,(uint32_t)published_status.pps_residual);VW_P32(p+20,telemetry_drops);
 VW_P32(p+24,published_status.node_errors);VW_P32(p+28,published_status.node_timeouts);VW_P32(p+32,published_status.node_drops);
 p[36]=published_status.home_inputs;p[37]=published_status.node_debug;p[38]=published_status.configured;p[39]=0;VW_P32(p+40,published_status.version);
 if(!published_status.online||!published_status.synced||VehicleTime_NowUs()-published_sync_us>=2000000)p[1]=0;
 if(!published_status.online||VehicleTime_NowUs()-published_status.received_us>150000)p[2]=0;
 unlock(k);return 44; }
void ArmLink_GetStatus(ArmLink_Status *out) { uint32_t k=lock(); *out=published_status;
 if(VehicleTime_NowUs()-published_status.received_us>150000){out->homed=0;out->fresh_mask=0;}
 if(VehicleTime_NowUs()-published_sync_us>2000000)out->synced=0;
 unlock(k); }
void ArmLink_ClearLimits(void) { status.limits_valid=0; }
uint8_t ArmLink_SetLimits(const float *lo,const float *hi) {
 unsigned i; uint32_t k;
 for(i=0;i<6;i++) if(!VW_Finite(lo[i])||!VW_Finite(hi[i])||lo[i]>=hi[i]||lo[i]<-12.566371f||hi[i]>12.566371f) return APP_INVALID;
 k=lock(); memcpy(lower,lo,24); memcpy(upper,hi,24); status.limits_valid=1; unlock(k); return APP_OK;
}
uint8_t ArmLink_Target(uint32_t token,uint64_t execute_us,uint32_t duration_ms,const float *q) {
 ArmRequest r; ArmLink_Status s; unsigned i; uint64_t now=VehicleTime_NowUs();
 ArmLink_GetStatus(&s);
 if(!s.configured)return APP_LOCKED;
 if(!s.online||!s.synced||s.homed!=0x3F||s.faults||now-s.received_us>150000) return APP_NOT_READY;
 if(!s.limits_valid||!VW_JointsValid(q,lower,upper)||!token||duration_ms<20||duration_ms>10000||execute_us<now+50000||execute_us>now+500000) return APP_INVALID;
 r.n=41; r.p[0]=0x10; VW_P32(r.p+1,token); VW_P64(r.p+5,execute_us); VW_P32(r.p+13,duration_ms);
 for(i=0;i<6;i++) VW_PF32(r.p+17+i*4,q[i]);
 return xQueueSend(requests,&r,0)==pdPASS?APP_OK:APP_BUSY;
}
uint8_t ArmLink_Home(uint8_t mask) {
 ArmRequest r; ArmLink_Status s; ArmLink_GetStatus(&s);
 if(!s.online) return APP_OFFLINE; if(!s.configured)return APP_LOCKED; if(!mask||(mask&0xC0)) return APP_INVALID;
 r.n=2; r.p[0]=0x11; r.p[1]=mask;
 return xQueueSend(requests,&r,0)==pdPASS?APP_OK:APP_BUSY;
}
void ArmLink_Stop(void) { stop_requested=1; }
uint8_t ArmLink_Raw(uint8_t node,const uint8_t *p,uint8_t n) {
 ArmRequest r; unsigned i;uint8_t sum=0;
 if(!status.online) return APP_OFFLINE;
 if(node<1||node>6||n<5||n>64||p[0]!=0xC5||p[1]!=node||p[n-1]!=0x5C) return APP_INVALID;
 for(i=0;i<n-2u;i++) sum=(uint8_t)(sum+p[i]);
 if(sum!=p[n-2]) return APP_INVALID;
 if(n!=5||!((p[2]>=0x20&&p[2]<=0x32)||p[2]==0x94||p[2]==0x96))return APP_LOCKED;
 r.n=n+3;r.p[0]=0x20;r.p[1]=node;r.p[2]=n;memcpy(r.p+3,p,n);
 return xQueueSend(requests,&r,0)==pdPASS?APP_OK:APP_BUSY;
}
uint16_t ArmLink_ReadRaw(uint8_t *out) { uint32_t k=lock();uint16_t n=raw_length;memcpy(out,raw_data,n);unlock(k);return n; }
static int send_request(const uint8_t *p,uint16_t n,uint64_t now) {
 uint16_t len;
 if(tx_busy) return 0;
 seq++; len=VW_Encode(tx,0x50,seq,p,n); tx_busy=1;
 if(HAL_UART_Transmit_DMA(&huart2,tx,len)!=HAL_OK) { tx_busy=0; return 0; }
 pending=p[0]; pending_seq=seq; started_us=now;
 pending_token=(pending==0x10)?VW_U32(p+1):0;
 if(pending==0x20) { pending_node=p[1];pending_function=p[5]; }
 if(pending==0x11) pending_home_mask=p[1];
 return 1;
}
/* local 属于 103-2，now 属于 F407；返回 0=无有效映射、1=UART 粗对时、2=PPS 拟合。
 * 不用本机接收时间伪装源时间；时间模型超龄或映射到未来时保持无效。 */
static uint8_t map_time(uint64_t local,uint64_t now,uint64_t *mapped){
 int64_t coarse;
 if(!status.synced||now<last_sync_us||now-last_sync_us>=2000000||local>0x1FFFFFFFFFFFFFFFULL)return 0;
 if(PpsFit_Locked(&arm_pps,now)){if(!PpsFit_Map(&arm_pps,local,now,mapped))return 0;return *mapped<=now?2:0;}
 coarse=(int64_t)local-status.offset_us;if(coarse<=0||(uint64_t)coarse>now)return 0;*mapped=(uint64_t)coarse;return 1;
}
static void motor_telemetry(const VW_Message *m,uint64_t now){
 const uint8_t *p=m->data,*raw=p+32;uint8_t n,source,sum=0;uint64_t mapped=0;uint32_t sequence;unsigned i;ArmTelemetry t;
 if(!status.online||m->len<38||p[0]!=1||p[1]<1||p[1]>6||VW_U64(p+16)!=status.boot_id)return;
 n=p[3];if(n<6||n>64||m->len!=32u+n||raw[0]!=0xC5||raw[1]!=p[1]||raw[2]!=p[2]||raw[n-1]!=0x5C)return;
 for(i=0;i<n-2u;i++)sum=(uint8_t)(sum+raw[i]);if(sum!=raw[n-2])return;
 sequence=VW_U32(p+4);if(telemetry_seq&&(int32_t)(sequence-telemetry_seq)<=0){status.rejected++;return;}telemetry_seq=sequence;
 source=map_time(VW_U64(p+8),now,&mapped);if(source&&now-mapped>250000){source=0;mapped=0;}
 memset(&t,0,sizeof(t));t.n=(uint16_t)(52+n);t.p[0]=6;t.p[1]=1;t.p[2]=source;t.p[3]=n;t.p[4]=p[1];t.p[5]=p[2];
 /* 分别保留源记录序号/启动身份、103-2 时刻、映射时刻、F407 接收时刻，供 PC 分辨时钟域。 */
 VW_P32(t.p+8,sequence);VW_P64(t.p+12,status.boot_id);VW_P64(t.p+20,VW_U64(p+8));VW_P64(t.p+28,source?mapped:0);
 VW_P64(t.p+36,now);VW_P32(t.p+44,VW_U32(p+24));VW_P32(t.p+48,VW_U32(p+28));memcpy(t.p+52,raw,n);
 if(xQueueSend(telemetry_queue,&t,0)!=pdPASS)telemetry_drops++;
}
static void receive(const VW_Message *m,uint64_t now) {
 const uint8_t *p=m->data; int64_t offset,delta; uint64_t a,b,span,elapsed,boot; unsigned i;
 if(m->cmd==0xD1){motor_telemetry(m,now);return;}
 if(!pending||m->seq!=pending_seq||m->cmd!=0xD0||m->len<2||p[1]!=pending) { status.rejected++; return; }
 /* UART 接收环无逐帧 ISR 时戳：此处采用解析完成期限，不让迟包续在线。 */
 if(now<started_us||now-started_us>100000){status.rejected++;return;}
 if(p[0]!=0) {
  if(m->len!=2) { status.rejected++; return; }
  status.result=p[0]; pending=0; return;
 }
 if(pending==1) {
  if(m->len!=16||p[2]!=1||p[3]!=6||VW_U64(p+4)==0||(VW_U32(p+12)&7)!=7) { status.rejected++; return; }
  boot=VW_U64(p+4);
  if(status.boot_id!=boot) { offline(); status.boot_id=boot; stop_requested=1; }
  status.online=1; next_discover=now+1000000;
 } else if(pending==2) {
  if(m->len!=26||VW_U64(p+2)!=started_us) { status.rejected++; return; }
  a=VW_U64(p+10); b=VW_U64(p+18); elapsed=now-started_us;
  if(a>0x1FFFFFFFFFFFFFFFULL||b>0x1FFFFFFFFFFFFFFFULL||started_us>0x1FFFFFFFFFFFFFFFULL||
     b<a||b-a>elapsed||elapsed>150000) { status.rejected++; return; }
  if(last_local_sync&&a<last_local_sync){offline();next_discover=now;pending=0;return;}last_local_sync=a;
  /* 四时间戳扣除节点内部处理耗时后估算链路往返时间；offset 为 103-2 减 F407。 */
  span=elapsed-(b-a);
  offset=(int64_t)a-(int64_t)started_us-(int64_t)(span/2);
  delta=offset-status.offset_us;
  /* RTT 超过 5 ms 或偏移跳变超过 2 ms 就重新预热，三个合格样本后才宣布粗同步有效。 */
  if(span>5000||(good_sync&& (delta>2000||delta< -2000))) { status.synced=0; good_sync=0; status.rejected++; }
  else { status.offset_us=offset; status.rtt_us=(uint32_t)span; if(good_sync<3) good_sync++; status.synced=good_sync>=3; last_sync_us=now; }
  next_sync=now+(status.synced?1000000:100000);
 } else if(pending==3) {
  if(m->len!=70||VW_U64(p+2)!=status.boot_id||p[21]!=6||(p[18]&0xC0)) { status.rejected++; return; }
  for(i=0;i<12;i++) if(!VW_Finite(VW_F32(p+22+i*4))) { status.rejected++; return; }
  a=VW_U64(p+10); offset=status.offset_us;
  if(a>0x7FFFFFFFFFFFFFFFULL) { status.rejected++; return; }
  delta=(int64_t)a-offset;
  if(status.synced&&(delta<0||(uint64_t)delta>now||now-(uint64_t)delta>150000)) { status.rejected++; return; }
  {uint64_t mapped=0;uint8_t source=map_time(a,now,&mapped);status.sample_us=source?mapped:0;}
  status.fresh_mask=p[20];
 status.received_us=now; status.homed=p[18]; status.faults=p[19];
  for(i=0;i<6;i++) { status.q[i]=VW_F32(p+22+i*4); status.dq[i]=VW_F32(p+46+i*4); }
 } else if(pending==4) {
  PpsOutputSnapshot current;uint64_t edge,module_now;int64_t distance;
  if(m->len!=36||VW_U64(p+2)!=status.boot_id||p[35]!=1){status.rejected++;return;}
  PpsOutput_Get(&current);edge=VW_U64(p+10);module_now=VW_U64(p+18);
  distance=(int64_t)edge-(int64_t)pps_query.edge_us-status.offset_us;
  if(!status.synced||p[34]!=1||!current.valid||current.sequence!=pps_query.sequence||current.faults!=pps_query.faults||
     edge>module_now||module_now-edge>250000||now<pps_query.edge_us||now-pps_query.edge_us>250000||distance< -10000||distance>10000){arm_pps.count=0;arm_pps.rejected++;}
  else (void)PpsFit_Add(&arm_pps,edge,pps_query.edge_us,VW_U32(p+26),pps_query.sequence,now);
 } else if(pending==5) {
  if(m->len!=33||VW_U64(p+2)!=status.boot_id){status.rejected++;return;}
  status.version=VW_U32(p+10);status.node_errors=VW_U32(p+14)+VW_U32(p+18);status.node_timeouts=VW_U32(p+22);status.node_drops=VW_U32(p+26);
  status.home_inputs=p[30];status.node_debug=p[31];status.configured=p[32];
 } else if(pending==0x14) {if(m->len!=2){status.rejected++;return;}
 } else if(pending==0x10) {
  if(m->len!=6||VW_U32(p+2)!=pending_token) { status.rejected++; return; }
  status.last_token=pending_token;
 } else if(pending==0x20) {
  uint8_t sum=0;
  if(m->len<9||p[2]!=pending_node||p[3]<5||p[3]>64||m->len!=4u+p[3]||
     p[4]!=0xC5||p[5]!=pending_node||p[6]!=pending_function||p[m->len-1]!=0x5C) { status.rejected++; return; }
  for(i=4;i<m->len-2u;i++) sum=(uint8_t)(sum+p[i]);
  if(sum!=p[m->len-2]) { status.rejected++; return; }
  VW_P64(raw_data,now);memcpy(raw_data+8,p,m->len);raw_length=m->len+8;
 } else if(pending==0x11) { if(m->len!=3||p[2]!=pending_home_mask) { status.rejected++; return; } }
 else if(pending==0x12) { if(m->len!=2) { status.rejected++; return; } }
 else if(pending==0x13) { if(m->len!=2) { status.rejected++; return; } }
 status.result=0; pending=0;
}
void ArmLink_Process(void) {
 uint64_t now=VehicleTime_NowUs(); PpsOutputSnapshot output;static uint64_t next_diagnostics; unsigned budget=512; uint8_t p[16]; ArmRequest r;
 {uint32_t k=lock();published_status=status;published_sync_us=last_sync_us;unlock(k);}
 if(OtaNode_Owns(2)){ota_was_active=1;offline();return;}
 PpsOutput_Get(&output);
 if(arm_pps.count&&(!output.valid||output.faults!=pps_query.faults)){arm_pps.count=0;arm_pps.rejected++;}
 status.pps_source=status.synced?(PpsFit_Locked(&arm_pps,now)?2:1):0;
 status.pps_accepted=arm_pps.accepted;status.pps_rejected=arm_pps.rejected;status.pps_rate=arm_pps.rate_ppb;status.pps_residual=arm_pps.residual_us;
 if(ota_was_active){ota_was_active=0;recover=1;retry_us=now;offline();}
 if(recover && now>=retry_us) {
  offline(); pending=0;
  if(recover==1) {
   if(HAL_UART_AbortReceive(&huart2)!=HAL_OK||HAL_UART_AbortTransmit(&huart2)!=HAL_OK) { retry_us=now+10000; return; }
   tx_busy=0; dma_pos=0; head=tail=0; memset(&parser,0,sizeof(parser)); recover=2;
  }
  if(HAL_UARTEx_ReceiveToIdle_DMA(&huart2,dma_rx,sizeof(dma_rx))!=HAL_OK) { retry_us=now+10000; return; }
  recover=0; next_discover=now;
 }
 if(recover) return;
 while(budget--&&tail!=head) {
  uint8_t byte=rx_ring[tail]; tail=(uint16_t)((tail+1)%sizeof(rx_ring));
  if(VW_Feed(&parser,byte,&message)) receive(&message,VehicleTime_NowUs());
 }
 /* 解析可能刚更新 last_sync_us，刷新时钟后再判断有效期，避免无符号下溢。 */
 now=VehicleTime_NowUs();
 if(stop_requested) {
  xQueueReset(requests); status.homed=0;
  /* Never reuse the DMA TX buffer until HAL confirms abort completion. */
  if(tx_busy&&HAL_UART_AbortTransmit(&huart2)!=HAL_OK) return;
  tx_busy=0; pending=0; p[0]=0x12;
  if(send_request(p,1,now)) stop_requested=0;
  return;
 }
 if(pending&&now-started_us>100000) {
  status.timeouts++; pending=0; offline(); next_discover=now+100000;
  if(tx_busy) { recover=1;retry_us=now+10000;return; }
 }
 if(status.synced&&(now<last_sync_us||now-last_sync_us>2000000)) { status.synced=0; good_sync=0; }
 if(pending||tx_busy) return;
 if(!status.online||now>=next_discover) { p[0]=1; (void)send_request(p,1,now); return; }
 if(VehicleApp_LeaseActive()&&now>=next_lease_us) {
  p[0]=0x13;VW_P16(p+1,350);
  if(send_request(p,3,now)) next_lease_us=now+50000;
  return;
 }
 if(status.synced&&output.valid&&output.sequence!=pps_queried&&now>=output.edge_us+50000&&now<output.edge_us+200000){
  p[0]=4;pps_query=output;if(send_request(p,1,now))pps_queried=output.sequence;return;
 }
 if(now>=next_mode){p[0]=0x14;p[1]=desired_debug;if(send_request(p,2,now))next_mode=now+500000;return;}
 if(now>=next_diagnostics){p[0]=5;if(send_request(p,1,now))next_diagnostics=now+500000;return;}
 if(now>=next_sync) { p[0]=2; VW_P64(p+1,now); (void)send_request(p,9,now); return; }
 /* State freshness cannot be starved by a continuous stream of PC commands. */
 if(now>=next_poll) { p[0]=3; if(send_request(p,1,now)) next_poll=now+20000; return; }
 if(xQueueReceive(requests,&r,0)==pdPASS) {
  if(r.p[0]==0x10) {
   uint64_t execution=VW_U64(r.p+5);
   if(!status.synced||status.homed!=0x3F||status.faults||now-status.received_us>150000||execution<now+10000) { status.result=APP_NOT_READY; return; }
   VW_P64(r.p+5,(uint64_t)((int64_t)execution+status.offset_us));
  }
  if(!send_request(r.p,r.n,now)) status.result=APP_IO_ERROR;
  return;
 }
}
/* DMA 回调只搬运字节到有界环形缓冲；报文解析留在任务中，满环进入恢复而不覆盖未读数据。 */
void ArmLink_RxEvent(UART_HandleTypeDef *h,uint16_t n) {
 uint16_t end,i,next;
 if(n>sizeof(dma_rx)) return;
 if(HAL_UARTEx_GetRxEventType(h)==HAL_UART_RXEVENT_IDLE&&n==sizeof(dma_rx)) return;
 end=n; i=dma_pos;
 while(i!=end) {
  if(i==sizeof(dma_rx)) { i=0; if(end==sizeof(dma_rx)) break; }
  next=(uint16_t)((head+1)%sizeof(rx_ring));
  if(next==tail) { status.rx_errors++; recover=1; break; }
  rx_ring[head]=dma_rx[i++]; head=next;
 }
 dma_pos=(n==sizeof(dma_rx))?0:n;
}
void ArmLink_TxComplete(void) { tx_busy=0; }
void ArmLink_Error(void) { status.rx_errors++; recover=1; }
