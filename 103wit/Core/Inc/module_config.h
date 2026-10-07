#ifndef __MODULE_CONFIG_H
#define __MODULE_CONFIG_H

#include "main.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    float gyro_scale[3];
    float mag_offset[3];
    float mag_matrix[9];
} ModuleCalibration;

void ModuleConfig_Load(void);
const ModuleCalibration *ModuleConfig_Get(void);
uint8_t ModuleConfig_SetGyroScale(const float scale[3], uint8_t save);
uint8_t ModuleConfig_SetMagCalibration(const float offset[3],
                                       const float matrix[9], uint8_t save);
uint8_t ModuleConfig_ResetMagCalibration(uint8_t save);
uint8_t ModuleConfig_Save(void);

#ifdef __cplusplus
}
#endif

#endif
