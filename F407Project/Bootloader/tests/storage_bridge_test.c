#include "main.h"
#include "vehicle_app.h"
#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#define main engine_regressions
#include "boot_test.c"
#undef main
static uint8_t mode=APP_MAINTENANCE,lease,node_owner;
static uint32_t tick;
const B_Layout B_LAYOUT={0x08020000,0x08020400,0x08020800,1024,{0x08021000,0x08021400},1024,0x20020000,0};
int B_PortInit(void){return 1;}
void VehicleApp_Heartbeat(unsigned id){(void)id;}
void VehicleApp_Reply(uint8_t seq,const uint8_t *p,uint16_t n){(void)seq;(void)p;(void)n;}
uint8_t VehicleApp_Mode(void){return mode;}
uint8_t VehicleApp_LeaseActive(void){return lease;}
uint8_t VehicleApp_Healthy(void){return 1;}
void VehicleApp_Stop(void){lease=0;}
uint8_t VehicleApp_ValidateConfig(const uint8_t *p,uint16_t n){return n==68&&p[0]==1;}
uint32_t HAL_GetTick(void){return tick;}
void vTaskDelay(TickType_t n){tick+=n;}
void vPortEnterCritical(void){}
void vPortExitCritical(void){}
void OtaNode_GetDiagnostics(uint8_t out[32]){memset(out,0,32);out[1]=0x46;out[2]=1;}
uint8_t OtaNode_Owns(uint8_t node){return node==node_owner;}
int OtaNode_Begin(uint8_t node,const uint8_t *p){(void)p;node_owner=node;return 1;}
int OtaNode_Command(const uint8_t *p,uint16_t n){(void)p;(void)n;return node_owner!=0;}
void OtaNode_Release(void){node_owner=0;}
#include "../../Core/Src/vehicle_storage.c"
int main(void){StorageJob j;uint8_t r[256];uint16_t n;unsigned off;int rc=engine_regressions();if(rc)return rc;
 reset_flash();CHECK(factory(&boot));confirmed=1;status.ready=1;local_status();CHECK(status.backend==1&&status.jedec==0&&status.capacity==0x80000);
 memset(&j,0,sizeof(j));j.n=69;j.p[0]=0x31;j.p[1]=1;CHECK(process(&j,r,&n)==APP_OK);CHECK(config_len==68&&status.generation==1);
 mode=APP_NORMAL;CHECK(process(&j,r,&n)==APP_LOCKED);mode=APP_MAINTENANCE;lease=1;CHECK(process(&j,r,&n)==APP_LOCKED);lease=0;
 confirmed=0;CHECK(process(&j,r,&n)==APP_NOT_READY);confirmed=1;
 /* 诊断在NORMAL、租约存在/未确认、本地存储未就绪时仍只读可用。 */
 mode=APP_NORMAL;lease=1;confirmed=0;status.ready=0;j.n=1;j.p[0]=0x46;
 CHECK(VehicleStorage_Request(1,j.p,j.n)==APP_OK);CHECK(process(&j,r,&n)==APP_OK&&n==32&&r[1]==0x46&&r[2]==1&&!node_owner);
 j.n=2;CHECK(process(&j,r,&n)==APP_INVALID);mode=APP_MAINTENANCE;lease=0;confirmed=1;status.ready=1;
 j.n=1;j.p[0]=0x45;CHECK(process(&j,r,&n)==APP_OK&&n==30&&VW_U32(r+6)==1);
 j.p[0]=0x43;CHECK(process(&j,r,&n)==APP_NOT_READY);
 j.n=14;j.p[0]=0x40;j.p[1]=0;VW_P32(j.p+2,512);VW_P32(j.p+6,B_Crc(new_image,512));VW_P32(j.p+10,2);CHECK(process(&j,r,&n)==APP_OK);
 for(off=0;off<512;off+=128){j.n=133;j.p[0]=0x41;VW_P32(j.p+1,off);memcpy(j.p+5,new_image+off,128);CHECK(process(&j,r,&n)==APP_OK);CHECK(process(&j,r,&n)==APP_OK);}
 j.n=1;j.p[0]=0x42;CHECK(process(&j,r,&n)==APP_OK&&status.image_verified);j.p[0]=0x43;CHECK(process(&j,r,&n)==APP_OK&&reset_pending&&!confirmed);
 reset_pending=0;confirmed=1;CHECK(B_Run(&boot));CHECK(B_Confirm(&boot));local_status();
 j.n=14;j.p[0]=0x40;j.p[1]=1;VW_P32(j.p+2,0xDC01);CHECK(process(&j,r,&n)==APP_INVALID);VW_P32(j.p+2,512);CHECK(process(&j,r,&n)==APP_OK);CHECK(target==1&&node_owner==1&&status.backend==2);
 j.n=133;j.p[0]=0x41;VW_P32(j.p+1,1);CHECK(process(&j,r,&n)==APP_INVALID);VW_P32(j.p+1,0);CHECK(process(&j,r,&n)==APP_OK&&status.staged_bytes==128);
 j.n=1;j.p[0]=0x44;CHECK(process(&j,r,&n)==APP_OK&&!node_owner&&!target&&status.backend==1);
 return 0;}
QueueHandle_t xQueueGenericCreateStatic(UBaseType_t a,UBaseType_t b,uint8_t *c,StaticQueue_t *d,uint8_t e){(void)a;(void)b;(void)c;(void)d;(void)e;return (QueueHandle_t)1;}
BaseType_t xQueueGenericSend(QueueHandle_t a,const void *b,TickType_t c,BaseType_t d){(void)a;(void)b;(void)c;(void)d;return pdPASS;}
BaseType_t xQueueReceive(QueueHandle_t a,void *b,TickType_t c){(void)a;(void)b;(void)c;return pdFALSE;}
