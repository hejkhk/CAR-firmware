#include "@ROOT@/103wit/Core/Src/module_config.c"
static ModuleCalibration active;
static unsigned fault, fail_word, calls, apply_calls, unlock_calls;
volatile unsigned tests_run;
#define CHECK(x) do { tests_run++; if(!(x)) return __LINE__; } while(0)
HAL_StatusTypeDef HAL_FLASH_Unlock(void){unlock_calls++;return fault==1?HAL_ERROR:HAL_OK;}
HAL_StatusTypeDef HAL_FLASH_Lock(void){return fault==5?HAL_ERROR:HAL_OK;}
HAL_StatusTypeDef HAL_FLASHEx_Erase(FLASH_EraseInitTypeDef *e,uint32_t *error){
 (void)error;if(fault==2)return HAL_ERROR;
 memset((void *)e->PageAddress,0xff,1024);return HAL_OK;
}
HAL_StatusTypeDef HAL_FLASH_Program(uint32_t type,uint32_t addr,uint64_t data){
 (void)type;if(fault==3 && calls++==fail_word)return HAL_ERROR;
 *(uint32_t *)addr=(uint32_t)data;
 if(fault==4 && addr==MODULE_CONFIG_FLASH_ADDR)*(uint32_t *)addr=0;
 return HAL_OK;
}
uint8_t ImuVqf_SetGyroScale(const float s[3]){apply_calls++;memcpy(active.gyro_scale,s,12);return 1;}
void ImuVqf_SetMagCalibration(const float o[3],const float m[9]){apply_calls++;memcpy(active.mag_offset,o,12);memcpy(active.mag_matrix,m,36);}
static void reset(void){
 memset((void *)MODULE_CONFIG_FLASH_ADDR,0xff,1024);ModuleConfig_Load();
 active=*ModuleConfig_Get();fault=calls=apply_calls=unlock_calls=0;
}
int main(void){
 float s[3]={1.1f,1.01f,.9f},o[3]={123,4,5},m[9]={2,0,0,0,2,0,0,0,2};
 ModuleCalibration previous,loaded;unsigned op,f,n,result;
 for(op=0;op<3;op++)for(f=1;f<=5;f++){
  for(n=0;n<(f==3?sizeof(ModuleConfigImage)/4:1);n++){
   reset();
   if(op==2){CHECK(ModuleConfig_SetMagCalibration(o,m,0));}
   previous=active;fault=f;fail_word=n;apply_calls=0;
   result=op==0?ModuleConfig_SetGyroScale(s,1):op==1?ModuleConfig_SetMagCalibration(o,m,1):ModuleConfig_ResetMagCalibration(1);
   CHECK(result==0);CHECK(!memcmp(&previous,ModuleConfig_Get(),sizeof(previous)));
   CHECK(!memcmp(&previous,&active,sizeof(previous)));CHECK(apply_calls==0);
  }
 }
 reset();CHECK(ModuleConfig_SetGyroScale(s,1));CHECK(active.gyro_scale[0]==1.1f);
 loaded=*ModuleConfig_Get();memset(&g_calibration,0,sizeof(g_calibration));ModuleConfig_Load();
 CHECK(!memcmp(&loaded,ModuleConfig_Get(),sizeof(loaded)));
 CHECK(ModuleConfig_SetMagCalibration(o,m,1));CHECK(active.mag_offset[0]==123);
 CHECK(ModuleConfig_ResetMagCalibration(1));CHECK(active.mag_offset[0]==0&&active.mag_matrix[0]==1);
 loaded=*ModuleConfig_Get();ModuleConfig_Load();CHECK(!memcmp(&loaded,ModuleConfig_Get(),sizeof(loaded)));
 reset();fault=2;
 CHECK(ModuleConfig_SetGyroScale(s,0));CHECK(ModuleConfig_SetMagCalibration(o,m,0));CHECK(ModuleConfig_ResetMagCalibration(0));
 CHECK(unlock_calls==0);s[0]=2;CHECK(!ModuleConfig_SetGyroScale(s,1));CHECK(!ModuleConfig_SetGyroScale(0,1));
 CHECK(!ModuleConfig_SetMagCalibration(0,m,1));m[0]=11;CHECK(!ModuleConfig_SetMagCalibration(o,m,1));CHECK(unlock_calls==0);
 return 0;
}
