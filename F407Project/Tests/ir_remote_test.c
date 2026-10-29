#include "ir_remote.c"
volatile unsigned tests_run;
static IrDecoder d;static uint32_t clock_us;
#define CHECK(x) do{tests_run++;if(!(x))return __LINE__;}while(0)
static void edge(uint32_t dt,uint8_t high){clock_us+=dt;IrDecoder_Edge(&d,clock_us,high);}
static void frame(uint32_t code,uint32_t gap,uint32_t mark,uint32_t zero,uint32_t one){
 unsigned i;edge(gap,0);edge(9000,1);edge(4500,0);
 for(i=0;i<32;i++){edge(mark,1);edge((code&(0x80000000u>>i))?one:zero,0);}
 edge(mark,1);
}
static void full(uint32_t code,uint32_t gap){frame(code,gap,560,560,1690);}
static void repeat(uint32_t gap){edge(gap,0);edge(9000,1);edge(2250,0);edge(560,1);}
int main(void){
 IrEvent e;uint32_t keys[]={0x00FF629D,0x00FFA857,0x00FF22DD,0x00FFC23D,0x00FF02FD};unsigned i;
 for(i=0;i<5;i++){
  IrDecoder_Init(&d);clock_us=0;full(keys[i],300000);
  CHECK(IrDecoder_Take(&d,&e)&&e.key==i+1&&!e.repeat&&e.code==keys[i]);
  CHECK(!IrDecoder_Take(&d,&e));
 }
 IrDecoder_Init(&d);clock_us=0;repeat(300000);CHECK(!IrDecoder_Take(&d,&e));
 full(keys[0],300000);CHECK(IrDecoder_Take(&d,&e));
 repeat(40000);CHECK(IrDecoder_Take(&d,&e)&&e.key==IR_FORWARD&&e.repeat);
 repeat(200000);CHECK(!IrDecoder_Take(&d,&e)); /* no held-key identity after timeout */
 full(keys[0]^1u,300000);CHECK(!IrDecoder_Take(&d,&e));
 full(0x10EF629Du,300000);CHECK(!IrDecoder_Take(&d,&e));
 full(0x00FF6897u,300000);repeat(40000);CHECK(!IrDecoder_Take(&d,&e));
 /* STOP is sticky even when a later direction arrives before consumption. */
 full(keys[0],300000);full(keys[4],40000);full(keys[1],40000);
 CHECK(IrDecoder_Take(&d,&e)&&e.key==IR_STOP);CHECK(!IrDecoder_Take(&d,&e));
 repeat(40000);CHECK(!IrDecoder_Take(&d,&e));
 /* External STOP flushes pending work and defeats both NEC and NEC2 repeats. */
 full(keys[0],300000);IrDecoder_Cancel(&d,clock_us);
 CHECK(!IrDecoder_Take(&d,&e));repeat(40000);CHECK(!IrDecoder_Take(&d,&e));
 full(keys[0],40000);CHECK(!IrDecoder_Take(&d,&e));
 full(keys[0],300000);CHECK(IrDecoder_Take(&d,&e)&&!e.repeat);
 /* Reject noise/invalid pulse widths, truncated final mark, complementary bits. */
 IrDecoder_Cancel(&d,clock_us);frame(keys[0],300000,100,560,1690);CHECK(!IrDecoder_Take(&d,&e));
 frame(keys[0],300000,560,1000,1690);CHECK(!IrDecoder_Take(&d,&e));
 frame(keys[0],300000,400,350,1250);CHECK(IrDecoder_Take(&d,&e));
 frame(keys[1],300000,800,850,1950);CHECK(IrDecoder_Take(&d,&e)&&e.key==IR_BACKWARD);
 full(keys[0],300000);CHECK(IrDecoder_Take(&d,&e));
 edge(300000,0);edge(9000,1);edge(4500,0);edge(560,1);edge(560,0);
 CHECK(!IrDecoder_Take(&d,&e));full(keys[0],300000);CHECK(IrDecoder_Take(&d,&e));
 IrDecoder_Init(&d);clock_us=0xFFFF0000u;full(keys[0],0);CHECK(IrDecoder_Take(&d,&e));
 repeat(40000);CHECK(IrDecoder_Take(&d,&e)&&e.repeat);
 CHECK(d.frames==1&&d.repeats==1);
 return 0;
}
