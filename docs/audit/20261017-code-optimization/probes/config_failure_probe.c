#include "module_config.h"
#include "imu_vqf.h"
#include <string.h>
#include "C:/Users/Administrator/Desktop/407/103wit/Core/Src/module_config.c"
static float active_scale[3],active_offset[3],active_matrix[9];
volatile unsigned gyro_return,gyro_applied,gyro_cached,mag_return,mag_applied,mag_cached;
HAL_StatusTypeDef HAL_FLASH_Unlock(void){return HAL_OK;}
HAL_StatusTypeDef HAL_FLASH_Lock(void){return HAL_OK;}
HAL_StatusTypeDef HAL_FLASHEx_Erase(FLASH_EraseInitTypeDef *e,uint32_t *error){(void)e;(void)error;return HAL_ERROR;}
HAL_StatusTypeDef HAL_FLASH_Program(uint32_t type,uint32_t addr,uint64_t data){(void)type;(void)addr;(void)data;return HAL_ERROR;}
uint8_t ImuVqf_SetGyroScale(const float s[3]){memcpy(active_scale,s,12);return 1;}
void ImuVqf_SetMagCalibration(const float o[3],const float m[9]){memcpy(active_offset,o,12);memcpy(active_matrix,m,36);}
int main(void){float s[3]={1.1f,1.0f,1.0f},o[3]={123,0,0},m[9]={1,0,0,0,1,0,0,0,1};
 gyro_return=ModuleConfig_SetGyroScale(s,1);gyro_applied=active_scale[0]==1.1f;gyro_cached=ModuleConfig_Get()->gyro_scale[0]==1.1f;
 mag_return=ModuleConfig_SetMagCalibration(o,m,1);mag_applied=active_offset[0]==123;mag_cached=ModuleConfig_Get()->mag_offset[0]==123;
 return !(gyro_return==0&&gyro_applied&&gyro_cached&&mag_return==0&&mag_applied&&mag_cached);
}
