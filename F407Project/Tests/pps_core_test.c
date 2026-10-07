#include "../TimeSync/pps_core.c"
volatile unsigned tests_run;
#define CHECK(x) do {tests_run++;if(!(x))return __LINE__;}while(0)
int main(void) {
    PpsFit fit;uint64_t mapped,edge,l,m;uint32_t i,k;int ppm;
    CHECK(PpsClock_Delta(65000,464,72000,72)==1000);
    CHECK(PpsClock_Delta(65000,464,72u*(65536u*3u+1000u),72)==65536u*3u+1000u);
    CHECK(PpsCapture_Extend(65546,10,65530,0,&edge)&&edge==65530);
    CHECK(PpsCapture_Extend(65546,10,5,0,&edge)&&edge==65541);
    CHECK(!PpsCapture_Extend(65546,10,5,1,&edge));
    CHECK(!PpsCapture_Extend(5,10,1,0,&edge));
    for(ppm=-500;ppm<=500;ppm+=25) {
        PpsFit_Reset(&fit);l=4000000;m=10000000;
        for(i=1;i<=40;i++) {
            CHECK(PpsFit_Add(&fit,l,m,i,i,m+21000));
            CHECK(PpsFit_Locked(&fit,m+22000)==(i>=3));
            if(i>=3) {
                CHECK(PpsFit_Map(&fit,l+500000+ppm/2,m+510000,&mapped));
                CHECK(mapped>=m+499998 && mapped<=m+500002);
            }
            l+=1000000+ppm;m+=1000000;
        }
        CHECK(!PpsFit_Locked(&fit,fit.last_good+2500000));
        CHECK(!PpsFit_Locked(&fit,fit.last_good-1));
    }
    PpsFit_Reset(&fit);
    for(i=0;i<3;i++)CHECK(PpsFit_Add(&fit,5000000+i*1000000,10000000+i*1000000,0xfffffffeu+i,0xfffffffeu+i,10021000+i*1000000));
    CHECK(PpsFit_Locked(&fit,12022000)); /* sequence wrap is consecutive */
    k=fit.accepted;CHECK(!PpsFit_Add(&fit,7000000,12000000,0,0,12023000));CHECK(fit.accepted==k);
    CHECK(PpsFit_Add(&fit,9000000,14000000,2,2,14021000));CHECK(!PpsFit_Locked(&fit,14022000)); /* lost pulse */
    CHECK(PpsFit_Add(&fit,10000000,15000000,3,3,15021000));
    CHECK(!PpsFit_Add(&fit,11001000,16000000,4,4,16021000));CHECK(!fit.count); /* jump residual */
    CHECK(!PpsFit_Add(&fit,11000000,16000000,4,4,16250001)); /* expired query */
    CHECK(!PpsFit_Add(&fit,11000000,16000000,4,4,15999999)); /* future */
    for(i=0;i<3;i++)CHECK(PpsFit_Add(&fit,20000000+i*1000000,30000000+i*1000000,i,i,30021000+i*1000000));
    CHECK(!PpsFit_Map(&fit,30000000,32022000,&mapped));
    CHECK(!PpsFit_Map(&fit,22050000,32022000,&mapped));
    PpsFit_Reset(&fit);CHECK(!PpsFit_Locked(&fit,32022000));
    /* Timer modulo/DWT wrap regression with 16-bit wrap and long mask windows. */
    for(i=0;i<65536;i+=257)for(k=1;k<=500000;k+=7919) {
        CHECK(PpsClock_Delta((uint16_t)i,(uint16_t)(i+k),k*72,72)==k);
    }
    return 0;
}
