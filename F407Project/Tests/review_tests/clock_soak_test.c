#include "pps_core.c"
volatile unsigned tests_run,failures;
#define CHECK(x) do {tests_run++;if(!(x))failures++;}while(0)
int main(void) {
 PpsFit fit;uint64_t local=7000000,master=0xffff0000ULL,mapped,last=0;
 uint32_t i,j;int32_t ppm,jitter;uint64_t ls,expected;
 PpsFit_Reset(&fit);
 /* 24h synthetic oscillator trajectory, repeated 32-bit master wraps,
    thermal +/-120ppm triangular drift and +/-1us capture quantization. */
 for(i=0;i<86400;i++) {
  ppm=(int32_t)((i/60)%480);if(ppm>240)ppm=480-ppm;ppm-=120;
  jitter=(int32_t)(i%3)-1;
  CHECK(PpsFit_Add(&fit,local+jitter,master,i,i,master+21000));
  if(i>=3)for(j=1;j<=3;j++) {
   expected=master+j*250000;
   ls=local+j*250000+(int64_t)ppm*j/4;
   CHECK(PpsFit_Map(&fit,ls,expected+10000,&mapped));
   CHECK(mapped>last);CHECK(mapped+20>=expected && mapped<=expected+20);last=mapped;
  }
  local+=1000000+ppm;master+=1000000;
 }
 CHECK(!PpsFit_Locked(&fit,fit.last_good+2500000));
 return failures;
}
