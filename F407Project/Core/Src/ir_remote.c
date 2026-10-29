#include "ir_remote.h"
#include <string.h>
static uint8_t between(uint32_t x,uint32_t a,uint32_t b){return x>=a&&x<=b;}
static uint8_t key_for(uint32_t code){
 switch(code){
 case 0x00FF629Du:return IR_FORWARD; /* CH */
 case 0x00FFA857u:return IR_BACKWARD; /* VOL+ */
 case 0x00FF22DDu:return IR_LEFT;     /* PREV */
 case 0x00FFC23Du:return IR_RIGHT;    /* PLAY/PAUSE */
 case 0x00FF02FDu:return IR_STOP;     /* NEXT */
 default:return IR_NONE;
 }
}
void IrDecoder_Init(IrDecoder *d){memset(d,0,sizeof(*d));}
void IrDecoder_Cancel(IrDecoder *d,uint32_t now){
 d->pending_valid=d->stop_pending=d->state=d->last_key=0;
 d->blocked=1;d->edge_us=now;d->have_edge=1;d->level=1;
}
static void publish(IrDecoder *d,uint32_t now,uint8_t repeat){
 uint8_t k;
 if(repeat){
  if(!d->last_key||(uint32_t)(now-d->good_us)>180000u){d->last_key=0;d->errors++;return;}
  k=d->last_key;d->repeats++;
 }else{
  uint8_t a=(uint8_t)(d->word>>24),b=(uint8_t)(d->word>>16);
  uint8_t c=(uint8_t)(d->word>>8),e=(uint8_t)d->word;
  if(a!=0u||b!=0xFFu||(uint8_t)(c^e)!=0xFFu){d->last_key=0;d->errors++;return;}
  d->frames++;d->last_code=d->word;k=key_for(d->word);d->last_key=k;
 }
 d->good_us=now;
 /* Unknown keys break repeat identity and never extend a movement lease. */
 if(!k)return;
 if(k==IR_STOP){
  d->stop_pending=1;d->pending_valid=0;d->pending.at_us=now;
  d->pending.code=d->last_code;d->pending.key=k;d->pending.repeat=repeat;
  d->blocked=1;d->last_key=0;return;
 }
 /* STOP dominates a subsequently received movement until the task consumes it. */
 if(d->blocked||d->stop_pending)return;
 d->pending.at_us=now;d->pending.code=d->last_code;
 d->pending.key=k;d->pending.repeat=repeat;d->pending_valid=1;
}
void IrDecoder_Edge(IrDecoder *d,uint32_t now,uint8_t high){
 uint32_t dt=now-d->edge_us;uint8_t old=d->level;
 high=(uint8_t)(high!=0u);
 if(!d->have_edge){d->have_edge=1;d->edge_us=now;d->level=high;d->state=high?0:1;return;}
 d->edge_us=now;d->level=high;
 /* A release/quiet gap is required after STOP, timeout or rejected start.
  * Neither a held NEC repeat nor NEC2 full-frame repeats can re-arm it. */
 if(dt>IR_RELEASE_US){d->blocked=0;d->last_key=0;d->state=high?0:1;return;}
 if(high==old){d->state=0;d->last_key=0;d->errors++;return;}
 switch(d->state){
 case 0:if(!high)d->state=1;break;
 case 1:if(high&&between(dt,8000u,10000u))d->state=2;else goto invalid;break;
 case 2:
  if(high)goto invalid;
  if(between(dt,3800u,5200u)){d->bits=0;d->word=0;d->state=3;}
  else if(between(dt,1800u,2800u))d->state=6;
  else goto invalid;
  break;
 case 3:if(high&&between(dt,350u,850u))d->state=4;else goto invalid;break;
 case 4:
  if(high)goto invalid;
  d->word<<=1;
  if(between(dt,1200u,2000u))d->word|=1u;
  else if(!between(dt,300u,900u))goto invalid;
  d->state=(++d->bits==32u)?5:3;break;
 case 5:case 6:
  if(!high||!between(dt,350u,850u))goto invalid;
  publish(d,now,(uint8_t)(d->state==6u));d->state=0;break;
 default:goto invalid;
 }
 return;
invalid:
 d->errors++;d->last_key=0;d->state=high?0:1;
}
uint8_t IrDecoder_Take(IrDecoder *d,IrEvent *e){
 if(!d->pending_valid&&!d->stop_pending)return 0;
 *e=d->pending;if(d->stop_pending)e->key=IR_STOP;
 d->pending_valid=d->stop_pending=0;return 1;
}
