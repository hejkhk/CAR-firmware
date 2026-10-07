#include "boot_engine.h"
#include <string.h>
static unsigned char flash[8192],saved[8192],old_image[512],new_image[512];
static int cut=-1,operations,dead;
unsigned tests_run;
#define CHECK(x) do{tests_run++;if(!(x))return __LINE__;}while(0)
static const B_Layout layout={0x08020000,0x08020400,0x08020800,1024,{0x08021000,0x08021400},1024,0x20020000,0};
void B_FeedWatchdog(void){}
int B_Read(uint32_t a,void *p,uint32_t n){if(dead||a<layout.app||a+n>layout.app+sizeof(flash))return 0;memcpy(p,flash+a-layout.app,n);return 1;}
int B_Write(uint32_t a,const void *p,uint32_t n){unsigned i;const unsigned char *b=p;if(dead||a<layout.app||a+n>layout.app+sizeof(flash))return 0;
 for(i=0;i<n;i++){if((flash[a-layout.app+i]&b[i])!=b[i])return 0;flash[a-layout.app+i]&=b[i];if(i==n/2&&operations++==cut){dead=1;return 0;}}
 return 1;}
int B_Erase(uint32_t a,uint32_t n){if(dead||a<layout.app||a+n>layout.app+sizeof(flash))return 0;memset(flash+a-layout.app,255,n/2);if(operations++==cut){dead=1;return 0;}memset(flash+a-layout.app+n/2,255,n-n/2);return 1;}
static void reset_flash(void){memset(flash,255,sizeof(flash));cut=-1;operations=dead=0;}
static void images(void){uint32_t sp=0x20001000,pc=layout.app+9;memset(old_image,0x55,512);memset(new_image,0xAA,512);memcpy(old_image,&sp,4);memcpy(old_image+4,&pc,4);memcpy(new_image,&sp,4);memcpy(new_image+4,&pc,4);{uint32_t tag[4]={B_MAGIC,0,0x08020000,1};memcpy(old_image+496,tag,16);tag[3]=2;memcpy(new_image+496,tag,16);}}
static int factory(B_Context *c){memcpy(flash,old_image,512);return B_Load(c,&layout)&&B_Factory(c,512,B_Crc(old_image,512),1);}
static int stage(B_Context *c){return B_Begin(c,512,B_Crc(new_image,512),2)&&B_Chunk(c,0,new_image,256)&&B_Chunk(c,256,new_image+256,256)&&B_Verify(c)&&B_Activate(c);}
int main(void){B_Context c,d;int i,k,ok;uint32_t before;images();reset_flash();CHECK(factory(&c));CHECK(B_Run(&c));
 CHECK(!B_Begin(&c,1025,0,2));CHECK(B_Begin(&c,512,B_Crc(new_image,512),2));CHECK(!B_Chunk(&c,1,new_image,256));CHECK(!B_Verify(&c));
 CHECK(B_Chunk(&c,0,new_image,256));CHECK(B_Chunk(&c,0,new_image,256));CHECK(!B_Chunk(&c,0,old_image,256));CHECK(B_Chunk(&c,256,new_image+256,256));CHECK(B_Verify(&c));CHECK(B_Activate(&c));CHECK(!B_Begin(&c,512,0,3));CHECK(B_Run(&c));CHECK(!memcmp(flash,new_image,512));
 CHECK(B_Load(&d,&layout));CHECK(B_Run(&d));CHECK(d.r.current_version==1);CHECK(!memcmp(flash,old_image,512));
 CHECK(stage(&d));CHECK(B_Run(&d));CHECK(B_Confirm(&d));CHECK(B_Load(&c,&layout));CHECK(B_Run(&c));CHECK(c.r.current_version==2);
 /* Rollovers and sequence wrap keep one committed bank. */
 for(i=0;i<20;i++){c.r.config_generation++;CHECK(B_Save(&c));CHECK(B_Load(&d,&layout));CHECK(d.r.config_generation==c.r.config_generation);}
 memset(flash+4096,255,2048);c.valid=0;c.at=layout.meta[0];c.r.seq=0xFFFFFFFE;CHECK(B_Save(&c));CHECK(B_Save(&c));CHECK(B_Load(&d,&layout));CHECK(d.r.seq==0);
 /* Every operation in upload/verify/backup/install/trial and restore gets a torn-write/erase reset. */
 for(k=0;k<3;k++){
  reset_flash();CHECK(factory(&c));if(k>0){CHECK(stage(&c));if(k==2)CHECK(B_Run(&c));}memcpy(saved,flash,sizeof(flash));
  for(i=0;i<90;i++){
   memcpy(flash,saved,sizeof(flash));dead=0;cut=-1;CHECK(B_Load(&c,&layout));operations=0;cut=i;
   if(k==0){if(stage(&c)) (void)B_Run(&c);}else (void)B_Run(&c);
   dead=0;cut=-1;CHECK(B_Load(&d,&layout));ok=B_Run(&d);CHECK(ok);CHECK(!memcmp(flash,old_image,512)||!memcmp(flash,new_image,512));
   if(d.r.state==B_TRIAL){CHECK(B_Load(&c,&layout));CHECK(B_Run(&c));CHECK(!memcmp(flash,old_image,512));}
  }
 }
 /* Corrupt candidate after verification must preserve/restore the old application. */
 reset_flash();CHECK(factory(&c));CHECK(stage(&c));flash[1024+30]^=1;CHECK(B_Run(&c));CHECK(!memcmp(flash,old_image,512));
 /* A failed journal save cannot leak an uncommitted state to callers. */
 reset_flash();CHECK(factory(&c));before=c.r.seq;cut=operations;c.r.state=B_TRIAL;CHECK(!B_Save(&c));dead=0;cut=-1;CHECK(B_Load(&c,&layout));CHECK(c.r.seq==before);CHECK(c.r.state==B_STABLE);
 /* Recomputed CRC does not make a wrong-board identity acceptable. */
 reset_flash();CHECK(factory(&c));memcpy(flash+1024,new_image,512);flash[1024+500]=1;
 CHECK(!B_ImageValid(&c,layout.candidate,512,B_Crc(flash+1024,512)));
 memcpy(flash+1024,new_image,512);flash[1024]=1;
 CHECK(!B_ImageValid(&c,layout.candidate,512,B_Crc(flash+1024,512)));
 return 0;}

