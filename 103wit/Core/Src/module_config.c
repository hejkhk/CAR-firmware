#include "module_config.h"
#include "imu_vqf.h"
#include <math.h>
#include <stddef.h>
#include <string.h>

#define MODULE_CONFIG_FLASH_ADDR  0x0800FC00u
#define MODULE_CONFIG_MAGIC       0x31465156u /* "VQF1" */
#define MODULE_CONFIG_VERSION     1u

typedef struct
{
    uint32_t magic;
    uint16_t version;
    uint16_t size;
    ModuleCalibration calibration;
    uint32_t checksum;
} ModuleConfigImage;

static ModuleCalibration g_calibration;

static uint32_t checksum32(const uint8_t *data, uint32_t length)
{
    uint32_t hash = 2166136261u;
    uint32_t i;
    for (i = 0u; i < length; ++i)
    {
        hash ^= data[i];
        hash *= 16777619u;
    }
    return hash;
}

static void set_defaults(void)
{
    uint8_t i;
    memset(&g_calibration, 0, sizeof(g_calibration));
    g_calibration.gyro_scale[0] = 1.0f;
    g_calibration.gyro_scale[1] = 1.0f;
    g_calibration.gyro_scale[2] = 1.0f;
    for (i = 0u; i < 3u; ++i)
        g_calibration.mag_matrix[i * 3u + i] = 1.0f;
}

static uint8_t finite_in_range(float value, float min_value, float max_value)
{
    return (isfinite(value) && value >= min_value && value <= max_value) ? 1u : 0u;
}

void ModuleConfig_Load(void)
{
    const ModuleConfigImage *image =
        (const ModuleConfigImage *)MODULE_CONFIG_FLASH_ADDR;
    uint32_t expected;

    set_defaults();
    if (image->magic != MODULE_CONFIG_MAGIC ||
        image->version != MODULE_CONFIG_VERSION ||
        image->size != sizeof(ModuleConfigImage))
        return;
    expected = checksum32((const uint8_t *)image,
                          (uint32_t)offsetof(ModuleConfigImage, checksum));
    if (expected != image->checksum)
        return;
    memcpy(&g_calibration, &image->calibration, sizeof(g_calibration));
}

const ModuleCalibration *ModuleConfig_Get(void)
{
    return &g_calibration;
}

static uint8_t save_calibration(const ModuleCalibration *calibration)
{
    ModuleConfigImage image;
    FLASH_EraseInitTypeDef erase;
    uint32_t page_error = 0u;
    const uint32_t *words;
    uint32_t i;
    HAL_StatusTypeDef status = HAL_OK;

    memset(&image, 0, sizeof(image));
    image.magic = MODULE_CONFIG_MAGIC;
    image.version = MODULE_CONFIG_VERSION;
    image.size = sizeof(ModuleConfigImage);
    image.calibration = *calibration;
    image.checksum = checksum32((const uint8_t *)&image,
                                (uint32_t)offsetof(ModuleConfigImage, checksum));

    erase.TypeErase = FLASH_TYPEERASE_PAGES;
    erase.Banks = FLASH_BANK_1;
    erase.PageAddress = MODULE_CONFIG_FLASH_ADDR;
    erase.NbPages = 1u;
    words = (const uint32_t *)&image;

    if (HAL_FLASH_Unlock() != HAL_OK)
        return 0u;
    if (HAL_FLASHEx_Erase(&erase, &page_error) != HAL_OK)
        status = HAL_ERROR;
    if (status == HAL_OK)
    {
        for (i = 0u; i < (sizeof(image) + 3u) / 4u; ++i)
        {
            if (HAL_FLASH_Program(FLASH_TYPEPROGRAM_WORD,
                                  MODULE_CONFIG_FLASH_ADDR + i * 4u,
                                  words[i]) != HAL_OK)
            {
                status = HAL_ERROR;
                break;
            }
        }
    }
    if (HAL_FLASH_Lock() != HAL_OK)
        status = HAL_ERROR;
    /* HAL返回成功仍逐字节回读；失败时只报告保存失败，不先改运行校准。 */
    if (status == HAL_OK &&
        memcmp((const void *)MODULE_CONFIG_FLASH_ADDR, &image, sizeof(image)) != 0)
        status = HAL_ERROR;
    return (status == HAL_OK) ? 1u : 0u;
}

uint8_t ModuleConfig_Save(void)
{
    return save_calibration(&g_calibration);
}

uint8_t ModuleConfig_SetGyroScale(const float scale[3], uint8_t save)
{
    ModuleCalibration next = g_calibration;
    uint8_t i;
    if (scale == 0)
        return 0u;
    for (i = 0u; i < 3u; ++i)
    {
        if (!finite_in_range(scale[i], 0.8f, 1.2f))
            return 0u;
    }
    memcpy(next.gyro_scale, scale, sizeof(next.gyro_scale));
    if (save && !save_calibration(&next))
        return 0u;
    /* 与ImuVqf_SetGyroScale使用相同有限范围，校验通过后该调用不会失败。
     * 先保存再应用，避免失败后反复缩放bias造成运行状态与ACK不一致。 */
    (void)ImuVqf_SetGyroScale(next.gyro_scale);
    g_calibration = next;
    return 1u;
}

uint8_t ModuleConfig_SetMagCalibration(const float offset[3],
                                       const float matrix[9], uint8_t save)
{
    ModuleCalibration next = g_calibration;
    uint8_t i;
    if (offset == 0 || matrix == 0)
        return 0u;
    for (i = 0u; i < 3u; ++i)
    {
        if (!finite_in_range(offset[i], -32768.0f, 32767.0f))
            return 0u;
    }
    for (i = 0u; i < 9u; ++i)
    {
        if (!finite_in_range(matrix[i], -10.0f, 10.0f))
            return 0u;
    }
    memcpy(next.mag_offset, offset, sizeof(next.mag_offset));
    memcpy(next.mag_matrix, matrix, sizeof(next.mag_matrix));
    if (save && !save_calibration(&next))
        return 0u;
    ImuVqf_SetMagCalibration(next.mag_offset, next.mag_matrix);
    g_calibration = next;
    return 1u;
}

uint8_t ModuleConfig_ResetMagCalibration(uint8_t save)
{
    const float offset[3] = {0.0f, 0.0f, 0.0f};
    const float matrix[9] = {1.0f, 0.0f, 0.0f, 0.0f, 1.0f,
                             0.0f, 0.0f, 0.0f, 1.0f};
    return ModuleConfig_SetMagCalibration(offset, matrix, save);
}
