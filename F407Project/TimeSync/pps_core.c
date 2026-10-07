#include "pps_core.h"
#include <string.h>
void PpsFit_Reset(PpsFit *s) { memset(s,0,sizeof(*s)); }
/* 至少连续三个合格边沿才锁定；模型超过 2.5 s 未更新就失效，在线不等于时钟仍有效。 */
uint8_t PpsFit_Locked(const PpsFit *s,uint64_t now) {
    return s->count>=3u && now>=s->last_good && now-s->last_good<2500000u;
}
uint8_t PpsFit_Map(const PpsFit *s,uint64_t local,uint64_t now,uint64_t *out) {
    int64_t d,v;
    if(!PpsFit_Locked(s,now)) return 0;
    if(local>=s->local) { if(local-s->local>3000000u)return 0; d=(int64_t)(local-s->local); }
    else { if(s->local-local>3000000u)return 0; d=-(int64_t)(s->local-local); }
    /* 把节点 local 时间映射到主时钟：锚点平移加 ppb 频差补偿。前面将外推限制为 ±3 s。 */
    v=(int64_t)s->master+d+(d*s->rate_ppb)/1000000000LL;
    if(v<=0 || (uint64_t)v>now)return 0;
    *out=(uint64_t)v;return 1;
}
uint8_t PpsFit_Add(PpsFit *s,uint64_t local,uint64_t master,
                   uint32_t lseq,uint32_t mseq,uint64_t now) {
    uint64_t dl,dm; int64_t rate,res;
    if(!local || !master || now<master || now-master>250000u) { s->rejected++;return 0; }
    if(s->count && (now<s->last_good || now-s->last_good>=2500000u))s->count=0;
    /* 两端序号均须逐次递增；漏沿、重启、倒退或重复边沿不应继续沿用旧拟合。 */
    if(s->count) {
        if(lseq==s->local_seq || mseq==s->master_seq) {s->rejected++;return 0;}
        if((uint32_t)(lseq-s->local_seq)!=1u || (uint32_t)(mseq-s->master_seq)!=1u ||
           local<=s->local || master<=s->master) {s->count=0;s->rejected++;}
        else {
            dl=local-s->local; dm=master-s->master;
            if(dl<995000u || dl>1005000u || dm!=1000000u) {s->count=0;s->rejected++;return 0;}
            rate=((int64_t)dm-(int64_t)dl)*1000000000LL/(int64_t)dl;
            res=(int64_t)dm-(int64_t)dl-((int64_t)dl*s->rate_ppb)/1000000000LL;
            /* ±2000 ppm 频差和 100 us 残差是验收门限，不是实测同步精度保证。 */
            if(rate < -2000000LL || rate>2000000LL ||
               (s->count>=2u && (res < -100 || res>100))) {s->count=0;s->rejected++;return 0;}
            s->residual_us=(int32_t)res;
            s->rate_ppb=s->count==1u?(int32_t)rate:(int32_t)((3LL*s->rate_ppb+rate)/4);
        }
    }
    if(!s->count) {s->rate_ppb=0;s->residual_us=0;}
    s->local=local;s->master=master;s->local_seq=lseq;s->master_seq=mseq;s->last_good=now;
    if(s->count<3u)s->count++;
    s->accepted++;return 1;
}
/* 16 位计数器每 65536 us 回绕；用 DWT 周期差估计经过的回绕次数，再还原微秒增量。 */
uint32_t PpsClock_Delta(uint16_t old_count,uint16_t count,uint32_t cycles,uint32_t per_us) {
    uint32_t raw=(uint16_t)(count-old_count), estimate,wraps;
    if(!per_us)return raw;
    estimate=cycles/per_us;
    wraps=estimate+32768u>=raw?(estimate+32768u-raw)/65536u:0u;
    return raw+wraps*65536u;
}
/* 捕获值对应物理边沿；从当前扩展时间回推边沿时刻，存在歧义时拒绝而不猜测。 */
uint8_t PpsCapture_Extend(uint64_t now,uint16_t count,uint16_t capture,uint8_t ambiguous,uint64_t *out) {
    uint32_t age=(uint16_t)(count-capture);
    if(ambiguous || now<age)return 0;
    *out=now-age;return 1;
}
