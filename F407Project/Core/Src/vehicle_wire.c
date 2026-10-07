#include "vehicle_wire.h"
#include <string.h>
uint16_t VW_U16(const uint8_t *p) { return (uint16_t)(p[0]|((uint16_t)p[1]<<8)); }
uint32_t VW_U32(const uint8_t *p) { return (uint32_t)p[0]|((uint32_t)p[1]<<8)|((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24); }
uint64_t VW_U64(const uint8_t *p) { return VW_U32(p)|((uint64_t)VW_U32(p+4)<<32); }
void VW_P16(uint8_t *p,uint16_t v) { p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); }
void VW_P32(uint8_t *p,uint32_t v) { unsigned i; for(i=0;i<4;i++) p[i]=(uint8_t)(v>>(8*i)); }
void VW_P64(uint8_t *p,uint64_t v) { VW_P32(p,(uint32_t)v); VW_P32(p+4,(uint32_t)(v>>32)); }
float VW_F32(const uint8_t *p) { uint32_t u=VW_U32(p); float f; memcpy(&f,&u,4); return f; }
void VW_PF32(uint8_t *p,float f) { uint32_t u; memcpy(&u,&f,4); VW_P32(p,u); }
int VW_Finite(float f) { uint32_t u; memcpy(&u,&f,4); return (u&0x7F800000u)!=0x7F800000u; }
uint16_t VW_Crc16(const uint8_t *p,uint32_t n) {
 uint16_t c=0xFFFF; unsigned i; while(n--) { c^=(uint16_t)*p++<<8; for(i=0;i<8;i++) c=(uint16_t)((c&0x8000)?(c<<1)^0x1021:c<<1); } return c;
}
uint32_t VW_Crc32(uint32_t c,const uint8_t *p,uint32_t n) {
 unsigned i; while(n--) { c^=*p++; for(i=0;i<8;i++) c=(c>>1)^((0u-(c&1u))&0xEDB88320u); } return c;
}
uint16_t VW_Encode(uint8_t *out,uint8_t cmd,uint8_t seq,const uint8_t *p,uint16_t n) {
 if(n>VW_MAX || (!p && n)) return 0; out[0]=0xAA; out[1]=0x55; out[2]=cmd; out[3]=seq;
 VW_P16(out+4,n); if(n) memcpy(out+6,p,n); VW_P16(out+6+n,VW_Crc16(out+2,n+4)); return n+8;
}
int VW_Feed(VW_Parser *s,uint8_t b,VW_Message *out) {
 uint16_t n; if(s->used>=sizeof(s->buf)) s->used=0;
 s->buf[s->used++]=b;
 for(;;) {
  if(s->used==0) return 0;
  if(s->buf[0]!=0xAA || (s->used>1 && s->buf[1]!=0x55)) { memmove(s->buf,s->buf+1,--s->used); continue; }
  if(s->used<6) return 0;
  n=VW_U16(s->buf+4);
  if(n>VW_MAX) { s->errors++; memmove(s->buf,s->buf+1,--s->used); continue; }
  if(s->used<n+8) return 0;
  if(VW_Crc16(s->buf+2,n+4)!=VW_U16(s->buf+6+n)) { s->errors++; memmove(s->buf,s->buf+1,--s->used); continue; }
  out->cmd=s->buf[2]; out->seq=s->buf[3]; out->len=n; memcpy(out->data,s->buf+6,n);
  s->used=(uint16_t)(s->used-n-8); memmove(s->buf,s->buf+n+8,s->used); return 1;
 }
}
int VW_JointsValid(const float *q,const float *lo,const float *hi) {
 unsigned i; for(i=0;i<6;i++) if(!VW_Finite(q[i])||!VW_Finite(lo[i])||!VW_Finite(hi[i])||lo[i]>=hi[i]||q[i]<lo[i]||q[i]>hi[i]) return 0; return 1;
}
int VW_Differential(float vx,float wz,float r,float t,float ratio,float max,float *l,float *rr) {
 if(!VW_Finite(vx)||!VW_Finite(wz)||!VW_Finite(r)||!VW_Finite(t)||!VW_Finite(ratio)||!VW_Finite(max)||r<0.01f||r>1.0f||t<0.05f||t>3.0f||ratio<1||ratio>1000||max<=0||max>6000) return 0;
 *l=(vx-wz*t*0.5f)*ratio*9.549296586f/r; *rr=(vx+wz*t*0.5f)*ratio*9.549296586f/r;
 return VW_Finite(*l)&&VW_Finite(*rr)&&*l>=-max&&*l<=max&&*rr>=-max&&*rr<=max;
}
