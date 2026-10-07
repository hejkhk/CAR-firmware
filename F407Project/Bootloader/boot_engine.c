#include "boot_engine.h"
#include <string.h>
typedef char record_size_check[sizeof(B_Record)==256?1:-1];
static uint32_t crc_step(uint32_t c,const uint8_t *p,uint32_t n) {
 uint32_t i;while(n--) { c^=*p++;for(i=0;i<8;i++) c=(c>>1)^((0u-(c&1u))&0xEDB88320u); }return c;
}
uint32_t B_Crc(const void *p,uint32_t n) { return ~crc_step(0xFFFFFFFFu,p,n); }
static int verified_write(uint32_t a,const void *p,uint32_t n) {
 uint8_t check[256];if(n>sizeof(check)||!B_Write(a,p,n)||!B_Read(a,check,n)) return 0;
 return memcmp(check,p,n)==0;
}
/* 三个节点共用升级状态机；具体 Flash 布局由 B_Layout 提供，不在此处假定外部存储器。 */
int B_Load(B_Context *c,const B_Layout *l) {
 unsigned bank;uint32_t off;B_Record r;
 memset(c,0,sizeof(*c));c->l=*l;c->at=l->meta[0];
 for(bank=0;bank<2;bank++) for(off=0;off<l->meta_size;off+=256) {
  if(!B_Read(l->meta[bank]+off,&r,sizeof(r))) return 0;
  if(r.magic!=B_MAGIC||r.commit!=B_COMMIT||r.crc!=B_Crc(&r,248)||r.state>B_RESTORE||r.config_length>68) continue;
  if(!c->valid||(int32_t)(r.seq-c->r.seq)>0) { c->r=r;c->at=l->meta[bank]+off;c->valid=1; }
 }
 if(c->valid&&(c->r.state==B_VERIFIED||c->r.state>=B_BACKUP)) c->received=c->r.new_size;
 return 1;
}
static int save_record(B_Context *c) {
 uint32_t base,a,i;uint8_t empty[256];B_Record next=c->r;
 base=c->at>=c->l.meta[1]&&c->at<c->l.meta[1]+c->l.meta_size?c->l.meta[1]:c->l.meta[0];
 a=c->valid?c->at+256:base;
 /* Torn slots are skipped, never programmed over. */
 while(a<base+c->l.meta_size) {
  if(!B_Read(a,empty,sizeof(empty))) return 0;
  for(i=0;i<256&&empty[i]==0xFF;i++) {}
  if(i==256) break;a+=256;
 }
 if(a>=base+c->l.meta_size) {
  a=base==c->l.meta[0]?c->l.meta[1]:c->l.meta[0];
  /* The latest committed sector remains intact until the other is committed. */
  if(!B_Erase(a,c->l.meta_size)) return 0;
 }
 /* 先写并回读记录主体，最后单独提交 commit；上电扫描只采用完整且 CRC 正确的记录。 */
 next.magic=B_MAGIC;next.seq=c->r.seq+1;next.crc=B_Crc(&next,248);next.commit=B_COMMIT;
 if(!verified_write(a,&next,252)||!verified_write(a+252,&next.commit,4)) return 0;
 c->r=next;c->at=a;c->valid=1;return 1;
}
int B_Save(B_Context *c) {
 B_Layout l=c->l;
 if(save_record(c)) return 1;
 /* A failed commit must not leave an uncommitted state usable in RAM. */
 (void)B_Load(c,&l);return 0;
}
/* 同时核对容量、栈指针、Thumb 入口、目标节点、应用地址及 CRC，防止错误镜像进入执行区。 */
int B_ImageValid(B_Context *c,uint32_t address,uint32_t size,uint32_t crc) {
 uint8_t buf[256];uint32_t at,n,computed=0xFFFFFFFFu,sp,pc,tag[4];
 if(size<24||size>c->l.capacity||!B_Read(address,buf,8)) return 0;
 memcpy(&sp,buf,4);memcpy(&pc,buf+4,4);
 if((sp&7)||sp<=0x20000000u||sp>c->l.ram_end||!(pc&1)||
    (pc&~1u)<c->l.app||(pc&~1u)>=c->l.app+size-16) return 0;
 if(!B_Read(address+size-16,tag,16)||tag[0]!=B_MAGIC||tag[1]!=c->l.target||tag[2]!=c->l.app) return 0;
 for(at=0;at<size;at+=n) {
  n=size-at;if(n>256) n=256;if(!B_Read(address+at,buf,n)) return 0;
  computed=crc_step(computed,buf,n);B_FeedWatchdog();
 }
 return ~computed==crc;
}
int B_Begin(B_Context *c,uint32_t size,uint32_t crc,uint32_t version) {
 if(size<24||size>c->l.capacity||(c->valid&&c->r.state>=B_BACKUP)) return 0;
 c->r.state=B_UPLOADING;c->r.new_size=size;c->r.new_crc=crc;c->r.new_version=version;c->received=0;
 if(!B_Save(c)||!B_Erase(c->l.candidate,c->l.capacity)) return 0;
 return 1;
}
int B_Chunk(B_Context *c,uint32_t off,const uint8_t *p,uint32_t n) {
 uint8_t b[256];
 if(!c->valid||c->r.state!=B_UPLOADING||!n||n>256||off>c->r.new_size||n>c->r.new_size-off) return 0;
 /* 重发仅在已接收区间内容完全相同时接受，正常新块必须紧接当前偏移，避免乱序覆盖。 */
 if(off<c->received) return n<=c->received-off&&B_Read(c->l.candidate+off,b,n)&&memcmp(b,p,n)==0;
 if(off!=c->received||!verified_write(c->l.candidate+off,p,n)) return 0;
 c->received+=n;return 1;
}
int B_Verify(B_Context *c) {
 uint32_t version;
 if(c->r.new_size<24||c->r.new_size>c->l.capacity||!B_Read(c->l.candidate+c->r.new_size-4,&version,4)||version!=c->r.new_version) return 0;
 if(c->r.state==B_VERIFIED) return B_ImageValid(c,c->l.candidate,c->r.new_size,c->r.new_crc);
 if(c->r.state!=B_UPLOADING||c->received!=c->r.new_size||!B_ImageValid(c,c->l.candidate,c->r.new_size,c->r.new_crc)) return 0;
 c->r.state=B_VERIFIED;return B_Save(c);
}
/* 校验通过不等于立即执行；显式激活后先备份，再安装，最后进入试运行确认流程。 */
int B_Activate(B_Context *c) {
 if(c->r.state!=B_VERIFIED||!B_ImageValid(c,c->l.candidate,c->r.new_size,c->r.new_crc)) return 0;
 c->r.state=B_BACKUP;return B_Save(c);
}
int B_Confirm(B_Context *c) {
 if(!c->valid) return 0;if(c->r.state==B_STABLE) return 1;
 if(c->r.state!=B_TRIAL||!B_ImageValid(c,c->l.app,c->r.new_size,c->r.new_crc)) return 0;
 c->r.current_size=c->r.new_size;c->r.current_crc=c->r.new_crc;c->r.current_version=c->r.new_version;
 c->r.state=B_STABLE;c->r.attempts=0;return B_Save(c);
}
static int copy_image(B_Context *c,uint32_t to,uint32_t from,uint32_t n,uint32_t crc) {
 uint32_t off,k;uint8_t b[256];
 if(!B_ImageValid(c,from,n,crc)||!B_Erase(to,c->l.capacity)) return 0;
 for(off=0;off<n;off+=k) {
  k=n-off;if(k>256) k=256;
  if(!B_Read(from+off,b,k)||!verified_write(to+off,b,k)) return 0;
  B_FeedWatchdog();
 }
 return B_ImageValid(c,to,n,crc);
}
int B_Run(B_Context *c) {
 if(!c->valid) return 0;
 if(c->r.state==B_BACKUP) {
  if(c->r.current_size) {
   if(!copy_image(c,c->l.backup,c->l.app,c->r.current_size,c->r.current_crc)) return 0;
   c->r.backup_size=c->r.current_size;c->r.backup_crc=c->r.current_crc;c->r.backup_version=c->r.current_version;
  } else { c->r.backup_size=0;c->r.backup_crc=0;c->r.backup_version=0; }
  c->r.state=B_INSTALL;if(!B_Save(c)) return 0;
 }
 if(c->r.state==B_INSTALL) {
  if(!B_ImageValid(c,c->l.candidate,c->r.new_size,c->r.new_crc)) {
   c->r.state=B_RESTORE;if(!B_Save(c)) return 0;
  } else {
   if(!copy_image(c,c->l.app,c->l.candidate,c->r.new_size,c->r.new_crc)) return 0;
   c->r.state=B_TRIAL;c->r.attempts=0;if(!B_Save(c)) return 0;
  }
 }
 /* 试运行只放行一次；应用须主动确认，后续启动仍未确认则转入恢复旧镜像。 */
 if(c->r.state==B_TRIAL) {
  if(!c->r.attempts&&B_ImageValid(c,c->l.app,c->r.new_size,c->r.new_crc)) {
   c->r.attempts=1;return B_Save(c);
  }
  c->r.state=B_RESTORE;if(!B_Save(c)) return 0;
 }
 if(c->r.state==B_RESTORE) {
  if(!copy_image(c,c->l.app,c->l.backup,c->r.backup_size,c->r.backup_crc)) return 0;
  c->r.current_size=c->r.backup_size;c->r.current_crc=c->r.backup_crc;c->r.current_version=c->r.backup_version;
  c->r.state=B_STABLE;c->r.attempts=0;return B_Save(c);
 }
 return B_ImageValid(c,c->l.app,c->r.current_size,c->r.current_crc);
}
int B_Factory(B_Context *c,uint32_t size,uint32_t crc,uint32_t version) {
 if(c->valid||!B_ImageValid(c,c->l.app,size,crc)) return 0;
 c->r.current_size=size;c->r.current_crc=crc;c->r.current_version=version;c->r.state=B_STABLE;
 return B_Save(c);
}
