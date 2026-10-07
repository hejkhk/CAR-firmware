#ifndef BOOT_ENGINE_H
#define BOOT_ENGINE_H
#include <stdint.h>
#define B_MAGIC 0x3241544Fu
#define B_COMMIT 0xA55AC33Cu
enum { B_STABLE=0, B_UPLOADING=1, B_VERIFIED=2, B_BACKUP=3, B_INSTALL=4, B_TRIAL=5, B_RESTORE=6 };
typedef struct {
 uint32_t magic,seq,state,current_size,current_crc,current_version;
 uint32_t new_size,new_crc,new_version,backup_size,backup_crc,backup_version;
 uint32_t attempts,config_generation,config_length,reserved0;
 uint8_t config[68],reserved[116];
 uint32_t crc,commit;
} B_Record;
typedef struct { uint32_t app,candidate,backup,capacity,meta[2],meta_size,ram_end,target; } B_Layout;
typedef struct { B_Record r; B_Layout l; uint32_t at,received; uint8_t valid; } B_Context;
/* Ports must enforce erase ranges; all writes are read-back verified by engine. */
int B_Read(uint32_t address,void *out,uint32_t length);
int B_Write(uint32_t address,const void *data,uint32_t length);
int B_Erase(uint32_t address,uint32_t length);
void B_FeedWatchdog(void);
uint32_t B_Crc(const void *data,uint32_t length);
int B_Load(B_Context *c,const B_Layout *layout);
int B_Save(B_Context *c);
int B_ImageValid(B_Context *c,uint32_t address,uint32_t size,uint32_t crc);
int B_Begin(B_Context *c,uint32_t size,uint32_t crc,uint32_t version);
int B_Chunk(B_Context *c,uint32_t offset,const uint8_t *data,uint32_t length);
int B_Verify(B_Context *c);
int B_Activate(B_Context *c);
int B_Confirm(B_Context *c);
int B_Run(B_Context *c); /* 1: validated application may run. 0: recovery required. */
int B_Factory(B_Context *c,uint32_t size,uint32_t crc,uint32_t version);
#endif
