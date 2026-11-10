#include "../../../F407Project/Core/Inc/firmware_version.h"
#include "module_gateway.h"
#include "imu_vqf.h"
#include "module_config.h"
#include "pps_capture.h"
#include <string.h>

extern I2C_HandleTypeDef hi2c1;
extern UART_HandleTypeDef huart1;

/* ============================================================
 * USB Gateway V0.4 + VQF 6D
 *
 * CMD 0x01 : ECHO
 * CMD 0x02 : 通用 I2C
 * CMD 0x03 : CAN
 * CMD 0x10 : JY901B / JY90x I2C 专用命令
 *
 * 串口帧：AA 55 | CMD | SEQ | LEN_L LEN_H | PAYLOAD | CRC16
 * ============================================================ */

#define GW_HEAD1                 0xAA
#define GW_HEAD2                 0x55

#define GW_CMD_ECHO              0x01
#define GW_CMD_I2C               0x02
#define GW_CMD_CAN               0x03
#define GW_CMD_JY901B            0x10

#define GW_RSP_ECHO              0x81
#define GW_RSP_I2C               0x82
#define GW_RSP_CAN               0x83
#define GW_RSP_JY901B            0x90
#define GW_RSP_ERROR             0xFF

#define GW_STATUS_OK             0
#define GW_STATUS_BAD_PAYLOAD    1
#define GW_STATUS_I2C_TX_FAIL    2
#define GW_STATUS_I2C_RX_FAIL    3
#define GW_STATUS_CAN_TX_FAIL    4
#define GW_STATUS_CAN_TIMEOUT    5
#define GW_STATUS_ACTION_FAIL    6
#define GW_STATUS_UNSUPPORTED    7

#define GW_MAX_PAYLOAD           256
#define GW_RX_RING_SIZE          1024
#define GW_I2C_TIMEOUT_MS        100
#define GW_UART_RX_DMA_SIZE      128u

/* 通用 I2C OP */
#define I2C_OP_WRITE             0
#define I2C_OP_READ              1
#define I2C_OP_WRITE_READ        2
#define I2C_OP_MEM_READ8         3
#define I2C_OP_MEM_WRITE8        4

/* JY901B 子命令 */
#define JY_SUB_SCAN              0x01
#define JY_SUB_READ_REGS         0x02
#define JY_SUB_WRITE_REG         0x03
#define JY_SUB_ACTION            0x04
#define JY_SUB_PING              0x05
#define JY_SUB_MAG_PARAMS        0x06
#define JY_SUB_GYRO_AUTO_CFG     0x07
#define JY_SUB_VQF_CONTROL       0x08
#define JY_SUB_VQF_GET           0x09
#define JY_SUB_VQF_MOTION        0x0A
#define JY_SUB_VQF_TUNING        0x0B
#define JY_SUB_MAG_CAL_MATRIX    0x0C
#define JY_SUB_TIME_SYNC         0x0D
#define JY_SUB_PROTOCOL_INFO     0x0E
#define JY_SUB_UART_RECOVERY     0x0F

#define GW_PROTOCOL_MAJOR       1u
#define GW_PROTOCOL_MINOR       3u
#define GW_FIRMWARE_MAJOR       1u
#define GW_FIRMWARE_MINOR       1u
#define GW_FIRMWARE_PATCH       8u
#define GW_VQF_SCHEMA_VERSION   2u
#define GW_BUILD_ID             CAR_FIRMWARE_BUILD_ID
#define GW_CAP_UART_RECOVERY_DIAG 0x00000080u
#define GW_CAPABILITIES         (0x0000007Fu | GW_CAP_UART_RECOVERY_DIAG | 0x00000200u | 0x00000400u | 0x00000800u | 0x00001000u)
#define GW_UART_RECOVERY_SCHEMA_VERSION 1u
#define GW_UART_RX_RETRY_MS      10u

/* JY901B 写标志 */
#define JY_WRITE_UNLOCK          0x01
#define JY_WRITE_SAVE            0x02

/* JY901B 快捷动作 */
#define JY_ACT_UNLOCK            0
#define JY_ACT_SAVE              1
#define JY_ACT_REBOOT            2
#define JY_ACT_FACTORY_RESET     3
#define JY_ACT_ACC_CALI_START    4
#define JY_ACT_ACC_CALI_STOP     5
#define JY_ACT_HEIGHT_ZERO       6
#define JY_ACT_YAW_ZERO          7
#define JY_ACT_MAG_SPHERE_START  8
#define JY_ACT_MAG_DUAL_START    9
#define JY_ACT_MAG_STOP          10
#define JY_ACT_ANGLE_REFERENCE   11
#define JY_ACT_NORMAL_MODE       12

/* JY901/JY90x 文档中用到的寄存器 */
#define JY_REG_SAVE              0x00
#define JY_REG_CALSW             0x01
#define JY_REG_HXOFFSET          0x0B
#define JY_REG_MAGRANGX          0x1C
#define JY_REG_IICADDR           0x1A
#define JY_REG_VERSION           0x2E
#define JY_REG_GYROCALITHR       0x61
#define JY_REG_GYROCALTIME       0x63
#define JY_REG_KEY               0x69
#define JY_KEY_UNLOCK            0xB588

#define JY_SAVE_PARAM            0x0000
#define JY_SAVE_FACTORY          0x0001
#define JY_SAVE_REBOOT           0x00FF

#define JY_CAL_NORMAL            0x0000
#define JY_CAL_ACC               0x0001
#define JY_CAL_HEIGHT_ZERO       0x0003
#define JY_CAL_YAW_ZERO          0x0004
#define JY_CAL_MAG_SPHERE        0x0007
#define JY_CAL_ANGLE_REF         0x0008
#define JY_CAL_MAG_DUAL          0x0009

static volatile uint16_t g_rx_head = 0;
static volatile uint16_t g_rx_tail = 0;
static uint8_t g_rx_ring[GW_RX_RING_SIZE];
static uint8_t g_uart_rx_dma[GW_UART_RX_DMA_SIZE];
static uint16_t g_uart_rx_pos;
static uint8_t g_uart_tx_buf[2 + 1 + 1 + 2 + GW_MAX_PAYLOAD + 2];
static uint8_t g_uart_tx_pending[2 + 1 + 1 + 2 + GW_MAX_PAYLOAD + 2];
static volatile uint16_t g_uart_tx_len;
static volatile uint16_t g_uart_tx_pending_len;
static volatile uint32_t g_uart_tx_drop_count;
static volatile uint32_t g_uart_rx_overflow_count;
static volatile uint32_t g_uart_error_count;
static volatile uint32_t g_uart_crc_error_count;
static volatile uint32_t g_uart_line_error_count;
static volatile uint32_t g_uart_dma_error_count;
static volatile uint32_t g_uart_rx_abort_attempt_count;
static volatile uint32_t g_uart_rx_abort_fail_count;
static volatile uint32_t g_uart_rx_restart_attempt_count;
static volatile uint32_t g_uart_rx_restart_fail_count;
static volatile uint32_t g_uart_rx_restart_success_count;
static volatile uint32_t g_uart_tx_abort_count;
static volatile uint32_t g_uart_last_error_code;
static volatile uint8_t g_uart_rx_running;
static volatile uint8_t g_uart_rx_recovery_state;
static uint32_t g_uart_rx_retry_after_ms;
static uint64_t g_boot_id;
static uint32_t g_reset_cause;

typedef enum
{
    UART_RX_RECOVERY_IDLE = 0,
    UART_RX_RECOVERY_ABORT,
    UART_RX_RECOVERY_START
} UartRxRecoveryState;

typedef enum
{
    PS_WAIT_AA = 0,
    PS_WAIT_55,
    PS_CMD,
    PS_SEQ,
    PS_LEN_L,
    PS_LEN_H,
    PS_PAYLOAD,
    PS_CRC_L,
    PS_CRC_H
} ParserState;

static ParserState g_ps = PS_WAIT_AA;
static uint8_t  g_cmd = 0;
static uint8_t  g_seq = 0;
static uint16_t g_len = 0;
static uint16_t g_payload_pos = 0;
static uint16_t g_crc_recv = 0;
static uint8_t  g_payload[GW_MAX_PAYLOAD];

static void gateway_init_identity(void)
{
    uint32_t uid0;
    uint32_t uid1;
    uint32_t uid2;
    uint32_t uid_mix;
    uint16_t boot_counter;
    uint32_t entropy;

    g_reset_cause = RCC->CSR;
    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_RCC_BKP_CLK_ENABLE();
    PWR->CR |= PWR_CR_DBP;
    boot_counter = (uint16_t)BKP->DR1;
    boot_counter++;
    if (boot_counter == 0u) boot_counter = 1u;
    BKP->DR1 = boot_counter;

    uid0 = *(const uint32_t *)0x1FFFF7E8u;
    uid1 = *(const uint32_t *)0x1FFFF7ECu;
    uid2 = *(const uint32_t *)0x1FFFF7F0u;
    uid_mix = uid0 ^ (uid1 << 7) ^ (uid1 >> 25) ^
              (uid2 << 13) ^ (uid2 >> 19);
    entropy = DWT->CYCCNT ^ HAL_GetTick() ^ g_reset_cause;
    /* 启动标识用于让 407 区分重启前后的时间轴；数值本身不是同步后的时间。 */
    g_boot_id = ((uint64_t)uid_mix << 32) |
                ((uint64_t)boot_counter << 16) |
                (uint64_t)(entropy & 0xFFFFu);
    __HAL_RCC_CLEAR_RESET_FLAGS();
}

/* ========================= 基础工具 ========================= */
static uint16_t rd_u16_le(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_u32_le(const uint8_t *p)
{
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static uint64_t rd_u64_le(const uint8_t *p)
{
    uint64_t value = 0u;
    uint8_t i;
    for (i = 0u; i < 8u; ++i)
        value |= (uint64_t)p[i] << (i * 8u);
    return value;
}

static float rd_f32_le(const uint8_t *p)
{
    union { uint32_t u; float f; } value;
    value.u = rd_u32_le(p);
    return value.f;
}

static void wr_u16_le(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)((v >> 8) & 0xFF);
}

static void wr_u32_le(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFF);
    p[1] = (uint8_t)((v >> 8) & 0xFF);
    p[2] = (uint8_t)((v >> 16) & 0xFF);
    p[3] = (uint8_t)((v >> 24) & 0xFF);
}

static void wr_u64_le(uint8_t *p, uint64_t v)
{
    uint8_t i;
    for (i = 0u; i < 8u; ++i)
        p[i] = (uint8_t)(v >> (i * 8u));
}

static void wr_f32_le(uint8_t *p, float v)
{
    union { uint32_t u; float f; } value;
    value.f = v;
    wr_u32_le(p, value.u);
}

static uint8_t float_is_finite(float value)
{
    union { uint32_t u; float f; } raw;
    raw.f = value;
    return (raw.u & 0x7F800000u) != 0x7F800000u;
}

/* CRC-16/CCITT-FALSE: poly=0x1021, init=0xFFFF */
static uint16_t crc16_ccitt(const uint8_t *data, uint16_t len)
{
    uint16_t crc = 0xFFFF;
    uint16_t i;
    uint8_t bit;

    for (i = 0; i < len; i++)
    {
        crc ^= ((uint16_t)data[i] << 8);
        for (bit = 0; bit < 8; bit++)
        {
            if (crc & 0x8000)
                crc = (uint16_t)((crc << 1) ^ 0x1021);
            else
                crc <<= 1;
        }
    }
    return crc;
}

static int ring_pop(uint8_t *out)
{
    if (g_rx_tail == g_rx_head)
        return 0;

    *out = g_rx_ring[g_rx_tail];
    g_rx_tail = (uint16_t)((g_rx_tail + 1) % GW_RX_RING_SIZE);
    return 1;
}

static int uart_send_nonblocking(const uint8_t *data, uint16_t len)
{
    uint32_t primask;

    if (len > sizeof(g_uart_tx_buf))
        return -1;

    primask = __get_PRIMASK();
    __disable_irq();
    if (g_uart_tx_len == 0u)
    {
        memcpy(g_uart_tx_buf, data, len);
        g_uart_tx_len = len;
        if (!primask) __enable_irq();
        if (HAL_UART_Transmit_DMA(&huart1, g_uart_tx_buf, len) != HAL_OK)
        {
            g_uart_tx_len = 0u;
            g_uart_tx_drop_count++;
            return -1;
        }
        return 0;
    }

    if (g_uart_tx_pending_len == 0u)
    {
        memcpy(g_uart_tx_pending, data, len);
        g_uart_tx_pending_len = len;
        if (!primask) __enable_irq();
        return 0;
    }
    if (!primask) __enable_irq();
    g_uart_tx_drop_count++;
    return -1;
}

static void send_frame(uint8_t cmd, uint8_t seq, const uint8_t *payload, uint16_t len)
{
    uint8_t frame[2 + 1 + 1 + 2 + GW_MAX_PAYLOAD + 2];
    uint16_t pos = 0;
    uint16_t crc;

    if (len > GW_MAX_PAYLOAD)
        return;

    frame[pos++] = GW_HEAD1;
    frame[pos++] = GW_HEAD2;
    frame[pos++] = cmd;
    frame[pos++] = seq;
    frame[pos++] = (uint8_t)(len & 0xFF);
    frame[pos++] = (uint8_t)((len >> 8) & 0xFF);

    if (len > 0 && payload != NULL)
    {
        memcpy(&frame[pos], payload, len);
        pos += len;
    }

    crc = crc16_ccitt(&frame[2], (uint16_t)(4 + len));
    frame[pos++] = (uint8_t)(crc & 0xFF);
    frame[pos++] = (uint8_t)((crc >> 8) & 0xFF);

    (void)uart_send_nonblocking(frame, pos);
}

static void send_error(uint8_t seq, uint8_t source_cmd, uint8_t status)
{
    uint8_t payload[2];
    payload[0] = source_cmd;
    payload[1] = status;
    send_frame(GW_RSP_ERROR, seq, payload, 2);
}

/* ========================= ECHO ========================= */
static void handle_echo(uint8_t seq, const uint8_t *payload, uint16_t len)
{
    send_frame(GW_RSP_ECHO, seq, payload, len);
}

/* ========================= 通用 I2C =========================
 * 请求保持原 V0.1 结构：
 * ADDR7 | OP | RX_LEN(LE16) | TX_LEN(LE16) | TX_DATA...
 *
 * OP=0 普通写
 * OP=1 普通读
 * OP=2 普通写后读（两次独立事务）
 * OP=3 8位寄存器读：TX_DATA[0]=寄存器地址，使用 HAL_I2C_Mem_Read
 * OP=4 8位寄存器写：TX_DATA[0]=寄存器地址，后面是数据
 */
static void handle_i2c(uint8_t seq, const uint8_t *payload, uint16_t len)
{
    uint8_t rsp[1 + 1 + 2 + GW_MAX_PAYLOAD];
    uint8_t addr7;
    uint8_t op;
    uint16_t rx_len;
    uint16_t tx_len;
    uint16_t dev_addr;
    uint8_t status = GW_STATUS_OK;

    if (len < 6)
    {
        send_error(seq, GW_CMD_I2C, GW_STATUS_BAD_PAYLOAD);
        return;
    }

    addr7 = payload[0];
    op = payload[1];
    rx_len = rd_u16_le(&payload[2]);
    tx_len = rd_u16_le(&payload[4]);

    if (addr7 > 0x7F || op > I2C_OP_MEM_WRITE8 ||
        tx_len > GW_MAX_PAYLOAD ||
        rx_len > (GW_MAX_PAYLOAD - 4) ||
        len != (uint16_t)(6 + tx_len))
    {
        send_error(seq, GW_CMD_I2C, GW_STATUS_BAD_PAYLOAD);
        return;
    }

    dev_addr = (uint16_t)(addr7 << 1);

    if (op == I2C_OP_WRITE)
    {
        if (tx_len > 0 &&
            HAL_I2C_Master_Transmit(&hi2c1, dev_addr,
                                    (uint8_t *)&payload[6], tx_len,
                                    GW_I2C_TIMEOUT_MS) != HAL_OK)
            status = GW_STATUS_I2C_TX_FAIL;
        rx_len = 0;
    }
    else if (op == I2C_OP_READ)
    {
        if (rx_len > 0 &&
            HAL_I2C_Master_Receive(&hi2c1, dev_addr,
                                   &rsp[4], rx_len,
                                   GW_I2C_TIMEOUT_MS) != HAL_OK)
        {
            status = GW_STATUS_I2C_RX_FAIL;
            rx_len = 0;
        }
    }
    else if (op == I2C_OP_WRITE_READ)
    {
        if (tx_len > 0 &&
            HAL_I2C_Master_Transmit(&hi2c1, dev_addr,
                                    (uint8_t *)&payload[6], tx_len,
                                    GW_I2C_TIMEOUT_MS) != HAL_OK)
        {
            status = GW_STATUS_I2C_TX_FAIL;
            rx_len = 0;
        }
        else if (rx_len > 0 &&
                 HAL_I2C_Master_Receive(&hi2c1, dev_addr,
                                        &rsp[4], rx_len,
                                        GW_I2C_TIMEOUT_MS) != HAL_OK)
        {
            status = GW_STATUS_I2C_RX_FAIL;
            rx_len = 0;
        }
    }
    else if (op == I2C_OP_MEM_READ8)
    {
        if (tx_len != 1)
        {
            send_error(seq, GW_CMD_I2C, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        if (rx_len > 0 &&
            HAL_I2C_Mem_Read(&hi2c1, dev_addr,
                             payload[6], I2C_MEMADD_SIZE_8BIT,
                             &rsp[4], rx_len,
                             GW_I2C_TIMEOUT_MS) != HAL_OK)
        {
            status = GW_STATUS_I2C_RX_FAIL;
            rx_len = 0;
        }
    }
    else /* I2C_OP_MEM_WRITE8 */
    {
        if (tx_len < 2)
        {
            send_error(seq, GW_CMD_I2C, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        if (HAL_I2C_Mem_Write(&hi2c1, dev_addr,
                              payload[6], I2C_MEMADD_SIZE_8BIT,
                              (uint8_t *)&payload[7], (uint16_t)(tx_len - 1),
                              GW_I2C_TIMEOUT_MS) != HAL_OK)
            status = GW_STATUS_I2C_TX_FAIL;

        rx_len = 0;
    }

    rsp[0] = status;
    rsp[1] = addr7;
    wr_u16_le(&rsp[2], rx_len);
    send_frame(GW_RSP_I2C, seq, rsp, (uint16_t)(4 + rx_len));
}

/* ========================= JY901B / JY90x ========================= */
static HAL_StatusTypeDef jy_read_regs(uint8_t addr7,
                                      uint8_t start_reg,
                                      uint8_t reg_count,
                                      uint8_t *out)
{
    uint16_t byte_count = (uint16_t)reg_count * 2u;
    return HAL_I2C_Mem_Read(&hi2c1,
                            (uint16_t)(addr7 << 1),
                            start_reg,
                            I2C_MEMADD_SIZE_8BIT,
                            out,
                            byte_count,
                            GW_I2C_TIMEOUT_MS);
}

static HAL_StatusTypeDef jy_write_word(uint8_t addr7,
                                       uint8_t reg,
                                       uint16_t value)
{
    uint8_t data[2];
    data[0] = (uint8_t)(value & 0xFF);       /* 文档要求低字节在前 */
    data[1] = (uint8_t)((value >> 8) & 0xFF);

    return HAL_I2C_Mem_Write(&hi2c1,
                             (uint16_t)(addr7 << 1),
                             reg,
                             I2C_MEMADD_SIZE_8BIT,
                             data,
                             2,
                             GW_I2C_TIMEOUT_MS);
}

static uint8_t jy_unlock(uint8_t addr7)
{
    return (jy_write_word(addr7, JY_REG_KEY, JY_KEY_UNLOCK) == HAL_OK)
           ? GW_STATUS_OK : GW_STATUS_I2C_TX_FAIL;
}

static uint8_t jy_save(uint8_t addr7)
{
    return (jy_write_word(addr7, JY_REG_SAVE, JY_SAVE_PARAM) == HAL_OK)
           ? GW_STATUS_OK : GW_STATUS_I2C_TX_FAIL;
}

static uint8_t jy_do_cal_and_save(uint8_t addr7, uint16_t cal_value)
{
    if (jy_unlock(addr7) != GW_STATUS_OK)
        return GW_STATUS_I2C_TX_FAIL;

    HAL_Delay(200);

    if (jy_write_word(addr7, JY_REG_CALSW, cal_value) != HAL_OK)
        return GW_STATUS_ACTION_FAIL;

    HAL_Delay(200);

    if (jy_save(addr7) != GW_STATUS_OK)
        return GW_STATUS_ACTION_FAIL;

    return GW_STATUS_OK;
}

static uint8_t jy_action(uint8_t addr7, uint8_t action)
{
    uint8_t st;

    switch (action)
    {
        case JY_ACT_UNLOCK:
            return jy_unlock(addr7);

        case JY_ACT_SAVE:
            st = jy_unlock(addr7);
            if (st != GW_STATUS_OK) return st;
            HAL_Delay(200);
            return jy_save(addr7);

        case JY_ACT_REBOOT:
            st = jy_unlock(addr7);
            if (st != GW_STATUS_OK) return st;
            HAL_Delay(200);
            return (jy_write_word(addr7, JY_REG_SAVE, JY_SAVE_REBOOT) == HAL_OK)
                   ? GW_STATUS_OK : GW_STATUS_ACTION_FAIL;

        case JY_ACT_FACTORY_RESET:
            st = jy_unlock(addr7);
            if (st != GW_STATUS_OK) return st;
            HAL_Delay(200);
            return (jy_write_word(addr7, JY_REG_SAVE, JY_SAVE_FACTORY) == HAL_OK)
                   ? GW_STATUS_OK : GW_STATUS_ACTION_FAIL;

        case JY_ACT_ACC_CALI_START:
            st = jy_unlock(addr7);
            if (st != GW_STATUS_OK) return st;
            HAL_Delay(200);
            return (jy_write_word(addr7, JY_REG_CALSW, JY_CAL_ACC) == HAL_OK)
                   ? GW_STATUS_OK : GW_STATUS_ACTION_FAIL;

        case JY_ACT_ACC_CALI_STOP:
            return jy_do_cal_and_save(addr7, JY_CAL_NORMAL);

        case JY_ACT_HEIGHT_ZERO:
            return jy_do_cal_and_save(addr7, JY_CAL_HEIGHT_ZERO);

        case JY_ACT_YAW_ZERO:
            return jy_do_cal_and_save(addr7, JY_CAL_YAW_ZERO);

        case JY_ACT_MAG_SPHERE_START:
            st = jy_unlock(addr7);
            if (st != GW_STATUS_OK) return st;
            HAL_Delay(200);
            return (jy_write_word(addr7, JY_REG_CALSW, JY_CAL_MAG_SPHERE) == HAL_OK)
                   ? GW_STATUS_OK : GW_STATUS_ACTION_FAIL;

        case JY_ACT_MAG_DUAL_START:
            st = jy_unlock(addr7);
            if (st != GW_STATUS_OK) return st;
            HAL_Delay(200);
            return (jy_write_word(addr7, JY_REG_CALSW, JY_CAL_MAG_DUAL) == HAL_OK)
                   ? GW_STATUS_OK : GW_STATUS_ACTION_FAIL;

        case JY_ACT_MAG_STOP:
            return jy_do_cal_and_save(addr7, JY_CAL_NORMAL);

        case JY_ACT_ANGLE_REFERENCE:
            return jy_do_cal_and_save(addr7, JY_CAL_ANGLE_REF);

        case JY_ACT_NORMAL_MODE:
            return jy_do_cal_and_save(addr7, JY_CAL_NORMAL);

        default:
            return GW_STATUS_UNSUPPORTED;
    }
}

static void handle_jy901b(uint8_t seq, const uint8_t *payload, uint16_t len)
{
    uint8_t sub;
    uint8_t rsp[GW_MAX_PAYLOAD];

    if (len < 1)
    {
        send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
        return;
    }

    sub = payload[0];

    if (sub == JY_SUB_SCAN)
    {
        uint8_t count = 0;
        uint16_t addr;

        /* 回复：STATUS SUB COUNT ADDR... */
        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_SCAN;
        rsp[2] = 0;

        for (addr = 1; addr <= 0x7F; addr++)
        {
            if (HAL_I2C_IsDeviceReady(&hi2c1,
                                      (uint16_t)(addr << 1),
                                      1, 2) == HAL_OK)
            {
                if ((uint16_t)(3 + count) < GW_MAX_PAYLOAD)
                    rsp[3 + count++] = (uint8_t)addr;
            }
        }

        rsp[2] = count;
        send_frame(GW_RSP_JY901B, seq, rsp, (uint16_t)(3 + count));
        return;
    }

    if (sub == JY_SUB_READ_REGS)
    {
        uint8_t addr7;
        uint8_t start_reg;
        uint8_t reg_count;
        uint16_t byte_count;
        uint8_t status;

        if (len != 4)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        start_reg = payload[2];
        reg_count = payload[3];
        byte_count = (uint16_t)reg_count * 2u;

        if (addr7 == 0 || addr7 > 0x7F || reg_count == 0 ||
            (uint16_t)(5 + byte_count) > GW_MAX_PAYLOAD)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        status = (jy_read_regs(addr7, start_reg, reg_count, &rsp[5]) == HAL_OK)
                 ? GW_STATUS_OK : GW_STATUS_I2C_RX_FAIL;

        rsp[0] = status;
        rsp[1] = JY_SUB_READ_REGS;
        rsp[2] = addr7;
        rsp[3] = start_reg;
        rsp[4] = (status == GW_STATUS_OK) ? reg_count : 0;

        send_frame(GW_RSP_JY901B, seq, rsp,
                   (uint16_t)(5 + ((status == GW_STATUS_OK) ? byte_count : 0)));
        return;
    }

    if (sub == JY_SUB_MAG_PARAMS)
    {
        uint8_t addr7;
        uint8_t status = GW_STATUS_OK;

        /*
         * 回复：
         * STATUS SUB ADDR
         * HXOFFSET_L H ... HZOFFSET_L H
         * MAGRANGX_L H ... MAGRANGZ_L H
         *
         * 公开 IIC 协议没有提供“设备内部 3x3 磁场误差矩阵”寄存器。
         * 这里读取的是协议明确公开的 3 个磁场零偏 + 3 个磁场校准范围。
         */
        if (len != 2)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        if (addr7 == 0 || addr7 > 0x7F)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_MAG_PARAMS;
        rsp[2] = addr7;

        if (jy_read_regs(addr7, JY_REG_HXOFFSET, 3, &rsp[3]) != HAL_OK)
            status = GW_STATUS_I2C_RX_FAIL;

        if (status == GW_STATUS_OK &&
            jy_read_regs(addr7, JY_REG_MAGRANGX, 3, &rsp[9]) != HAL_OK)
            status = GW_STATUS_I2C_RX_FAIL;

        rsp[0] = status;
        send_frame(GW_RSP_JY901B, seq, rsp,
                   (status == GW_STATUS_OK) ? 15 : 3);
        return;
    }

    if (sub == JY_SUB_GYRO_AUTO_CFG)
    {
        uint8_t addr7;
        uint8_t op;
        uint8_t flags = 0;
        uint8_t status = GW_STATUS_OK;
        uint16_t threshold = 0;
        uint16_t cal_time = 0;
        uint8_t tmp[2];

        /*
         * 读取请求：
         * SUB ADDR OP(0)
         *
         * 写入请求：
         * SUB ADDR OP(1) FLAGS THR_L THR_H TIME_L TIME_H
         * FLAGS bit0 = 写完后保存
         *
         * 注意：用户提供的公开 IIC 文档只说明了 GYROCALITHR 和
         * GYROCALTIME 的作用，没有定义单独的“自动校准开/关”寄存器。
         * 因此这里不会猜测一个关闭值。
         */
        if (len < 3)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        op = payload[2];

        if (addr7 == 0 || addr7 > 0x7F || op > 1)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        if (op == 0)
        {
            if (len != 3)
            {
                send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
                return;
            }

            if (jy_read_regs(addr7, JY_REG_GYROCALITHR, 1, tmp) != HAL_OK)
                status = GW_STATUS_I2C_RX_FAIL;
            else
                threshold = rd_u16_le(tmp);

            if (status == GW_STATUS_OK)
            {
                if (jy_read_regs(addr7, JY_REG_GYROCALTIME, 1, tmp) != HAL_OK)
                    status = GW_STATUS_I2C_RX_FAIL;
                else
                    cal_time = rd_u16_le(tmp);
            }
        }
        else
        {
            if (len != 8)
            {
                send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
                return;
            }

            flags = payload[3];
            threshold = rd_u16_le(&payload[4]);
            cal_time = rd_u16_le(&payload[6]);

            status = jy_unlock(addr7);
            if (status == GW_STATUS_OK)
            {
                HAL_Delay(20);
                if (jy_write_word(addr7, JY_REG_GYROCALITHR, threshold) != HAL_OK)
                    status = GW_STATUS_I2C_TX_FAIL;
            }

            if (status == GW_STATUS_OK)
            {
                HAL_Delay(20);
                if (jy_write_word(addr7, JY_REG_GYROCALTIME, cal_time) != HAL_OK)
                    status = GW_STATUS_I2C_TX_FAIL;
            }

            if (status == GW_STATUS_OK && (flags & 0x01))
            {
                HAL_Delay(20);
                status = jy_save(addr7);
            }
        }

        rsp[0] = status;
        rsp[1] = JY_SUB_GYRO_AUTO_CFG;
        rsp[2] = addr7;
        rsp[3] = op;
        wr_u16_le(&rsp[4], threshold);
        wr_u16_le(&rsp[6], cal_time);

        send_frame(GW_RSP_JY901B, seq, rsp, 8);
        return;
    }

    if (sub == JY_SUB_WRITE_REG)
    {
        uint8_t addr7;
        uint8_t reg;
        uint8_t flags;
        uint16_t value;
        uint8_t status = GW_STATUS_OK;
        uint8_t effective_addr;

        /* SUB ADDR REG FLAGS VALUE_L VALUE_H */
        if (len != 6)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        reg = payload[2];
        flags = payload[3];
        value = rd_u16_le(&payload[4]);
        effective_addr = addr7;

        if (addr7 == 0 || addr7 > 0x7F)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        if ((flags & JY_WRITE_UNLOCK) && reg != JY_REG_KEY)
        {
            status = jy_unlock(addr7);
            if (status != GW_STATUS_OK)
                goto jy_write_done;
            HAL_Delay(20);
        }

        if (jy_write_word(addr7, reg, value) != HAL_OK)
        {
            status = GW_STATUS_I2C_TX_FAIL;
            goto jy_write_done;
        }

        /* 修改 IICADDR 后，设备可能立即切换，也可能保存/重启后切换。
         * 这里先探测新地址；保存时优先用实际能应答的地址。 */
        if (reg == JY_REG_IICADDR && value >= 1 && value <= 0x7F)
        {
            HAL_Delay(20);
            if (HAL_I2C_IsDeviceReady(&hi2c1,
                                      (uint16_t)((uint8_t)value << 1),
                                      2, 10) == HAL_OK)
                effective_addr = (uint8_t)value;
        }

        if (flags & JY_WRITE_SAVE)
        {
            HAL_Delay(20);
            if (jy_save(effective_addr) != GW_STATUS_OK)
            {
                /* 地址修改场景下再尝试旧地址一次 */
                if (effective_addr != addr7 && jy_save(addr7) == GW_STATUS_OK)
                    effective_addr = addr7;
                else
                    status = GW_STATUS_ACTION_FAIL;
            }
        }

jy_write_done:
        /* 回复：STATUS SUB EFFECTIVE_ADDR REG VALUE_L VALUE_H */
        rsp[0] = status;
        rsp[1] = JY_SUB_WRITE_REG;
        rsp[2] = effective_addr;
        rsp[3] = reg;
        wr_u16_le(&rsp[4], value);
        send_frame(GW_RSP_JY901B, seq, rsp, 6);
        return;
    }

    if (sub == JY_SUB_ACTION)
    {
        uint8_t addr7;
        uint8_t action;
        uint8_t status;

        if (len != 3)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        action = payload[2];

        if (addr7 == 0 || addr7 > 0x7F)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        status = jy_action(addr7, action);
        rsp[0] = status;
        rsp[1] = JY_SUB_ACTION;
        rsp[2] = addr7;
        rsp[3] = action;
        send_frame(GW_RSP_JY901B, seq, rsp, 4);
        return;
    }

    if (sub == JY_SUB_PING)
    {
        uint8_t addr7;
        uint8_t version_data[2];
        uint8_t status;

        if (len != 2)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        status = (jy_read_regs(addr7, JY_REG_VERSION, 1, version_data) == HAL_OK)
                 ? GW_STATUS_OK : GW_STATUS_I2C_RX_FAIL;

        rsp[0] = status;
        rsp[1] = JY_SUB_PING;
        rsp[2] = addr7;
        if (status == GW_STATUS_OK)
        {
            rsp[3] = version_data[0];
            rsp[4] = version_data[1];
            send_frame(GW_RSP_JY901B, seq, rsp, 5);
        }
        else
        {
            send_frame(GW_RSP_JY901B, seq, rsp, 3);
        }
        return;
    }

    if (sub == JY_SUB_VQF_CONTROL)
    {
        uint8_t addr7;
        uint8_t action;
        ImuVqfStatus status;

        /* ACTION: 0=stop, 1=start+reset, 2=reset, 3=6D, 4=9D,
         *         5=start without reset (preserve learned gyro bias).
         */
        if (len != 3)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        addr7 = payload[1];
        action = payload[2];
        if (addr7 == 0u || addr7 > 0x7Fu || action > 5u)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        ImuVqf_SetAddress(addr7);
        if (action == 0u)
            ImuVqf_SetEnabled(0u);
        else if (action == 1u)
        {
            ImuVqf_Reset();
            ImuVqf_SetEnabled(1u);
        }
        else if (action == 2u)
            ImuVqf_ZeroOrientation();
        else if (action == 3u || action == 4u)
            ImuVqf_SetFusionMode((action == 4u) ? 1u : 0u);
        else
            ImuVqf_SetEnabled(1u);

        ImuVqf_GetStatus(&status);
        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_VQF_CONTROL;
        rsp[2] = status.addr7;
        rsp[3] = status.enabled;
        wr_u16_le(&rsp[4], IMU_VQF_SAMPLE_PERIOD_MS);
        rsp[6] = status.use_magnetometer ? 9u : 6u;
        send_frame(GW_RSP_JY901B, seq, rsp, 7);
        return;
    }

    if (sub == JY_SUB_VQF_MOTION)
    {
        float vx;
        float wz;
        uint16_t validity_ms;

        /* Request: SUB VX_F32 WZ_F32 VALIDITY_MS_U16 (all little-endian). */
        if (len != 11)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        vx = rd_f32_le(&payload[1]);
        wz = rd_f32_le(&payload[5]);
        validity_ms = rd_u16_le(&payload[9]);
        if (!float_is_finite(vx) || !float_is_finite(wz))
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }
        Gateway_SetVehicleMotion(vx, wz, validity_ms);

        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_VQF_MOTION;
        wr_f32_le(&rsp[2], vx);
        wr_f32_le(&rsp[6], wz);
        wr_u16_le(&rsp[10], validity_ms);
        send_frame(GW_RSP_JY901B, seq, rsp, 12);
        return;
    }

    if (sub == JY_SUB_VQF_TUNING)
    {
        ImuVqfStatus status;
        float scale[3];
        uint8_t op;
        uint8_t ok = 1u;
        uint8_t i;

        /* OP 0: read; OP 1: set three little-endian float scales;
         * OP 2: restore all scales to 1.0. */
        if (len < 2u)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }
        op = payload[1];
        if (op == 0u && len != 2u)
            ok = 0u;
        else if (op == 1u && len == 14u)
        {
            for (i = 0u; i < 3u; ++i)
                scale[i] = rd_f32_le(&payload[2u + i * 4u]);
            ok = ModuleConfig_SetGyroScale(scale, 1u);
        }
        else if (op == 2u && len == 2u)
        {
            scale[0] = 1.0f;
            scale[1] = 1.0f;
            scale[2] = 1.0f;
            ok = ModuleConfig_SetGyroScale(scale, 1u);
        }
        else if (op != 0u)
            ok = 0u;

        ImuVqf_GetStatus(&status);
        rsp[0] = ok ? GW_STATUS_OK : GW_STATUS_BAD_PAYLOAD;
        rsp[1] = JY_SUB_VQF_TUNING;
        rsp[2] = op;
        for (i = 0u; i < 3u; ++i)
            wr_f32_le(&rsp[3u + i * 4u], status.gyro_scale[i]);
        send_frame(GW_RSP_JY901B, seq, rsp, 15u);
        return;
    }

    if (sub == JY_SUB_MAG_CAL_MATRIX)
    {
        const ModuleCalibration *calibration;
        float offset[3];
        float matrix[9];
        uint8_t op;
        uint8_t ok = 1u;
        uint8_t i;

        /* OP 0: read; OP 1: set and persist 3 offsets + 3x3 matrix;
         * OP 2: restore identity calibration and persist. */
        if (len < 2u)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }
        op = payload[1];
        if (op == 0u && len != 2u)
            ok = 0u;
        else if (op == 1u && len == 50u)
        {
            for (i = 0u; i < 3u; ++i)
                offset[i] = rd_f32_le(&payload[2u + i * 4u]);
            for (i = 0u; i < 9u; ++i)
                matrix[i] = rd_f32_le(&payload[14u + i * 4u]);
            ok = ModuleConfig_SetMagCalibration(offset, matrix, 1u);
        }
        else if (op == 2u && len == 2u)
            ok = ModuleConfig_ResetMagCalibration(1u);
        else if (op != 0u)
            ok = 0u;

        calibration = ModuleConfig_Get();
        rsp[0] = ok ? GW_STATUS_OK : GW_STATUS_ACTION_FAIL;
        rsp[1] = JY_SUB_MAG_CAL_MATRIX;
        rsp[2] = op;
        for (i = 0u; i < 3u; ++i)
            wr_f32_le(&rsp[3u + i * 4u], calibration->mag_offset[i]);
        for (i = 0u; i < 9u; ++i)
            wr_f32_le(&rsp[15u + i * 4u], calibration->mag_matrix[i]);
        send_frame(GW_RSP_JY901B, seq, rsp, 51u);
        return;
    }

    if (sub == JY_SUB_VQF_GET || sub == 0x11u || sub == 0x12u || sub == 0x13u)
    {
        ImuVqfStatus status;
        uint8_t flags = 0u;
        uint8_t i;

        if (len != 1)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        ImuVqf_GetStatus(&status);
        if (status.enabled) flags |= 0x01u;
        if (status.valid) flags |= 0x02u;
        if (status.rest_detected) flags |= 0x04u;
        if (status.motion_hint_fresh) flags |= 0x08u;
        if (status.vehicle_moving) flags |= 0x10u;
        if (status.i2c_fault) flags |= 0x20u;
        if (status.timing_overrun) flags |= 0x40u;
        if (status.use_magnetometer) flags |= 0x80u;

        if(sub==0x13u) {
            /* Dedicated inertial packet: old compact/full schemas untouched. */
            rsp[0]=GW_STATUS_OK;rsp[1]=sub;rsp[2]=flags;rsp[3]=status.addr7;
            wr_u32_le(rsp+4,status.sample_count);wr_u64_le(rsp+8,status.sample_time_us);
            for(i=0;i<4;i++)wr_f32_le(rsp+16+i*4,status.quat_wxyz[i]);
            wr_f32_le(rsp+32,status.roll_rad);wr_f32_le(rsp+36,status.pitch_rad);
            wr_f32_le(rsp+40,status.yaw_rad);wr_f32_le(rsp+44,status.yaw_unwrapped_rad);
            wr_f32_le(rsp+48,status.nav_yaw_rads);wr_f32_le(rsp+52,status.gyr_rads[0]);
            wr_f32_le(rsp+56,status.gyr_rads[1]);
            for(i=0;i<3;i++)wr_f32_le(rsp+60+4*i,status.level_acc_mps2[i]);
            send_frame(GW_RSP_JY901B,seq,rsp,72u);return;
        }
        if(sub==0x11u||sub==0x12u) {
            /* 源采样时刻原样传递，绝不改成串口发送/407接收时刻。 */
            rsp[0]=GW_STATUS_OK;rsp[1]=sub;rsp[2]=flags;rsp[3]=status.addr7;
            wr_u32_le(rsp+4,status.sample_count);wr_u64_le(rsp+8,status.sample_time_us);
            for(i=0;i<4;i++)wr_f32_le(rsp+16+i*4,status.quat_wxyz[i]);
            wr_f32_le(rsp+32,status.roll_rad);wr_f32_le(rsp+36,status.pitch_rad);
            wr_f32_le(rsp+40,status.yaw_rad);wr_f32_le(rsp+44,status.yaw_unwrapped_rad);
            /* 0x12仅追加真实采样同刻的Z角速度；旧0x11长度/布局完全不变。 */
            if(sub==0x12u)wr_f32_le(rsp+48,(float)status.raw_gyr[2]*0.0010652644360316953f*status.gyro_scale[2]);
            send_frame(GW_RSP_JY901B,seq,rsp,sub==0x12u?52u:48u);return;
        }
        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_VQF_GET;
        rsp[2] = flags;
        rsp[3] = status.addr7;
        wr_u32_le(&rsp[4], status.last_update_ms);
        wr_u32_le(&rsp[8], status.sample_count);
        wr_u32_le(&rsp[12], status.read_fail_count);
        wr_u32_le(&rsp[16], status.overrun_count);
        for (i = 0; i < 3; ++i)
        {
            wr_u16_le(&rsp[20 + i * 2u], (uint16_t)status.raw_acc[i]);
            wr_u16_le(&rsp[26 + i * 2u], (uint16_t)status.raw_gyr[i]);
            wr_f32_le(&rsp[64 + i * 4u], status.bias_rads[i]);
        }
        for (i = 0; i < 4; ++i)
            wr_f32_le(&rsp[32 + i * 4u], status.quat_wxyz[i]);
        wr_f32_le(&rsp[48], status.roll_rad);
        wr_f32_le(&rsp[52], status.pitch_rad);
        wr_f32_le(&rsp[56], status.yaw_rad);
        wr_f32_le(&rsp[60], status.yaw_unwrapped_rad);
        wr_f32_le(&rsp[76], status.bias_sigma_rads);
        wr_f32_le(&rsp[80], status.vehicle_vx_mps);
        wr_f32_le(&rsp[84], status.vehicle_wz_rads);
        for (i = 0; i < 3; ++i)
            wr_u16_le(&rsp[88 + i * 2u], (uint16_t)status.raw_mag[i]);
        rsp[94] = status.use_magnetometer ? 9u : 6u;
        rsp[95] = status.mag_disturbed;
        for (i = 0; i < 3; ++i)
            wr_f32_le(&rsp[96 + i * 4u], status.gyro_scale[i]);
        wr_f32_le(&rsp[108], status.measured_sample_period_ms);
        wr_u32_le(&rsp[112], status.filter_step_count);
        rsp[116] = status.effective_fusion_mode;
        rsp[117] = status.rest_bias_locked;
        /* Schema v2 makes magnetic semantics explicit:
         *   mag_used: 1 only while 9D actually contributes to output.
         *   mag_quality: 0=NOT_USED, 1=GOOD, 2=DISTURBED.
         * The legacy raw detector remains at byte 95 for diagnostics. */
        rsp[118] = status.effective_fusion_mode == 9u ? 1u : 0u;
        rsp[119] = !status.use_magnetometer ? 0u
                 : (status.mag_disturbed ? 2u : 1u);
        /* 保留样本在 103-1 本地时基上的时间，由 407 映射；不以串口发送时刻替换。 */
        wr_u64_le(&rsp[120], status.sample_time_us);
        wr_f32_le(&rsp[128], status.i2c_read_time_us);
        wr_f32_le(&rsp[132], status.schedule_late_us);
        wr_u32_le(&rsp[136], status.mag_update_count);
        wr_u32_le(&rsp[140], status.mag_duplicate_count);
        wr_f32_le(&rsp[144], status.max_sample_gap_ms);
        wr_u32_le(&rsp[148], status.yaw_gap_reject_count);
        rsp[152] = status.integration_bias_ready;
        rsp[153] = 0u;
        rsp[154] = 0u;
        rsp[155] = 0u;
        for (i = 0; i < 3; ++i)
            wr_f32_le(&rsp[156 + i * 4u], status.integration_bias_rads[i]);
        wr_f32_le(&rsp[168], status.processing_time_us);
        wr_f32_le(&rsp[172], status.max_processing_time_us);
        wr_f32_le(&rsp[176], status.max_i2c_read_time_us);
        wr_f32_le(&rsp[180], status.max_schedule_late_us);
        wr_u32_le(&rsp[184], status.timer_tick_count);
        wr_u32_le(&rsp[188], g_uart_tx_drop_count);
        wr_u32_le(&rsp[192], g_uart_rx_overflow_count);
        wr_u32_le(&rsp[196], g_uart_error_count);
        wr_u32_le(&rsp[200], g_uart_crc_error_count);
        wr_u32_le(&rsp[204], status.last_i2c_error);
        wr_u32_le(&rsp[208], status.i2c_berr_count);
        wr_u32_le(&rsp[212], status.i2c_arlo_count);
        wr_u32_le(&rsp[216], status.i2c_af_count);
        wr_u32_le(&rsp[220], status.i2c_timeout_count);
        wr_u32_le(&rsp[224], status.i2c_other_error_count);
        wr_u32_le(&rsp[228], status.i2c_start_busy_count);
        send_frame(GW_RSP_JY901B, seq, rsp, 232);
        return;
    }

    /* PPS snapshot v1: status/sub/schema/valid, echo, boot, capture sequence,
       errors, captured source time, current source time. Exactly 44 bytes. */
    if (sub == 0x10u)
    {
        PpsCaptureSnapshot cap;
        if (len != 9u) { send_error(seq,GW_CMD_JY901B,GW_STATUS_BAD_PAYLOAD);return; }
        /* valid 仅描述捕获结果；脉冲新鲜度、连续性和跨板锁定由接收端另行判断。 */
        PpsCapture_Get(&cap);
        rsp[0]=GW_STATUS_OK;rsp[1]=0x10u;rsp[2]=1u;rsp[3]=cap.valid;
        wr_u64_le(rsp+4,rd_u64_le(payload+1));wr_u64_le(rsp+12,g_boot_id);
        wr_u32_le(rsp+20,cap.sequence);wr_u32_le(rsp+24,cap.errors);
        wr_u64_le(rsp+28,cap.edge_us);wr_u64_le(rsp+36,cap.now_us);
        send_frame(GW_RSP_JY901B,seq,rsp,44u);return;
    }

    if (sub == JY_SUB_TIME_SYNC)
    {
        uint64_t host_t0;
        uint64_t module_time;

        /* Request: SUB + F407 transmit time (u64 us). */
        if (len != 9u)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        host_t0 = rd_u64_le(&payload[1]);
        /* 此处记录请求处理时刻，不是硬件 UART 到达沿；407 需结合往返时延筛选。 */
        module_time = ImuVqf_GetTimeUs();
        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_TIME_SYNC;
        wr_u64_le(&rsp[2], host_t0);
        wr_u64_le(&rsp[10], module_time);
        wr_u64_le(&rsp[18], g_boot_id);
        send_frame(GW_RSP_JY901B, seq, rsp, 26u);
        return;
    }

    if (sub == JY_SUB_UART_RECOVERY)
    {
        uint8_t flags = 0u;
        if (len != 1u)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        if (g_uart_rx_running) flags |= 0x01u;
        if (g_uart_rx_recovery_state != UART_RX_RECOVERY_IDLE) flags |= 0x02u;
        if (g_uart_tx_len != 0u) flags |= 0x04u;
        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_UART_RECOVERY;
        rsp[2] = GW_UART_RECOVERY_SCHEMA_VERSION;
        rsp[3] = flags;
        wr_u32_le(&rsp[4], g_uart_error_count);
        wr_u32_le(&rsp[8], g_uart_line_error_count);
        wr_u32_le(&rsp[12], g_uart_dma_error_count);
        wr_u32_le(&rsp[16], g_uart_rx_abort_attempt_count);
        wr_u32_le(&rsp[20], g_uart_rx_abort_fail_count);
        wr_u32_le(&rsp[24], g_uart_rx_restart_attempt_count);
        wr_u32_le(&rsp[28], g_uart_rx_restart_fail_count);
        wr_u32_le(&rsp[32], g_uart_rx_restart_success_count);
        wr_u32_le(&rsp[36], g_uart_tx_abort_count);
        wr_u32_le(&rsp[40], g_uart_last_error_code);
        wr_u32_le(&rsp[44], g_uart_rx_overflow_count);
        send_frame(GW_RSP_JY901B, seq, rsp, 48u);
        return;
    }

    if (sub == JY_SUB_PROTOCOL_INFO)
    {
        if (len != 1u)
        {
            send_error(seq, GW_CMD_JY901B, GW_STATUS_BAD_PAYLOAD);
            return;
        }

        rsp[0] = GW_STATUS_OK;
        rsp[1] = JY_SUB_PROTOCOL_INFO;
        rsp[2] = GW_PROTOCOL_MAJOR;
        rsp[3] = GW_PROTOCOL_MINOR;
        rsp[4] = GW_FIRMWARE_MAJOR;
        rsp[5] = GW_FIRMWARE_MINOR;
        rsp[6] = GW_FIRMWARE_PATCH;
        rsp[7] = GW_VQF_SCHEMA_VERSION;
        wr_u32_le(&rsp[8], GW_CAPABILITIES);
        wr_u64_le(&rsp[12], g_boot_id);
        wr_u32_le(&rsp[20], GW_BUILD_ID);
        wr_u16_le(&rsp[24], 232u);
        wr_u16_le(&rsp[26], IMU_VQF_SAMPLE_PERIOD_MS);
        wr_u32_le(&rsp[28], g_reset_cause);
        send_frame(GW_RSP_JY901B, seq, rsp, 32u);
        return;
    }

    send_error(seq, GW_CMD_JY901B, GW_STATUS_UNSUPPORTED);
}

/* ========================= 帧分发 ========================= */
static void handle_frame(uint8_t cmd, uint8_t seq,
                         const uint8_t *payload, uint16_t len)
{
    switch (cmd)
    {
        case GW_CMD_ECHO:
            handle_echo(seq, payload, len);
            break;

        case GW_CMD_I2C:
            handle_i2c(seq, payload, len);
            break;

        case GW_CMD_JY901B:
            handle_jy901b(seq, payload, len);
            break;

        default:
            send_error(seq, cmd, GW_STATUS_BAD_PAYLOAD);
            break;
    }
}

static void service_uart_rx_recovery(void)
{
    HAL_StatusTypeDef result;
    uint32_t now;
    UartRxRecoveryState state;

    state = (UartRxRecoveryState)g_uart_rx_recovery_state;
    if (state == UART_RX_RECOVERY_IDLE)
        return;
    now = HAL_GetTick();
    if ((int32_t)(now - g_uart_rx_retry_after_ms) < 0)
        return;

    if (state == UART_RX_RECOVERY_ABORT)
    {
        g_uart_rx_abort_attempt_count++;
        result = HAL_UART_AbortReceive(&huart1);
        if (result == HAL_OK)
        {
            g_uart_rx_recovery_state = UART_RX_RECOVERY_START;
            g_uart_rx_retry_after_ms = now;
        }
        else
        {
            g_uart_rx_abort_fail_count++;
            g_uart_rx_retry_after_ms = now + GW_UART_RX_RETRY_MS;
        }
        return;
    }

    g_uart_rx_restart_attempt_count++;
    g_uart_rx_pos = 0u;
    g_rx_tail = g_rx_head;
    g_ps = PS_WAIT_AA;
    g_payload_pos = 0u;
    g_len = 0u;
    result = HAL_UARTEx_ReceiveToIdle_DMA(&huart1, g_uart_rx_dma,
                                         sizeof(g_uart_rx_dma));
    if (result == HAL_OK)
    {
        if (huart1.hdmarx != 0)
            __HAL_DMA_DISABLE_IT(huart1.hdmarx, DMA_IT_HT);
        g_uart_rx_running = 1u;
        g_uart_rx_recovery_state = UART_RX_RECOVERY_IDLE;
        g_uart_rx_restart_success_count++;
    }
    else
    {
        g_uart_rx_running = 0u;
        g_uart_rx_restart_fail_count++;
        g_uart_rx_recovery_state = UART_RX_RECOVERY_ABORT;
        g_uart_rx_retry_after_ms = now + GW_UART_RX_RETRY_MS;
    }
}

/* ========================= 对外接口 ========================= */
void Gateway_Init(void)
{
    const ModuleCalibration *calibration;
    g_uart_rx_pos = 0u;
    g_uart_tx_len = 0u;
    g_uart_tx_pending_len = 0u;
    g_uart_rx_running = 0u;
    g_uart_rx_recovery_state = UART_RX_RECOVERY_START;
    g_uart_rx_retry_after_ms = HAL_GetTick();
    ImuVqf_Init(IMU_VQF_DEFAULT_ADDR7);
    gateway_init_identity();
    ModuleConfig_Load();
    calibration = ModuleConfig_Get();
    (void)ModuleConfig_SetGyroScale(calibration->gyro_scale, 0u);
    ImuVqf_SetMagCalibration(calibration->mag_offset,
                             calibration->mag_matrix);
    service_uart_rx_recovery();
}

void Gateway_SetVehicleMotion(float vx_mps, float wz_rads,
                               uint16_t validity_ms)
{
    if (!float_is_finite(vx_mps) || !float_is_finite(wz_rads))
    {
        vx_mps = 0.0f;
        wz_rads = 0.0f;
        validity_ms = 0u;
    }
    ImuVqf_SetVehicleMotion(vx_mps, wz_rads, validity_ms);
}

static void Gateway_UART_RxBytes(const uint8_t *data, uint32_t len)
{
    uint32_t i;

    for (i = 0; i < len; i++)
    {
        uint16_t next = (uint16_t)((g_rx_head + 1) % GW_RX_RING_SIZE);
        if (next == g_rx_tail)
        {
            g_uart_rx_overflow_count++;
            break;
        }

        g_rx_ring[g_rx_head] = data[i];
        g_rx_head = next;
    }
}

void HAL_UARTEx_RxEventCallback(UART_HandleTypeDef *huart, uint16_t size)
{
    uint16_t pos;
    HAL_UART_RxEventTypeTypeDef event_type;

    if (huart == 0 || huart->Instance != USART1)
        return;
    event_type = HAL_UARTEx_GetRxEventType(huart);
    pos = size;
    if (pos > sizeof(g_uart_rx_dma))
        pos = sizeof(g_uart_rx_dma);

    /* Circular DMA may emit TC(size == buffer) followed by
     * IDLE(size == buffer) without receiving another byte.  The TC callback
     * has already delivered this buffer and reset g_uart_rx_pos, therefore
     * the boundary IDLE must not enqueue the same 128 bytes a second time. */
    /* 环形 DMA 满缓冲的 TC 与随后的 IDLE 可能指向同批数据，只入队一次。 */
    if (event_type == HAL_UART_RXEVENT_IDLE &&
        pos == sizeof(g_uart_rx_dma))
        return;

    if (pos > g_uart_rx_pos)
        Gateway_UART_RxBytes(&g_uart_rx_dma[g_uart_rx_pos],
                             (uint32_t)(pos - g_uart_rx_pos));
    else if (pos < g_uart_rx_pos)
    {
        Gateway_UART_RxBytes(&g_uart_rx_dma[g_uart_rx_pos],
                             (uint32_t)(sizeof(g_uart_rx_dma) - g_uart_rx_pos));
        if (pos != 0u)
            Gateway_UART_RxBytes(g_uart_rx_dma, pos);
    }
    g_uart_rx_pos = (pos == sizeof(g_uart_rx_dma)) ? 0u : pos;
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *huart)
{
    uint16_t pending;

    if (huart == 0 || huart->Instance != USART1)
        return;

    g_uart_tx_len = 0u;
    pending = g_uart_tx_pending_len;
    if (pending != 0u)
    {
        memcpy(g_uart_tx_buf, g_uart_tx_pending, pending);
        g_uart_tx_pending_len = 0u;
        g_uart_tx_len = pending;
        if (HAL_UART_Transmit_DMA(&huart1, g_uart_tx_buf, pending) != HAL_OK)
        {
            g_uart_tx_len = 0u;
            g_uart_tx_drop_count++;
        }
    }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    uint32_t error;
    if (huart == 0 || huart->Instance != USART1)
        return;
    error = huart->ErrorCode;
    g_uart_error_count++;
    g_uart_last_error_code = error;
    if ((error & (HAL_UART_ERROR_PE | HAL_UART_ERROR_NE |
                  HAL_UART_ERROR_FE | HAL_UART_ERROR_ORE)) != 0u)
        g_uart_line_error_count++;
    if ((error & HAL_UART_ERROR_DMA) != 0u)
        g_uart_dma_error_count++;
    /* The HAL terminates both DMA directions on a DMA fault.  Mirror that
     * state in the software queue so a failed TX cannot leave USART1 marked
     * busy forever.  Line/overrun RX errors do not cancel an active TX. */
    if ((error & HAL_UART_ERROR_DMA) != 0u)
    {
        if (g_uart_tx_len != 0u)
        {
            g_uart_tx_drop_count++;
            g_uart_tx_abort_count++;
        }
        if (g_uart_tx_pending_len != 0u) g_uart_tx_drop_count++;
        g_uart_tx_len = 0u;
        g_uart_tx_pending_len = 0u;
    }
    g_uart_rx_running = 0u;
    g_uart_rx_recovery_state = UART_RX_RECOVERY_ABORT;
    g_uart_rx_retry_after_ms = HAL_GetTick();
}

void Gateway_Process(void)
{
    uint8_t b;

    service_uart_rx_recovery();
    ImuVqf_Process();
    if (ImuVqf_IsIoBusy())
        return;

    while (ring_pop(&b))
    {
        switch (g_ps)
        {
            case PS_WAIT_AA:
                if (b == GW_HEAD1)
                    g_ps = PS_WAIT_55;
                break;

            case PS_WAIT_55:
                if (b == GW_HEAD2)
                    g_ps = PS_CMD;
                else if (b != GW_HEAD1)
                    g_ps = PS_WAIT_AA;
                break;

            case PS_CMD:
                g_cmd = b;
                g_ps = PS_SEQ;
                break;

            case PS_SEQ:
                g_seq = b;
                g_ps = PS_LEN_L;
                break;

            case PS_LEN_L:
                g_len = b;
                g_ps = PS_LEN_H;
                break;

            case PS_LEN_H:
                g_len |= ((uint16_t)b << 8);
                if (g_len > GW_MAX_PAYLOAD)
                {
                    g_ps = PS_WAIT_AA;
                    break;
                }
                g_payload_pos = 0;
                g_ps = (g_len == 0) ? PS_CRC_L : PS_PAYLOAD;
                break;

            case PS_PAYLOAD:
                g_payload[g_payload_pos++] = b;
                if (g_payload_pos >= g_len)
                    g_ps = PS_CRC_L;
                break;

            case PS_CRC_L:
                g_crc_recv = b;
                g_ps = PS_CRC_H;
                break;

            case PS_CRC_H:
            {
                uint8_t crc_data[4 + GW_MAX_PAYLOAD];
                uint16_t crc_calc;

                g_crc_recv |= ((uint16_t)b << 8);

                crc_data[0] = g_cmd;
                crc_data[1] = g_seq;
                crc_data[2] = (uint8_t)(g_len & 0xFF);
                crc_data[3] = (uint8_t)((g_len >> 8) & 0xFF);
                if (g_len > 0)
                    memcpy(&crc_data[4], g_payload, g_len);

                crc_calc = crc16_ccitt(crc_data, (uint16_t)(4 + g_len));
                if (crc_calc == g_crc_recv)
                    handle_frame(g_cmd, g_seq, g_payload, g_len);
                else
                    g_uart_crc_error_count++;

                g_ps = PS_WAIT_AA;
                /* USART1 DMA has one active frame plus one pending frame.
                 * Stop parsing once both slots are occupied; the remaining
                 * bytes stay in the software ring and are handled as soon as
                 * the DMA completion callback frees a slot. This prevents a
                 * P4/P5 burst (main + quaternion + version) dropping reply 3. */
                if (g_uart_tx_pending_len != 0u)
                    return;
                break;
            }

            default:
                g_ps = PS_WAIT_AA;
                break;
        }
    }

    ImuVqf_Process();
}
