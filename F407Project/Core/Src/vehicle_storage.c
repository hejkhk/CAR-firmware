#include "vehicle_storage.h"
#include "vehicle_app.h"
#include "vehicle_wire.h"
#include "ota_node.h"
#include "main.h"
#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#include "../../Bootloader/boot_engine.h"
#include <string.h>
extern const B_Layout B_LAYOUT;
int B_PortInit(void);
typedef struct {uint8_t seq;uint16_t n;uint8_t p[256];} StorageJob;
static QueueHandle_t jobs;
static StaticQueue_t cb;
static uint8_t mem[4*sizeof(StorageJob)];
static B_Context boot;
static VehicleStorage_Status status;
static uint8_t target,config[68];
static uint16_t config_len;
static uint32_t last_activity,reset_at;
static uint8_t reset_pending;
static volatile uint8_t confirmed;
uint8_t VehicleStorage_BootConfirmed(void){return confirmed;}
void VehicleStorage_Init(void){jobs=xQueueCreateStatic(4,sizeof(StorageJob),mem,&cb);configASSERT(jobs);}
void VehicleStorage_GetStatus(VehicleStorage_Status *s){taskENTER_CRITICAL();*s=status;taskEXIT_CRITICAL();}
uint16_t VehicleStorage_GetConfig(uint8_t *p){uint16_t n;taskENTER_CRITICAL();n=config_len;memcpy(p,config,n);taskEXIT_CRITICAL();return n;}
void VehicleStorage_SpiComplete(uint8_t error){(void)error;}
uint8_t VehicleStorage_Request(uint8_t seq,const uint8_t *p,uint16_t n){StorageJob j;
 if(!n||n>256)return APP_INVALID;if(p[0]!=0x46&&!status.ready)return APP_NOT_READY;if(reset_pending)return APP_BUSY;
 j.seq=seq;j.n=n;memcpy(j.p,p,n);return xQueueSend(jobs,&j,0)==pdPASS?APP_OK:APP_BUSY;
}
static void update_config(void){taskENTER_CRITICAL();config_len=(uint16_t)boot.r.config_length;memcpy(config,boot.r.config,config_len);status.generation=boot.r.config_generation;taskEXIT_CRITICAL();}
static void local_status(void){status.backend=1;status.jedec=0;status.capacity=0x80000;status.staged_bytes=boot.received;status.image_size=boot.r.new_size;status.image_verified=boot.valid&&boot.r.state==B_VERIFIED;}
static uint8_t process(StorageJob *j,uint8_t *r,uint16_t *rn){
 const uint8_t *p=j->p;uint16_t n=j->n;int ok=0;*rn=2;
 /* 只读失败快照不受维护模式/本地Flash就绪限制；清理不抹掉首个故障。 */
 if(p[0]==0x46){if(n!=1)return APP_INVALID;OtaNode_GetDiagnostics(r);*rn=32;return APP_OK;}
 if(p[0]==0x32){if(n!=1)return APP_INVALID;*rn=2+config_len;memcpy(r+2,config,config_len);return APP_OK;}
 if(p[0]==0x45){if(n!=1)return APP_INVALID;VW_P32(r+2,boot.r.state);VW_P32(r+6,boot.r.current_version);VW_P32(r+10,boot.r.new_version);VW_P32(r+14,boot.r.attempts);VW_P32(r+18,boot.r.backup_version);VW_P32(r+22,boot.r.current_size);VW_P32(r+26,boot.r.current_crc);*rn=30;return APP_OK;}
 if(VehicleApp_Mode()!=APP_MAINTENANCE||VehicleApp_LeaseActive())return APP_LOCKED;
 if(!confirmed&&p[0]!=0x44)return APP_NOT_READY;
 if(p[0]==0x31){
  if(target||boot.r.state>=B_BACKUP)return APP_BUSY;
  if(n!=69||!VehicleApp_ValidateConfig(p+1,68))return APP_INVALID;
  memcpy(boot.r.config,p+1,68);boot.r.config_length=68;boot.r.config_generation++;
  ok=B_Save(&boot);if(ok)update_config();return ok?APP_OK:APP_IO_ERROR;
 }
 if(p[0]==0x40){
  if(n!=14||p[1]>2||VW_U32(p+2)<24||VW_U32(p+2)>(p[1]?0xDC00u:0x20000u))return APP_INVALID;
  if(target){uint8_t cancel=0x44;(void)OtaNode_Command(&cancel,1);OtaNode_Release();}
  target=0;local_status();status.image_verified=0;status.staged_bytes=0;
  VehicleApp_Stop();vTaskDelay(pdMS_TO_TICKS(100));
  if(p[1]){ok=OtaNode_Begin(p[1],p+2);if(ok){target=p[1];status.backend=(uint8_t)(1+target);status.jedec=0xEF4016;status.capacity=0x400000;status.image_size=VW_U32(p+2);}}
  else{ok=B_Begin(&boot,VW_U32(p+2),VW_U32(p+6),VW_U32(p+10));local_status();}
 }else if(p[0]==0x41){
  if(n<=5||n>256)return APP_INVALID;
  if(target){uint32_t off=VW_U32(p+1);if(off>status.staged_bytes||off>status.image_size||n-5u>status.image_size-off)return APP_INVALID;ok=OtaNode_Command(p,n);if(ok&&off==status.staged_bytes)status.staged_bytes+=n-5;}
  else{ok=B_Chunk(&boot,VW_U32(p+1),p+5,n-5);local_status();}
 }else if(p[0]==0x42&&n==1){ok=target?OtaNode_Command(p,n):B_Verify(&boot);if(target)status.image_verified=(uint8_t)ok;else local_status();
 }else if(p[0]==0x43&&n==1){
  if(!status.image_verified)return APP_NOT_READY;
  ok=target?OtaNode_Command(p,n):B_Activate(&boot);
  if(ok){status.image_verified=0;if(target){OtaNode_Release();target=0;local_status();}else{confirmed=0;reset_pending=1;reset_at=HAL_GetTick()+500;}}
 }else if(p[0]==0x44&&n==1){if(target){(void)OtaNode_Command(p,n);OtaNode_Release();target=0;}local_status();ok=1;
 }else return APP_INVALID;
 last_activity=HAL_GetTick();return ok?APP_OK:APP_IO_ERROR;
}
void VehicleStorage_Task(void *arg){StorageJob j;uint8_t r[256];uint16_t rn;uint32_t start=HAL_GetTick();(void)arg;
 status.ready=(uint8_t)(B_PortInit()&&B_Load(&boot,&B_LAYOUT)&&boot.valid);local_status();if(status.ready){update_config();confirmed=boot.r.state!=B_TRIAL&&boot.r.state<B_BACKUP;}
 for(;;){
  VehicleApp_Heartbeat(HB_STORAGE);
  if(status.ready&&boot.r.state==B_TRIAL&&HAL_GetTick()-start>5000){
   if(VehicleApp_Healthy()&&B_Confirm(&boot)){confirmed=1;local_status();}
  }
  if(reset_pending&&(int32_t)(HAL_GetTick()-reset_at)>=0)NVIC_SystemReset();
  if(target&&(HAL_GetTick()-last_activity>10000||VehicleApp_Mode()!=APP_MAINTENANCE)){uint8_t cancel=0x44;(void)OtaNode_Command(&cancel,1);OtaNode_Release();target=0;local_status();}
  if(xQueueReceive(jobs,&j,pdMS_TO_TICKS(20))==pdPASS){
   status.busy=1;r[1]=j.p[0];r[0]=process(&j,r,&rn);if(r[0]==APP_IO_ERROR)status.errors++;status.busy=reset_pending;VehicleApp_Reply(j.seq,r,rn);
  }
 }
}
