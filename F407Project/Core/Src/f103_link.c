#include "firmware_version.h"
#include "f103_link.h"
#include "ota_node.h"
#include "config.h"
#include "chassis.h"
#include "vehicle_time.h"
#include "pps_output.h"
#include "pps_core.h"
#include "vehicle_app.h"
#include "arm_link.h"
#include "motor_can.h"
#include "usbd_cdc_if.h"
#include "wifi_port.h"
#include "wifi_core.h"
__weak uint8_t WifiPort_Selected(void){return 0;}
__weak void WifiPort_RxEvent(UART_HandleTypeDef *h,uint16_t n){(void)h;(void)n;}
__weak void WifiPort_TxComplete(void){}
__weak void WifiPort_Error(void){}
__weak uint8_t WifiPort_Send(const uint8_t *p,uint16_t n){(void)p;(void)n;return 0;}
__weak uint8_t WifiPort_Allowed(uint8_t c,const uint8_t *p,uint16_t n,uint8_t f){(void)c;(void)p;(void)n;(void)f;return 0;}
__weak uint8_t WifiPort_Envelope(const uint8_t *p,uint16_t n,uint64_t t){(void)p;(void)n;(void)t;return 0;}
uint8_t F103Link_Wireless(void){return WifiPort_Selected();}
#include <string.h>

extern UART_HandleTypeDef huart3;
extern TIM_HandleTypeDef htim5;

#define HEAD1                    0xAAu
#define HEAD2                    0x55u
#define CMD_JY901B               0x10u
#define CMD_ECHO                  0x01u
#define CMD_F407_DEBUG            0x20u
#define CMD_SYSTEM_INFO           0x21u
#define CMD_MOTOR                 0x30u
#define RSP_ECHO                  0x81u
#define RSP_JY901B               0x90u
#define RSP_F407_DEBUG            0xA0u
#define RSP_SYSTEM_INFO           0xA1u
#define RSP_MOTOR                 0xB0u
#define RSP_ERROR                0xFFu
#define SUB_VQF_CONTROL          0x08u
#define SUB_VQF_GET              0x09u
#define CAP_INERTIAL_POSE         0x00001000u
static uint8_t g_inertial_query_phase;
#define CAP_COMPACT_POSE          0x00000400u
static uint8_t g_pose_query_sub=SUB_VQF_GET;
#define SUB_VQF_MOTION           0x0Au
#define SUB_PPS_CAPTURE          0x10u
#define CAP_PPS_SYNC              0x00000200u
#define SUB_TIME_SYNC            0x0Du
#define SUB_PROTOCOL_INFO         0x0Eu
#define SUB_UART_RECOVERY         0x0Fu
#define F407_SUB_GET             0x01u
#define F407_SUB_SET_MODE        0x02u
#define F407_SUB_CONTROL         0x03u
#define F407_SUB_TIME_SYNC       0x04u
#define SYSTEM_SUB_PROTOCOL_INFO 0x01u
#define SYSTEM_SUB_DIAGNOSTICS   0x02u
#define SYSTEM_SUB_UART_RECOVERY 0x03u
#define MOTOR_SUB_STATUS          0x01u
#define MOTOR_SUB_CHASSIS_SPEED   0x02u
#define MOTOR_SUB_CONTROL         0x03u
#define MOTOR_SUB_RAW_COMMAND     0x04u
#define MOTOR_SUB_RX_POP          0x05u
#define MOTOR_SUB_RAW_CAN_ID      0x06u
#define STATUS_OK                0u
#define STATUS_BAD_PAYLOAD       1u
#define STATUS_UNSUPPORTED       7u
#define STATUS_BUSY              8u
#define STATUS_DOWNSTREAM_TIMEOUT 9u
#define STATUS_NO_CACHE          10u
#define STATUS_CACHE_STALE       11u
#define STATUS_F103_OFFLINE      12u
#define STATUS_SYNC_INVALID      13u
#define STATUS_F103_INCOMPATIBLE 14u
#define STATUS_CAN_NOT_READY      15u

#define F407_PROTOCOL_MAJOR      1u
#define F407_PROTOCOL_MINOR      4u
#define F407_FIRMWARE_MAJOR      0u
#define F407_FIRMWARE_MINOR      10u
#define F407_FIRMWARE_PATCH      5u
#define F407_P3_SCHEMA_VERSION   2u
#define F407_DIAG_SCHEMA_VERSION 2u
#define F407_BUILD_ID            CAR_FIRMWARE_BUILD_ID
#define F407_CAP_UART_RECOVERY_DIAG 0x00000080u
#define F407_CAP_MOTOR_GATEWAY   0x00000100u
#define F407_CAPABILITIES        (0x0000007Fu | F407_CAP_UART_RECOVERY_DIAG | \
                                  F407_CAP_MOTOR_GATEWAY | CAP_PPS_SYNC | CAP_COMPACT_POSE | 0x00000800u)
#define F407_UART_RECOVERY_SCHEMA_VERSION 1u
#define F103_UART_RECOVERY_PAYLOAD_LENGTH 48u
#define F103_UART_RECOVERY_PERIOD_US 1000000u
#define UART_RX_RECOVERY_RETRY_US 10000u

#define MAX_PAYLOAD              256u
#define MAX_FRAME                (MAX_PAYLOAD + 8u)
#define BYTE_RING_SIZE           1024u
#define USB_TX_QUEUE_SIZE        8u
#define UART_DMA_RX_SIZE         128u
#define RAW_GYRO_TO_RADS         0.00106526444f

typedef struct
{
    uint8_t cmd;
    uint8_t seq;
    uint16_t len;
    uint8_t payload[MAX_PAYLOAD];
} ProtocolMessage;

typedef struct
{
    uint8_t state;
    uint8_t cmd;
    uint8_t seq;
    uint16_t len;
    uint16_t pos;
    uint16_t received_crc;
    uint8_t payload[MAX_PAYLOAD];
} FrameParser;

typedef enum
{
    TXN_NONE = 0,
    TXN_POSE,
    TXN_TIME_SYNC,
    TXN_PPS_CAPTURE,
    TXN_CONTROL,
    TXN_PROTOCOL_INFO,
    TXN_UART_RECOVERY_DIAG,
    TXN_MOTION,
    TXN_DEBUG_PROXY
} TransactionKind;

typedef enum
{
    UART_RX_RECOVERY_IDLE = 0,
    UART_RX_RECOVERY_ABORT,
    UART_RX_RECOVERY_START
} UartRxRecoveryState;

typedef struct
{
    uint32_t line_error_count;
    uint32_t dma_error_count;
    uint32_t rx_abort_attempt_count;
    uint32_t rx_abort_fail_count;
    uint32_t rx_restart_attempt_count;
    uint32_t rx_restart_fail_count;
    uint32_t rx_restart_success_count;
    uint32_t tx_abort_count;
    uint32_t transaction_abort_count;
    uint32_t last_error_code;
} UartRecoveryDiagnostics;

typedef struct
{
    uint32_t usb_rx_dropped_bytes;
    uint32_t uart_rx_dropped_bytes;
    uint32_t usb_crc_errors;
    uint32_t uart_crc_errors;
    uint32_t usb_length_errors;
    uint32_t uart_length_errors;
    uint32_t usb_resync_count;
    uint32_t uart_resync_count;
    uint32_t f103_request_timeouts;
    uint32_t f103_tx_start_busy;
    uint32_t f103_seq_mismatch;
    uint32_t f103_cmd_mismatch;
    uint32_t f103_unexpected_frames;
    uint32_t pose_queries_started;
    uint32_t pose_responses;
    uint32_t pose_schedule_skips;
    uint32_t cache_stale_responses;
    uint32_t f103_restart_count;
    uint32_t sync_reject_rtt;
    uint32_t sync_reject_offset;
    uint32_t sync_invalidations;
    uint32_t sync_recoveries;
    uint32_t usb_tx_queue_drops;
    uint32_t usb_tx_busy_retries;
    uint32_t uart_error_count;
    uint32_t main_loop_max_gap_us;
    uint32_t process_max_us;
    uint32_t f103_max_transaction_us;
} F407Diagnostics;

static volatile uint16_t g_usb_rx_head;
static volatile uint16_t g_usb_rx_tail;
static uint8_t g_usb_rx_ring[BYTE_RING_SIZE];
static volatile uint16_t g_uart_rx_head;
static volatile uint16_t g_uart_rx_tail;
static uint8_t g_uart_rx_ring[BYTE_RING_SIZE];
static uint8_t g_uart_dma_rx[UART_DMA_RX_SIZE];
static uint16_t g_uart_dma_pos;
static volatile uint8_t g_uart_rx_running;
static volatile uint8_t g_uart_rx_recovery_state;
static uint8_t ota_was_active;
static volatile uint8_t g_uart_transaction_abort_pending;
static uint64_t g_uart_rx_retry_after_us;

static FrameParser g_usb_parser;
static FrameParser g_uart_parser;
static uint8_t g_proxy_request[MAX_PAYLOAD];
static uint16_t g_proxy_length;
static uint8_t g_proxy_pending, g_proxy_usb_seq;
static uint8_t g_proxy_internal, g_debug_stream, g_debug_register_phase;
static uint64_t g_next_debug_register_us;

static uint8_t g_usb_tx_queue[USB_TX_QUEUE_SIZE][MAX_FRAME];
static uint16_t g_usb_tx_length[USB_TX_QUEUE_SIZE];
static volatile uint8_t g_usb_tx_head;
static volatile uint8_t g_usb_tx_tail;
static volatile uint8_t g_usb_tx_active;
/* WiFi aggregates whole FIFO frames into one bounded AT send; USB stays one frame. */
static uint8_t g_usb_tx_active_buffer[WIFI_FRAME_MAX];

static uint8_t g_uart_tx_buffer[MAX_FRAME];
static volatile uint8_t g_uart_tx_busy;
static volatile TransactionKind g_transaction;
static uint8_t g_transaction_seq;
static uint64_t g_transaction_start_us;
static uint8_t g_bus_seq;

static uint64_t g_next_pose_us;
static uint64_t g_next_sync_us;
static uint64_t g_next_protocol_info_us;
static uint64_t g_next_uart_recovery_diag_us;
static uint64_t g_next_motion_us;


static volatile uint32_t g_pose_lock;
static F103Pose g_pose;
static F103Pose g_full_pose;
static uint8_t g_full_payload[232],g_full_valid;
static uint8_t g_pose_payload[232];
static uint8_t g_pose_payload_valid;
static uint8_t g_sync_valid;
static PpsFit g_pps;
static PpsOutputSnapshot g_pps_query;
static uint32_t g_pps_last_query_seq, g_pps_capture_errors;
static uint8_t g_pps_used;

static uint64_t g_last_sync_sample_us;
static int64_t g_clock_offset_us;
static uint32_t g_sync_rtt_us;
static uint8_t g_sync_good_count;
static uint8_t g_sync_offset_reject_streak;
static uint8_t g_sync_rtt_reject_streak;
static int64_t g_sync_candidate_offset_us;
static uint64_t g_f103_boot_id;
static uint8_t g_f103_info_valid;
static uint8_t g_f103_compatible;
static uint8_t g_f103_protocol_major;
static uint8_t g_f103_protocol_minor;
static uint8_t g_f103_firmware_major;
static uint8_t g_f103_firmware_minor;
static uint8_t g_f103_firmware_patch;
static uint8_t g_f103_vqf_schema;
static uint32_t g_f103_capabilities;
static uint32_t g_f103_build_id;
static uint32_t g_f103_reset_cause;
static uint16_t g_f103_pose_payload_length;
static uint16_t g_f103_sample_period_ms;
static uint8_t g_protocol_info_pending;
static uint8_t g_have_f103_epoch_sample;
static uint64_t g_last_f103_sample_time_us;
static uint32_t g_last_f103_sample_count;
static uint64_t g_last_f103_response_us;
static uint64_t g_f407_boot_id;
static uint32_t g_f407_reset_cause;
static uint64_t g_last_process_us;
static F407Diagnostics g_diag;
static UartRecoveryDiagnostics g_uart_recovery_diag;
static uint8_t g_f103_uart_recovery_flags;
static uint8_t g_f103_uart_recovery_valid;
static uint32_t g_f103_uart_recovery_diag[11];
static uint64_t g_last_f103_uart_recovery_us;

static uint8_t g_control_pending;
static uint8_t g_control_action;
static uint8_t g_control_usb_pending;
static uint8_t g_control_usb_seq;
static uint8_t g_control_usb_sub;
static volatile float g_motion_vx_mps;
static volatile float g_motion_wz_rads;
static volatile uint16_t g_motion_source_validity_ms;
static volatile uint8_t g_motion_update_pending;
static volatile uint8_t g_motion_clear_pending;
static volatile uint32_t g_motion_source_update_ms;
static volatile uint32_t g_motion_generation;
static uint8_t g_motor_watchdog_active;
static uint32_t g_motor_watchdog_last_ms;
static uint32_t g_motor_watchdog_stop_count;

static uint16_t crc16_ccitt(const uint8_t *data, uint16_t len)
{
    uint16_t crc = 0xFFFFu;
    uint16_t i;
    uint8_t bit;
    for (i = 0u; i < len; ++i)
    {
        crc ^= (uint16_t)data[i] << 8;
        for (bit = 0u; bit < 8u; ++bit)
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u)
                                  : (uint16_t)(crc << 1);
    }
    return crc;
}

static uint32_t rd_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint16_t rd_u16(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static int16_t rd_i16(const uint8_t *p)
{
    return (int16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint64_t rd_u64(const uint8_t *p)
{
    uint64_t v = 0u;
    uint8_t i;
    for (i = 0u; i < 8u; ++i) v |= (uint64_t)p[i] << (i * 8u);
    return v;
}

static float rd_f32(const uint8_t *p)
{
    uint32_t raw = rd_u32(p);
    float value;
    memcpy(&value, &raw, sizeof(value));
    return value;
}

static void wr_u64(uint8_t *p, uint64_t v)
{
    uint8_t i;
    for (i = 0u; i < 8u; ++i) p[i] = (uint8_t)(v >> (i * 8u));
}

static void wr_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static void wr_u16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

static void wr_f32(uint8_t *p, float value)
{
    uint32_t raw;
    memcpy(&raw, &value, sizeof(raw));
    wr_u32(p, raw);
}

static uint8_t float_is_finite(float value)
{
    uint32_t raw;
    memcpy(&raw, &value, sizeof(raw));
    return (raw & 0x7F800000u) != 0x7F800000u;
}

static uint64_t abs_i64(int64_t value)
{
    return value < 0 ? (uint64_t)(-value) : (uint64_t)value;
}

static void init_f407_identity(void)
{
    uint32_t uid0 = *(const uint32_t *)0x1FFF7A10u;
    uint32_t uid1 = *(const uint32_t *)0x1FFF7A14u;
    uint32_t uid2 = *(const uint32_t *)0x1FFF7A18u;
    uint32_t mix;
    uint32_t boot_counter;
    g_f407_reset_cause = RCC->CSR;
    __HAL_RCC_PWR_CLK_ENABLE();
    HAL_PWR_EnableBkUpAccess();
    __HAL_RCC_RTC_ENABLE();
    boot_counter = RTC->BKP0R + 1u;
    if (boot_counter == 0u) boot_counter = 1u;
    RTC->BKP0R = boot_counter;
    mix = uid0 ^ (uid1 << 9) ^ (uid1 >> 23) ^
          (uid2 << 17) ^ (uid2 >> 15);
    g_f407_boot_id = ((uint64_t)mix << 32) | boot_counter;
    __HAL_RCC_CLEAR_RESET_FLAGS();
}

static uint8_t f103_is_online(uint64_t now)
{
    return g_last_f103_response_us != 0u &&
           now - g_last_f103_response_us <= F103_OFFLINE_TIMEOUT_US;
}

static uint8_t f103_info_is_compatible(uint8_t protocol_major,
                                       uint8_t protocol_minor,
                                       uint8_t vqf_schema,
                                       uint32_t capabilities,
                                       uint64_t boot_id,
                                       uint16_t pose_payload_length,
                                       uint16_t sample_period_ms)
{
    return protocol_major == 1u && protocol_minor >= 2u &&
           vqf_schema == 2u && boot_id != 0u &&
           pose_payload_length == sizeof(g_pose_payload) &&
           sample_period_ms != 0u &&
           (capabilities & F103_REQUIRED_CAPABILITIES) ==
               F103_REQUIRED_CAPABILITIES;
}

static void advance_pose_deadline(uint64_t now)
{
    g_next_pose_us += F103_POSE_QUERY_PERIOD_US;
    while (now >= g_next_pose_us)
    {
        g_next_pose_us += F103_POSE_QUERY_PERIOD_US;
        g_diag.pose_schedule_skips++;
    }
}

static uint16_t build_frame(uint8_t *out, uint8_t cmd, uint8_t seq,
                            const uint8_t *payload, uint16_t len)
{
    uint16_t crc;
    out[0] = HEAD1;
    out[1] = HEAD2;
    out[2] = cmd;
    out[3] = seq;
    out[4] = (uint8_t)len;
    out[5] = (uint8_t)(len >> 8);
    if (len != 0u) memcpy(&out[6], payload, len);
    crc = crc16_ccitt(&out[2], (uint16_t)(4u + len));
    out[6u + len] = (uint8_t)crc;
    out[7u + len] = (uint8_t)(crc >> 8);
    return (uint16_t)(len + 8u);
}

uint64_t F103Link_NowUs(void)
{
    return VehicleTime_NowUs();
}

static uint8_t ring_pop(volatile uint16_t *tail, volatile uint16_t *head,
                        uint8_t *ring, uint8_t *value)
{
    if (*tail == *head) return 0u;
    *value = ring[*tail];
    *tail = (uint16_t)((*tail + 1u) % BYTE_RING_SIZE);
    return 1u;
}

static uint32_t ring_push(volatile uint16_t *head, volatile uint16_t *tail,
                          uint8_t *ring, const uint8_t *data,
                          uint32_t length)
{
    uint32_t i;
    for (i = 0u; i < length; ++i)
    {
        uint16_t next = (uint16_t)((*head + 1u) % BYTE_RING_SIZE);
        if (next == *tail) break;
        ring[*head] = data[i];
        *head = next;
    }
    return length - i;
}

static uint8_t queue_usb_frame(uint8_t cmd, uint8_t seq,
                               const uint8_t *payload, uint16_t len)
{
    uint8_t next = (uint8_t)((g_usb_tx_head + 1u) % USB_TX_QUEUE_SIZE);
    /* AT sends have an additional prompt/confirmation round trip. Replace only
       NOT-YET-SENT snapshot topics, never replies or the modem-owned active copy. */
    if(WifiPort_Selected()&&cmd==0xE0&&len>=2&&payload[1]==1&&
       ((payload[0]==7&&len==80)||(payload[0]==8&&len==96))){
        uint8_t i=g_usb_tx_tail;
        while(i!=g_usb_tx_head){
            if(g_usb_tx_queue[i][2]==0xE0&&g_usb_tx_queue[i][6]==payload[0]){
                g_usb_tx_length[i]=build_frame(g_usb_tx_queue[i],cmd,seq,payload,len);return 1;
            }
            i=(uint8_t)((i+1u)%USB_TX_QUEUE_SIZE);
        }
    }
    if (next == g_usb_tx_tail)
    {
        g_diag.usb_tx_queue_drops++;
        return 0u;
    }
    g_usb_tx_length[g_usb_tx_head] = build_frame(g_usb_tx_queue[g_usb_tx_head],
                                                 cmd, seq, payload, len);
    g_usb_tx_head = next;
    return 1u;
}

static uint8_t validate_message(const FrameParser *p)
{
    uint8_t body[4u + MAX_PAYLOAD];
    body[0] = p->cmd;
    body[1] = p->seq;
    body[2] = (uint8_t)p->len;
    body[3] = (uint8_t)(p->len >> 8);
    if (p->len != 0u) memcpy(&body[4], p->payload, p->len);
    return crc16_ccitt(body, (uint16_t)(4u + p->len)) == p->received_crc;
}

static void clear_pose_cache(void)
{
    g_pose_lock++;
    __DMB();
    memset(&g_pose, 0, sizeof(g_pose));g_full_valid=0;
    memset(g_pose_payload, 0, sizeof(g_pose_payload));
    g_pose_payload_valid = 0u;
    __DMB();
    g_pose_lock++;
}

/* 同步失效时清掉姿态缓存与 PPS 拟合；传感器仍回包不代表旧时间映射可继续使用。 */
static void invalidate_sync(uint64_t now)
{
    if (g_sync_valid) g_diag.sync_invalidations++;
    g_sync_valid = 0u;
    PpsFit_Reset(&g_pps);g_pps_used=0u;g_pps_last_query_seq=0u;
    g_last_sync_sample_us = 0u;
    g_sync_good_count = 0u;
    g_sync_offset_reject_streak = 0u;
    g_sync_rtt_reject_streak = 0u;
    g_sync_candidate_offset_us = 0;
    g_clock_offset_us = 0;
    g_sync_rtt_us = 0u;
    clear_pose_cache();
    g_next_sync_us = now;
}

/* A responsive sensor is not proof that its clock mapping remains fresh. */
static void service_sync_lifetime(uint64_t now, uint8_t ota_active)
{
    PpsOutputSnapshot output;
    if (g_pps.count) {
        PpsOutput_Get(&output);
        /* A known output scheduling fault revokes the model immediately;
           normal missing-pulse holdover alone may use the 2.5 second TTL. */
        if (!output.valid || output.faults != g_pps_query.faults) {
            g_pps.count=0u;g_pps.rejected++;
        }
    }
    if (g_pps_used && !PpsFit_Locked(&g_pps,now)) {
        g_pps_used=0u;g_pps.count=0u;clear_pose_cache();
    }
    if (ota_active || ((g_sync_valid || g_sync_good_count) &&
        (now < g_last_sync_sample_us ||
         now - g_last_sync_sample_us >= F103_TIME_SYNC_MAX_AGE_US)))
        invalidate_sync(now);
}

/* boot_id 变化代表换了启动时间轴，协议能力和姿态时标都要重新协商。 */
static void invalidate_f103_epoch(uint64_t now, uint64_t new_boot_id)
{
    g_diag.f103_restart_count++;
    invalidate_sync(now);
    g_have_f103_epoch_sample = 0u;
    g_f103_info_valid = 0u;
    g_f103_compatible = 0u;
    g_f103_uart_recovery_valid = 0u;
    memset(g_f103_uart_recovery_diag, 0,
           sizeof(g_f103_uart_recovery_diag));
    if (new_boot_id != 0u) g_f103_boot_id = new_boot_id;
    g_protocol_info_pending = 1u;
    g_control_action = VQF_config ? 4u : 3u;
    g_control_pending = 1u;
    g_next_uart_recovery_diag_us = now;
}

static void handle_pps_response(const uint8_t *p,uint16_t len,uint64_t now)
{
    uint64_t local,module_now,boot;int64_t distance;
    PpsOutputSnapshot current;
    if(len!=44u || p[0]!=STATUS_OK || p[1]!=SUB_PPS_CAPTURE || p[2]!=1u)return;
    boot=rd_u64(p+12);
    if(!boot || boot!=g_f103_boot_id) {invalidate_f103_epoch(now,boot);return;}
    local=rd_u64(p+28);module_now=rd_u64(p+36);
    PpsOutput_Get(&current);
    g_pps_capture_errors=rd_u32(p+24);
    if(!g_sync_valid || p[3]!=1u || !current.valid || current.sequence!=g_pps_query.sequence ||
       current.faults!=g_pps_query.faults || local>module_now || module_now-local>250000u ||
       local>0x7FFFFFFFFFFFFFFFULL || module_now>0x7FFFFFFFFFFFFFFFULL ||
       now<g_pps_query.edge_us || now-g_pps_query.edge_us>250000u) {
        g_pps.rejected++;g_pps.count=0u;return;
    }
    /* UART mapping is only a coarse association guard (10 ms), never the
       precision estimate. Consecutive local/master sequence deltas and
       interval/residual checks independently guard missing/spurious edges. */
    /* UART 偏移只用于确认两端查到的是同一秒的边沿；精确拟合使用硬件捕获值而非报文到达值。 */
    distance=(int64_t)local-(int64_t)g_pps_query.edge_us-g_clock_offset_us;
    if(distance < -10000 || distance>10000) {g_pps.rejected++;g_pps.count=0u;return;}
    (void)PpsFit_Add(&g_pps,local,g_pps_query.edge_us,rd_u32(p+20),g_pps_query.sequence,now);
}

static void update_pose(const uint8_t *p, uint16_t len, uint64_t now)
{
    F103Pose pose;
    uint8_t flags;
    uint8_t i;
    int64_t mapped;
    uint32_t sample_count;
    uint64_t sample_time_us;
    uint8_t expanded[232];
    uint8_t compact=0u,upgrade=0u,compact_gyro=0u,inertial=0u;float compact_gz=0,inertial_data[5]={0};
    if((len==48u&&p[1]==0x11u)||(len==52u&&p[1]==0x12u)||(len==72u&&p[1]==0x13u)) {
        if(p[0]!=0u)return;
        compact_gyro=(uint8_t)(len>=52u);if(compact_gyro)compact_gz=rd_f32(p+48);
        inertial=(uint8_t)(len==72u);
        if(inertial&&!(g_f103_capabilities&CAP_INERTIAL_POSE))return;
        if(inertial)for(i=0;i<5;i++)inertial_data[i]=rd_f32(p+52+4*i);
        /* 只在本地规范化缓存接口；串口上从未传输补零的原始传感器字段。 */
        compact=1u;memset(expanded,0,sizeof(expanded));expanded[1]=SUB_VQF_GET;
        expanded[2]=p[2];expanded[3]=p[3];
        memcpy(expanded+8,p+4,4);memcpy(expanded+120,p+8,8);
        memcpy(expanded+32,p+16,32);expanded[94]=(p[2]&0x80u)?9u:6u;
        p=expanded;len=sizeof(expanded);
    }
    if (!g_f103_compatible || len != sizeof(g_pose_payload) ||
        p[0] != 0u || p[1] != SUB_VQF_GET) return;

    sample_count = rd_u32(&p[8]);
    sample_time_us = rd_u64(&p[120]);
    if (g_have_f103_epoch_sample)
    {
        if ((int32_t)(sample_count-g_last_f103_sample_count) < 0 ||
            sample_time_us < g_last_f103_sample_time_us)
        {
            invalidate_f103_epoch(now, 0u);
            g_last_f103_sample_count = sample_count;
            g_last_f103_sample_time_us = sample_time_us;
            g_have_f103_epoch_sample = 1u;
            return;
        }
        if (sample_count == g_last_f103_sample_count &&
            sample_time_us == g_last_f103_sample_time_us) {
            upgrade=g_pose_payload_valid&&g_pose.compact_only&&!compact;
            if(!upgrade)return; /* 同一源样本允许从compact升级为真正的full，不伪造新采样时刻。 */
        }
    }
    g_last_f103_sample_count = sample_count;
    g_last_f103_sample_time_us = sample_time_us;
    g_have_f103_epoch_sample = 1u;
    if (!g_sync_valid) return;

    memset(&pose, 0, sizeof(pose));
    pose.compact_only=compact;pose.gyro_valid=(uint8_t)(!compact||compact_gyro);pose.f103_boot_id=g_f103_boot_id;
    flags = p[2];
    pose.enabled = (flags & 0x01u) != 0u;
    pose.valid = (flags & 0x02u) != 0u;
    pose.rest_detected = (flags & 0x04u) != 0u;
    pose.i2c_fault = (flags & 0x20u) != 0u;
    pose.timing_overrun = (flags & 0x40u) != 0u;
    pose.fusion_mode = p[94];
    pose.mag_disturbed = p[95];
    pose.sample_count = sample_count;
    pose.read_fail_count = rd_u32(&p[12]);
    pose.overrun_count = rd_u32(&p[16]);
    for (i = 0u; i < 4u; ++i) pose.quat_wxyz[i] = rd_f32(&p[32u + 4u * i]);
    pose.roll_rad = rd_f32(&p[48]);
    pose.pitch_rad = rd_f32(&p[52]);
    pose.yaw_rad = rd_f32(&p[56]);
    pose.yaw_unwrapped_rad = rd_f32(&p[60]);
    for (i = 0u; i < 3u; ++i)
        pose.gyro_rads[i] = (float)rd_i16(&p[26u + 2u * i]) *
                            RAW_GYRO_TO_RADS * rd_f32(&p[96u + 4u * i]);
    if(compact_gyro)pose.gyro_rads[2]=compact_gz;
    if(inertial){
        pose.accel_valid=1;pose.gyro_rads[0]=inertial_data[0];pose.gyro_rads[1]=inertial_data[1];
        for(i=0;i<3;i++)pose.level_acc_mps2[i]=inertial_data[i+2];
    }
    pose.measured_period_ms = rd_f32(&p[108]);
    /* 三种时刻分开保存：节点源时刻、F407 接收时刻，以及后续映射到 F407 的源时刻。 */
    pose.f103_sample_time_us = sample_time_us;
    pose.f407_rx_time_us = now;
    pose.f103_minus_f407_us = g_clock_offset_us;
    pose.sync_rtt_us = g_sync_rtt_us;
    mapped = (int64_t)pose.f103_sample_time_us - g_clock_offset_us;
    if (PpsFit_Locked(&g_pps,now)) {
        uint64_t precise;
        if (!PpsFit_Map(&g_pps,pose.f103_sample_time_us,now,&precise)) {
            g_pps.count=0u;g_pps_used=0u;clear_pose_cache();return;
        }
        mapped=(int64_t)precise;g_pps_used=1u;
        pose.f103_minus_f407_us=(int64_t)pose.f103_sample_time_us-mapped;
    }
    if (mapped <= 0 || (uint64_t)mapped > now)
    {
        invalidate_sync(now);
        return;
    }
    pose.f407_sample_time_us = (uint64_t)mapped;
    if (g_pose_payload_valid &&
        (pose.f407_sample_time_us < g_pose.f407_sample_time_us ||
         (pose.f407_sample_time_us == g_pose.f407_sample_time_us && !upgrade)))
    {
        invalidate_sync(now);
        return;
    }

    g_pose_lock++;
    __DMB();
    pose.generation = g_pose.generation + 1u;
    g_pose = pose;
    if(!compact){g_full_pose=pose;memcpy(g_full_payload,p,232);g_full_valid=1;}
    memcpy(g_pose_payload, p, sizeof(g_pose_payload));
    g_pose_payload_valid = 1u;
    __DMB();
    g_pose_lock++;
    g_diag.pose_responses++;
}

static void handle_sync_response(const uint8_t *p, uint16_t len, uint64_t t1)
{
    uint64_t t0;
    uint64_t module_time;
    uint64_t boot_id = 0u;
    uint64_t rtt;
    int64_t measured;
    int64_t difference;
    if (!g_f103_compatible || len != 26u ||
        p[0] != 0u || p[1] != SUB_TIME_SYNC) return;
    t0 = rd_u64(&p[2]);
    module_time = rd_u64(&p[10]);
    boot_id = rd_u64(&p[18]);
    if (boot_id == 0u || boot_id != g_f103_boot_id)
    {
        invalidate_f103_epoch(t1, boot_id);
        return;
    }
    if (t1 < t0) return;
    service_sync_lifetime(t1, 0u);
    rtt = t1 - t0;
    if (rtt > F103_TIME_SYNC_MAX_RTT_US)
    {
        g_diag.sync_reject_rtt++;
        g_sync_good_count = 0u;
        if (g_sync_rtt_reject_streak < 0xFFu)
            g_sync_rtt_reject_streak++;
        if (g_sync_valid &&
            g_sync_rtt_reject_streak >= F103_TIME_SYNC_MAX_RTT_REJECTS)
            invalidate_sync(t1);
        g_next_sync_us = t1 + F103_TIME_SYNC_WARMUP_US;
        return;
    }
    g_sync_rtt_reject_streak = 0u;
    /* 该 IMU UART 协议使用往返中点估计粗偏移，方向为 F103 减 F407；不能当作 PPS 精度。 */
    measured = (int64_t)module_time - (int64_t)(t0 + rtt / 2u);
    if (g_sync_valid)
    {
        difference = measured - g_clock_offset_us;
        if (abs_i64(difference) > F103_TIME_SYNC_MAX_OFFSET_STEP_US)
        {
            g_diag.sync_reject_offset++;
            if (++g_sync_offset_reject_streak >= 3u)
            {
                invalidate_sync(t1);
                g_sync_candidate_offset_us = measured;
                g_sync_good_count = 1u;
            }
            g_next_sync_us = t1 + F103_TIME_SYNC_WARMUP_US;
            return;
        }
        g_sync_offset_reject_streak = 0u;
        g_last_sync_sample_us = t1;
        g_clock_offset_us = (g_clock_offset_us * 7 + measured) / 8;
        g_sync_rtt_us = (uint32_t)rtt;
        g_next_sync_us = t1 + F103_TIME_SYNC_PERIOD_US;
        return;
    }

    if (g_sync_good_count == 0u)
    {
        g_sync_candidate_offset_us = measured;
        g_sync_good_count = 1u;
    }
    else
    {
        difference = measured - g_sync_candidate_offset_us;
        if (abs_i64(difference) > F103_TIME_SYNC_MAX_OFFSET_STEP_US)
        {
            g_diag.sync_reject_offset++;
            g_sync_candidate_offset_us = measured;
            g_sync_good_count = 1u;
        }
        else
        {
            g_sync_candidate_offset_us =
                (g_sync_candidate_offset_us * g_sync_good_count + measured) /
                (g_sync_good_count + 1u);
            g_sync_good_count++;
        }
    }
    g_last_sync_sample_us = t1;
    g_sync_rtt_us = (uint32_t)rtt;
    if (g_sync_good_count >= F103_TIME_SYNC_WARMUP_COUNT)
    {
        g_clock_offset_us = g_sync_candidate_offset_us;
        g_sync_valid = 1u;
        g_sync_offset_reject_streak = 0u;
        g_diag.sync_recoveries++;
        g_next_sync_us = t1 + F103_TIME_SYNC_PERIOD_US;
    }
    else
        g_next_sync_us = t1 + F103_TIME_SYNC_WARMUP_US;
}

static void handle_protocol_info_response(const uint8_t *p, uint16_t len,
                                          uint64_t now)
{
    uint64_t boot_id;
    uint8_t was_compatible = g_f103_compatible;
    if (len != 32u || p[0] != 0u || p[1] != SUB_PROTOCOL_INFO) return;
    boot_id = rd_u64(&p[12]);
    if (g_f103_boot_id != 0u && boot_id != 0u &&
        boot_id != g_f103_boot_id)
        invalidate_f103_epoch(now, boot_id);
    g_f103_boot_id = boot_id;
    g_f103_protocol_major = p[2];
    g_f103_protocol_minor = p[3];
    g_f103_firmware_major = p[4];
    g_f103_firmware_minor = p[5];
    g_f103_firmware_patch = p[6];
    g_f103_vqf_schema = p[7];
    g_f103_capabilities = rd_u32(&p[8]);
    g_f103_build_id = rd_u32(&p[20]);
    g_f103_pose_payload_length = rd_u16(&p[24]);
    g_f103_sample_period_ms = rd_u16(&p[26]);
    g_f103_reset_cause = rd_u32(&p[28]);
    g_f103_info_valid = 1u;
    g_f103_compatible = f103_info_is_compatible(
        g_f103_protocol_major, g_f103_protocol_minor,
        g_f103_vqf_schema, g_f103_capabilities,
        boot_id, g_f103_pose_payload_length,
        g_f103_sample_period_ms);
    if (!g_f103_compatible)
    {
        g_f103_uart_recovery_valid = 0u;
        invalidate_sync(now);
        g_have_f103_epoch_sample = 0u;
        g_protocol_info_pending = 1u;
        g_next_protocol_info_us = now + F103_OFFLINE_TIMEOUT_US / 2u;
    }
    else
    {
        g_protocol_info_pending = 0u;
        if (!was_compatible)
        {
            g_control_action = VQF_config ? 4u : 3u;
            g_control_pending = 1u;
            g_next_sync_us = now;
        }
        if ((g_f103_capabilities & F407_CAP_UART_RECOVERY_DIAG) != 0u)
            g_next_uart_recovery_diag_us = now;
        else
            g_f103_uart_recovery_valid = 0u;
    }
}

static void handle_uart_recovery_response(const uint8_t *p, uint16_t len,
                                          uint64_t now)
{
    uint8_t i;
    if (len != F103_UART_RECOVERY_PAYLOAD_LENGTH ||
        p[0] != STATUS_OK || p[1] != SUB_UART_RECOVERY || p[2] != 1u)
        return;
    g_f103_uart_recovery_flags = p[3];
    for (i = 0u; i < 11u; ++i)
        g_f103_uart_recovery_diag[i] = rd_u32(&p[4u + (uint16_t)i * 4u]);
    g_last_f103_uart_recovery_us = now;
    g_f103_uart_recovery_valid = 1u;
    g_next_uart_recovery_diag_us = now + F103_UART_RECOVERY_PERIOD_US;
}

static uint8_t uart_message_matches_transaction(TransactionKind transaction,
                                                const ProtocolMessage *m)
{
    if (transaction == TXN_DEBUG_PROXY)
    {
        const uint8_t *q = g_proxy_request;
        const uint8_t *p = m->payload;
        uint16_t expected = 0u;
        if (m->cmd == RSP_ERROR)
            return m->len == 2u && p[0] == CMD_JY901B;
        if (m->cmd != RSP_JY901B || m->len < 2u || p[1] != q[0]) return 0u;
        switch (q[0])
        {
        case 1: return m->len >= 3u && m->len == (uint16_t)(3u + p[2]);
        case 2:
            return m->len >= 5u && p[2] == q[1] && p[3] == q[2] &&
                p[4] == (p[0] == STATUS_OK ? q[3] : 0u) &&
                m->len == (uint16_t)(5u + 2u * p[4]);
        case 3: return m->len == 6u && p[3] == q[2] && rd_u16(p+4) == rd_u16(q+4);
        case 4: return m->len == 4u && p[2] == q[1] && p[3] == q[2];
        case 5: expected = p[0] == STATUS_OK ? 5u : 3u; break;
        case 6: expected = p[0] == STATUS_OK ? 15u : 3u; break;
        case 7: expected = 8u; break;
        case 8: expected = 7u; break;
        case 9: return m->len == sizeof(g_pose_payload);
        case 11: return m->len == 15u && p[2] == q[1];
        case 12: return m->len == 51u && p[2] == q[1];
        default: return 0u;
        }
        return m->len == expected && p[2] == q[1];
    }
    if (m->cmd == RSP_ERROR)
        return (transaction == TXN_PROTOCOL_INFO ||
                transaction == TXN_UART_RECOVERY_DIAG ||
                transaction == TXN_MOTION) &&
               m->len == 2u && m->payload[0] == CMD_JY901B;
    if (m->cmd != RSP_JY901B) return 0u;
    if (transaction == TXN_POSE)
        return m->len == (g_pose_query_sub==0x11u?48u:(g_pose_query_sub==0x12u?52u:(g_pose_query_sub==0x13u?72u:sizeof(g_pose_payload)))) &&
               m->payload[0] == STATUS_OK &&
               m->payload[1] == g_pose_query_sub;
    if (transaction == TXN_PPS_CAPTURE)
        return m->len==44u && m->payload[0]==STATUS_OK &&
            m->payload[1]==SUB_PPS_CAPTURE && m->payload[2]==1u &&
            rd_u64(m->payload+4)==g_transaction_start_us;
    if (transaction == TXN_TIME_SYNC)
        return m->len == 26u && m->payload[0] == STATUS_OK &&
               m->payload[1] == SUB_TIME_SYNC &&
               rd_u64(&m->payload[2]) == g_transaction_start_us;
    if (transaction == TXN_PROTOCOL_INFO)
        return m->len == 32u && m->payload[0] == STATUS_OK &&
               m->payload[1] == SUB_PROTOCOL_INFO;
    if (transaction == TXN_UART_RECOVERY_DIAG)
        return m->len == F103_UART_RECOVERY_PAYLOAD_LENGTH &&
               m->payload[0] == STATUS_OK &&
               m->payload[1] == SUB_UART_RECOVERY &&
               m->payload[2] == 1u;
    if (transaction == TXN_MOTION)
        return m->cmd == RSP_JY901B && m->len == 12u &&
               m->payload[0] == STATUS_OK &&
               m->payload[1] == SUB_VQF_MOTION;
    if (transaction == TXN_CONTROL)
    {
        if (m->len != 7u || m->payload[1] != SUB_VQF_CONTROL ||
            m->payload[2] != F103_JY901B_ADDRESS ||
            rd_u16(&m->payload[4]) == 0u)
            return 0u;
        if (g_control_action == 0u && m->payload[3] != 0u) return 0u;
        if ((g_control_action == 1u || g_control_action == 5u) &&
            m->payload[3] == 0u) return 0u;
        if (g_control_action == 3u && m->payload[6] != 6u) return 0u;
        if (g_control_action == 4u && m->payload[6] != 9u) return 0u;
        return 1u;
    }
    return 0u;
}

static void fail_active_transaction(uint64_t now, uint8_t uart_abort);
static void on_uart_message(const ProtocolMessage *m)
{
    uint64_t now = F103Link_NowUs();
    uint8_t response[8];
    TransactionKind transaction;
    if (g_transaction == TXN_NONE)
    {
        g_diag.f103_unexpected_frames++;
        return;
    }
    if (m->seq != g_transaction_seq)
    {
        g_diag.f103_seq_mismatch++;
        return;
    }

    /* Do not consume the transaction or refresh the online timestamp until
     * response command, sub-command and exact payload length all match the
     * outstanding request.  A CRC-valid but semantically unrelated packet
     * is still invalid input. */
    transaction = g_transaction;
    if (!uart_message_matches_transaction(transaction, m))
    {
        g_diag.f103_cmd_mismatch++;
        return;
    }

    /* 在消费事务与续在线时间之前检查期限；解析完成时间不冒充 ISR 接收时间。 */
    if (now < g_transaction_start_us) return;
    if (now - g_transaction_start_us > (transaction == TXN_DEBUG_PROXY ?
                                         1000000u : F103_TRANSACTION_TIMEOUT_US))
    {
        fail_active_transaction(now, 0u);
        return;
    }
    g_transaction = TXN_NONE;
    g_last_f103_response_us = now;
    if (now - g_transaction_start_us > g_diag.f103_max_transaction_us)
        g_diag.f103_max_transaction_us =
            now - g_transaction_start_us > 0xFFFFFFFFu
            ? 0xFFFFFFFFu : (uint32_t)(now - g_transaction_start_us);

    if (transaction == TXN_DEBUG_PROXY)
    {
        if (g_proxy_internal)
        {
            uint8_t raw[MAX_PAYLOAD];
            if (g_debug_stream && m->len <= MAX_PAYLOAD - 12u && F103Link_UsbFree() >= 4u)
            {
                raw[0] = 4u; raw[1] = 1u; raw[2] = 1u; raw[3] = m->cmd;
                /* Flag bit0: timestamp is F407 RX time, NOT sensor acquisition. */
                wr_u64(raw+4, now); memcpy(raw+12, m->payload, m->len);
                (void)queue_usb_frame(0xE0, 0u, raw, m->len+12u);
            }
            g_proxy_internal = 0u;
        }
        else (void)queue_usb_frame(m->cmd, g_proxy_usb_seq, m->payload, m->len);
    }
    else if (transaction == TXN_POSE)
    {
        if (m->cmd == RSP_JY901B)
        {
            update_pose(m->payload, m->len, now);
            if (g_debug_stream && m->len == 232u && F103Link_UsbFree() >= 4u)
            {
                uint8_t raw[244];
                raw[0] = 5u; raw[1] = 1u; raw[2] = 0u; raw[3] = g_sync_valid;
                wr_u64(raw+4, g_pose.f407_sample_time_us);
                memcpy(raw+12, m->payload, 232u);
                (void)queue_usb_frame(0xE0, 0u, raw, sizeof(raw));
            }
        }
    }
    else if (transaction == TXN_PPS_CAPTURE)
        handle_pps_response(m->payload,m->len,now);
    else if (transaction == TXN_TIME_SYNC)
    {
        if (m->cmd == RSP_JY901B)
            handle_sync_response(m->payload, m->len, now);
        else
            g_next_sync_us = now + F103_TIME_SYNC_WARMUP_US;
    }
    else if (transaction == TXN_PROTOCOL_INFO)
    {
        if (m->cmd == RSP_JY901B)
            handle_protocol_info_response(m->payload, m->len, now);
        else
        {
            g_f103_info_valid = 0u;
            g_f103_compatible = 0u;
            invalidate_sync(now);
            g_protocol_info_pending = 1u;
            g_next_protocol_info_us = now + F103_OFFLINE_TIMEOUT_US / 2u;
        }
    }
    else if (transaction == TXN_UART_RECOVERY_DIAG)
    {
        if (m->cmd == RSP_JY901B)
            handle_uart_recovery_response(m->payload, m->len, now);
        else
        {
            g_f103_uart_recovery_valid = 0u;
            g_next_uart_recovery_diag_us =
                now + F103_UART_RECOVERY_PERIOD_US;
        }
    }
    else if (transaction == TXN_MOTION)
    {
        /* The next refresh is deadline-driven.  A protocol error is not
         * retried in a tight loop; capability negotiation remains the gate. */
        g_next_motion_us = now + F103_MOTION_REFRESH_US;
    }
    else if (transaction == TXN_CONTROL)
    {
        response[0] = STATUS_DOWNSTREAM_TIMEOUT;
        response[1] = g_control_usb_sub;
        response[2] = g_control_action;
        response[3] = 0u;
        response[4] = 0u;
        response[5] = 0u;
        response[6] = 0u;
        response[7] = 0u;
        if (m->cmd == RSP_JY901B && m->len >= 7u &&
            m->payload[1] == SUB_VQF_CONTROL)
        {
            response[0] = m->payload[0];
            response[3] = m->payload[3];
            response[4] = m->payload[6];
            response[5] = m->payload[2];
            response[6] = m->payload[4];
            response[7] = m->payload[5];
        }
        else if (m->cmd == RSP_ERROR && m->len >= 2u)
            response[0] = m->payload[1];
        if (g_control_usb_pending)
            (void)queue_usb_frame(RSP_F407_DEBUG, g_control_usb_seq,
                                  response, sizeof(response));
        g_control_usb_pending = 0u;
    }
}

static void send_pps_diagnostics(uint8_t seq)
{
    uint8_t p[64];uint64_t now=F103Link_NowUs(),age;PpsOutputSnapshot output;
    memset(p,0,sizeof(p));PpsOutput_Get(&output);
    p[1]=4u;p[2]=1u;
    p[3]=g_sync_valid?(PpsFit_Locked(&g_pps,now)?2u:1u):0u;
    wr_u32(p+4,output.sequence);wr_u32(p+8,g_pps.local_seq);
    wr_u32(p+12,g_pps.accepted);wr_u32(p+16,g_pps.rejected);
    wr_u32(p+20,(uint32_t)g_pps.rate_ppb);wr_u32(p+24,(uint32_t)g_pps.residual_us);
    age=now>=g_pps.last_good?now-g_pps.last_good:0xFFFFFFFFu;
    wr_u32(p+28,!g_pps.count || age>0xFFFFFFFFu?0xFFFFFFFFu:(uint32_t)age);
    wr_u64(p+32,g_pps.master);wr_u64(p+40,g_pps.local);
    wr_u32(p+48,output.faults);wr_u32(p+52,g_pps_capture_errors);
    wr_u64(p+56,g_f103_boot_id);
    (void)queue_usb_frame(RSP_SYSTEM_INFO,seq,p,sizeof(p));
}

static void send_f407_pose(uint8_t seq)
{
    uint8_t response[256];
    uint64_t now = F103Link_NowUs();
    uint64_t sample_time;
    uint64_t age;
    uint8_t fresh;

    memset(response, 0, sizeof(response));
    response[1] = F407_SUB_GET;
    response[3] = VQF_config;
    response[5] = g_sync_valid;
    response[7] = g_f103_compatible;
    if (!f103_is_online(now) || !g_f103_compatible)
    {
        response[0] = !f103_is_online(now) ? STATUS_F103_OFFLINE
                                           : STATUS_F103_INCOMPATIBLE;
        (void)queue_usb_frame(RSP_F407_DEBUG, seq, response, 16u);
        return;
    }
    if (g_full_valid)
    {
        sample_time = g_full_pose.f407_sample_time_us;
        age = now >= sample_time ? now - sample_time : 0u;
        fresh = age <= F103_POSE_STALE_US;
        response[0] = fresh ? STATUS_OK : STATUS_CACHE_STALE;
        if (!fresh) g_diag.cache_stale_responses++;
        response[2] = fresh;
        response[4] = g_full_pose.fusion_mode;
        response[6] = g_full_pose.enabled;
        wr_u32(&response[8], age > 0xFFFFFFFFu ? 0xFFFFFFFFu
                                               : (uint32_t)age);
        wr_u32(&response[12], g_sync_rtt_us);
        memcpy(&response[16], g_full_payload, sizeof(g_full_payload));
        /* Expose the F103 sample mapped into the F407 monotonic clock
         * domain.  The PC can map this once more into its own monotonic
         * domain using F407_SUB_TIME_SYNC. */
        wr_u64(&response[248], g_full_pose.f407_sample_time_us);
        (void)queue_usb_frame(RSP_F407_DEBUG, seq, response,
                              sizeof(response));
    }
    else
    {
        if (!g_sync_valid) response[0] = STATUS_SYNC_INVALID;
        else response[0] = STATUS_NO_CACHE;
        (void)queue_usb_frame(RSP_F407_DEBUG, seq, response, 16u);
    }
}

static void send_f407_time_sync(uint8_t seq, const uint8_t *request)
{
    uint8_t response[26];
    uint64_t pc_t0_us;
    uint64_t f407_t1_us;
    uint64_t f407_t2_us;

    /* Four-timestamp exchange:
     *   t0 PC transmit, t1 F407 request handling,
     *   t2 F407 response creation, t3 PC receive.
     * The PC estimates offset and path delay using the NTP equations. */
    f407_t1_us = F103Link_NowUs();
    pc_t0_us = rd_u64(&request[1]);
    response[0] = STATUS_OK;
    response[1] = F407_SUB_TIME_SYNC;
    wr_u64(&response[2], pc_t0_us);
    wr_u64(&response[10], f407_t1_us);
    f407_t2_us = F103Link_NowUs();
    wr_u64(&response[18], f407_t2_us);
    (void)queue_usb_frame(RSP_F407_DEBUG, seq, response, sizeof(response));
}

static void request_f407_control(uint8_t seq, uint8_t sub, uint8_t action)
{
    uint8_t response[3];
    uint64_t now = F103Link_NowUs();
    if (!f103_is_online(now) || !g_f103_compatible)
    {
        response[0] = !f103_is_online(now) ? STATUS_F103_OFFLINE
                                           : STATUS_F103_INCOMPATIBLE;
        response[1] = sub;
        response[2] = action;
        (void)queue_usb_frame(RSP_F407_DEBUG, seq, response,
                              sizeof(response));
        return;
    }
    if (g_control_pending || g_control_usb_pending)
    {
        response[0] = STATUS_BUSY;
        response[1] = sub;
        response[2] = action;
        (void)queue_usb_frame(RSP_F407_DEBUG, seq, response,
                              sizeof(response));
        return;
    }
    g_control_action = action;
    g_control_usb_seq = seq;
    g_control_usb_sub = sub;
    g_control_usb_pending = 1u;
    g_control_pending = 1u;
}

static void send_system_protocol_info(uint8_t seq)
{
    uint8_t response[64];
    memset(response, 0, sizeof(response));
    response[0] = STATUS_OK;
    response[1] = SYSTEM_SUB_PROTOCOL_INFO;
    response[2] = F407_PROTOCOL_MAJOR;
    response[3] = F407_PROTOCOL_MINOR;
    response[4] = F407_FIRMWARE_MAJOR;
    response[5] = F407_FIRMWARE_MINOR;
    response[6] = F407_FIRMWARE_PATCH;
    response[7] = F407_P3_SCHEMA_VERSION;
    wr_u32(&response[8], F407_CAPABILITIES);
    wr_u32(&response[12], F407_BUILD_ID);
    wr_u64(&response[16], g_f407_boot_id);
    wr_u64(&response[24], g_f103_boot_id);
    response[32] = g_f103_protocol_major;
    response[33] = g_f103_protocol_minor;
    response[34] = g_f103_firmware_major;
    response[35] = g_f103_firmware_minor;
    response[36] = g_f103_firmware_patch;
    response[37] = g_f103_vqf_schema;
    response[38] = g_f103_info_valid;
    response[39] = g_sync_valid;
    wr_u32(&response[40], g_f103_capabilities);
    wr_u16(&response[44], 232u);
    wr_u16(&response[46], 256u);
    wr_u32(&response[48], g_f407_reset_cause);
    wr_u32(&response[52], g_f103_build_id);
    wr_u32(&response[56], g_f103_reset_cause);
    response[60] = F407_DIAG_SCHEMA_VERSION;
    response[61] = g_f103_compatible;
    wr_u16(&response[62], g_f103_pose_payload_length);
    (void)queue_usb_frame(RSP_SYSTEM_INFO, seq, response, sizeof(response));
}

static void send_system_diagnostics(uint8_t seq)
{
    uint8_t response[128];
    uint16_t pos = 4u;
    uint64_t now = F103Link_NowUs();
    uint64_t response_age = g_last_f103_response_us != 0u
                          ? now - g_last_f103_response_us : 0xFFFFFFFFu;
    uint64_t pose_age = g_pose_payload_valid &&
                        now >= g_pose.f407_sample_time_us
                      ? now - g_pose.f407_sample_time_us : 0xFFFFFFFFu;
#define PUT_DIAG_U32(value) do { wr_u32(&response[pos], (value)); pos += 4u; } while (0)
    memset(response, 0, sizeof(response));
    response[0] = STATUS_OK;
    response[1] = SYSTEM_SUB_DIAGNOSTICS;
    response[2] = F407_DIAG_SCHEMA_VERSION;
    PUT_DIAG_U32(g_diag.usb_rx_dropped_bytes);
    PUT_DIAG_U32(g_diag.uart_rx_dropped_bytes);
    PUT_DIAG_U32(g_diag.usb_crc_errors);
    PUT_DIAG_U32(g_diag.uart_crc_errors);
    PUT_DIAG_U32(g_diag.usb_length_errors);
    PUT_DIAG_U32(g_diag.uart_length_errors);
    PUT_DIAG_U32(g_diag.usb_resync_count);
    PUT_DIAG_U32(g_diag.uart_resync_count);
    PUT_DIAG_U32(g_diag.f103_request_timeouts);
    PUT_DIAG_U32(g_diag.f103_tx_start_busy);
    PUT_DIAG_U32(g_diag.f103_seq_mismatch);
    PUT_DIAG_U32(g_diag.f103_cmd_mismatch);
    PUT_DIAG_U32(g_diag.f103_unexpected_frames);
    PUT_DIAG_U32(g_diag.pose_queries_started);
    PUT_DIAG_U32(g_diag.pose_responses);
    PUT_DIAG_U32(g_diag.pose_schedule_skips);
    PUT_DIAG_U32(g_diag.cache_stale_responses);
    PUT_DIAG_U32(g_diag.f103_restart_count);
    PUT_DIAG_U32(g_diag.sync_reject_rtt);
    PUT_DIAG_U32(g_diag.sync_reject_offset);
    PUT_DIAG_U32(g_diag.sync_invalidations);
    PUT_DIAG_U32(g_diag.sync_recoveries);
    PUT_DIAG_U32(g_diag.usb_tx_queue_drops);
    PUT_DIAG_U32(g_diag.usb_tx_busy_retries);
    PUT_DIAG_U32(g_diag.uart_error_count);
    PUT_DIAG_U32(g_diag.main_loop_max_gap_us);
    PUT_DIAG_U32(g_diag.process_max_us);
    PUT_DIAG_U32(g_diag.f103_max_transaction_us);
#undef PUT_DIAG_U32
    response[116] = g_sync_valid;
    response[117] = g_f103_info_valid;
    response[118] = f103_is_online(now);
    response[119] = g_pose_payload_valid;
    wr_u32(&response[120], response_age > 0xFFFFFFFFu
                              ? 0xFFFFFFFFu : (uint32_t)response_age);
    wr_u32(&response[124], pose_age > 0xFFFFFFFFu
                              ? 0xFFFFFFFFu : (uint32_t)pose_age);
    (void)queue_usb_frame(RSP_SYSTEM_INFO, seq, response, sizeof(response));
}

static void send_uart_recovery_diagnostics(uint8_t seq)
{
    uint8_t response[96];
    uint8_t flags = 0u;
    uint8_t remote_fresh;
    uint8_t i;
    uint16_t pos = 4u;
    uint64_t now = F103Link_NowUs();
    uint64_t remote_age = g_f103_uart_recovery_valid &&
                          now >= g_last_f103_uart_recovery_us
                        ? now - g_last_f103_uart_recovery_us
                        : 0xFFFFFFFFu;

    remote_fresh = remote_age <= F103_OFFLINE_TIMEOUT_US * 4u;
    if (g_uart_rx_running) flags |= 0x01u;
    if (g_uart_rx_recovery_state != UART_RX_RECOVERY_IDLE) flags |= 0x02u;
    if (remote_fresh) flags |= 0x04u;
    if (remote_fresh && (g_f103_uart_recovery_flags & 0x01u)) flags |= 0x08u;
    if (remote_fresh && (g_f103_uart_recovery_flags & 0x02u)) flags |= 0x10u;
    if (g_uart_tx_busy) flags |= 0x20u;

    memset(response, 0, sizeof(response));
    response[0] = STATUS_OK;
    response[1] = SYSTEM_SUB_UART_RECOVERY;
    response[2] = F407_UART_RECOVERY_SCHEMA_VERSION;
    response[3] = flags;
#define PUT_RECOVERY_U32(value) do { wr_u32(&response[pos], (value)); pos += 4u; } while (0)
    PUT_RECOVERY_U32(g_diag.uart_error_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.line_error_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.dma_error_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.rx_abort_attempt_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.rx_abort_fail_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.rx_restart_attempt_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.rx_restart_fail_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.rx_restart_success_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.tx_abort_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.transaction_abort_count);
    PUT_RECOVERY_U32(g_uart_recovery_diag.last_error_code);
    for (i = 0u; i < 11u; ++i)
        PUT_RECOVERY_U32(remote_fresh ? g_f103_uart_recovery_diag[i] : 0u);
    PUT_RECOVERY_U32(remote_age > 0xFFFFFFFFu
                   ? 0xFFFFFFFFu : (uint32_t)remote_age);
#undef PUT_RECOVERY_U32
    (void)queue_usb_frame(RSP_SYSTEM_INFO, seq, response, sizeof(response));
}

static uint8_t motor_result_status(MotorCAN_Result_t result)
{
    switch (result)
    {
        case MOTOR_CAN_OK: return STATUS_OK;
        case MOTOR_CAN_INVALID_ARGUMENT: return STATUS_BAD_PAYLOAD;
        case MOTOR_CAN_QUEUE_FULL: return STATUS_BUSY;
        case MOTOR_CAN_NOT_INITIALIZED:
        case MOTOR_CAN_HAL_ERROR:
        default: return STATUS_CAN_NOT_READY;
    }
}

static void motor_watchdog_refresh(float left_rpm, float right_rpm)
{
    float vx_hint = 0.0f;
    float wz_hint = 0.0f;
    g_motor_watchdog_last_ms = HAL_GetTick();
    g_motor_watchdog_active =
        ((left_rpm > 0.001f) || (left_rpm < -0.001f) ||
         (right_rpm > 0.001f) || (right_rpm < -0.001f)) ? 1u : 0u;
    if (g_motor_watchdog_active)
    {
        if ((left_rpm + right_rpm > 0.001f) ||
            (left_rpm + right_rpm < -0.001f)) vx_hint = 0.10f;
        if ((right_rpm - left_rpm > 0.001f) ||
            (right_rpm - left_rpm < -0.001f)) wz_hint = 0.10f;
        F103Link_SetVehicleMotion(vx_hint, wz_hint,
                                  F103_MOTION_HINT_VALIDITY_MS);
    }
    else
    {
        F103Link_SetVehicleMotion(0.0f, 0.0f, 0u);
    }
}

static void service_motor_watchdog(void)
{
    if (g_motor_watchdog_active &&
        (uint32_t)(HAL_GetTick() - g_motor_watchdog_last_ms) >
        MOTOR_PC_WATCHDOG_MS)
    {
        if (Chassis_EmergencyStop() == MOTOR_CAN_OK)
        {
            ++g_motor_watchdog_stop_count;
            g_motor_watchdog_active = 0u;
            F103Link_SetVehicleMotion(0.0f, 0.0f, 0u);
        }
    }
}

static void send_motor_command_result(uint8_t seq, uint8_t sub,
                                      uint8_t detail,
                                      MotorCAN_Result_t result)
{
    uint8_t response[8];
    response[0] = motor_result_status(result);
    response[1] = sub;
    response[2] = detail;
    response[3] = g_motor_watchdog_active;
    wr_u16(&response[4], (uint16_t)(MOTOR_CAN_TX_QUEUE_DEPTH -
                                    MotorCAN_GetQueueFree()));
    wr_u16(&response[6], MOTOR_PC_WATCHDOG_MS);
    (void)queue_usb_frame(RSP_MOTOR, seq, response, sizeof(response));
}

static void send_motor_status(uint8_t seq)
{
    uint8_t response[64];
    uint8_t flags = 0u;
    MotorCAN_Diagnostics_t d;
    MotorCAN_GetDiagnostics(&d);
    memset(response, 0, sizeof(response));
    if (d.initialized) flags |= 0x01u;
    if (d.listening) flags |= 0x02u;
    if (g_motor_watchdog_active) flags |= 0x04u;
    response[0] = d.initialized ? STATUS_OK : STATUS_CAN_NOT_READY;
    response[1] = MOTOR_SUB_STATUS;
    response[2] = 1u;
    response[3] = flags;
    wr_u16(&response[4], d.tx_queue_used);
    wr_u16(&response[6], MotorCAN_GetQueueFree());
    wr_u32(&response[8], d.tx_commands_queued);
    wr_u32(&response[12], d.tx_frames_submitted);
    wr_u32(&response[16], d.tx_frames_completed);
    wr_u32(&response[20], d.tx_queue_full);
    wr_u32(&response[24], d.tx_hal_errors);
    wr_u32(&response[28], d.tx_abort_count);
    wr_u32(&response[32], d.rx_frames);
    wr_u32(&response[36], d.rx_dropped);
    wr_u32(&response[40], d.rx_fifo_full);
    wr_u32(&response[44], d.rx_fifo_overrun);
    wr_u32(&response[48], d.error_interrupts);
    wr_u32(&response[52], d.bus_off_count);
    wr_u32(&response[56], d.restart_count);
    wr_u32(&response[60], g_motor_watchdog_stop_count);
    (void)queue_usb_frame(RSP_MOTOR, seq, response, sizeof(response));
}

static void send_motor_rx_frame(uint8_t seq)
{
    uint8_t response[20];
    MotorCAN_RxFrame_t frame;
    memset(response, 0, sizeof(response));
    response[1] = MOTOR_SUB_RX_POP;
    if (!MotorCAN_PopRxFrame(&frame))
    {
        response[0] = STATUS_NO_CACHE;
        (void)queue_usb_frame(RSP_MOTOR, seq, response, sizeof(response));
        return;
    }
    response[0] = STATUS_OK;
    response[2] = frame.dlc;
    response[3] = 1u;
    wr_u32(&response[4], frame.ext_id);
    wr_u32(&response[8], frame.received_ms);
    memcpy(&response[12], frame.data, 8u);
    (void)queue_usb_frame(RSP_MOTOR, seq, response, sizeof(response));
}

static void handle_motor_usb(const ProtocolMessage *m)
{
    uint8_t sub;
    uint8_t action;
    MotorCAN_Result_t result;
    float left_rpm;
    float right_rpm;
    uint32_t can_id;

    if (m->len < 1u)
    {
        send_motor_command_result(m->seq, 0u, 0u,
                                  MOTOR_CAN_INVALID_ARGUMENT);
        return;
    }
    sub = m->payload[0];
    if ((sub == MOTOR_SUB_STATUS) && (m->len == 1u))
    {
        send_motor_status(m->seq);
        return;
    }
    if ((sub == MOTOR_SUB_CHASSIS_SPEED) && (m->len == 10u))
    {
        left_rpm = rd_f32(&m->payload[2]);
        right_rpm = rd_f32(&m->payload[6]);
        result = Chassis_SetDifferentialRPM(left_rpm, right_rpm,
                                            m->payload[1]);
        if (result == MOTOR_CAN_OK)
            motor_watchdog_refresh(left_rpm, right_rpm);
        send_motor_command_result(m->seq, sub, m->payload[1], result);
        return;
    }
    if ((sub == MOTOR_SUB_CONTROL) && (m->len == 2u))
    {
        action = m->payload[1];
        switch (action)
        {
            case 0u: result = Chassis_Enable(true); break;
            case 1u: result = Chassis_Enable(false); break;
            case 2u: result = Chassis_Stop(); break;
            case 3u: result = Chassis_EmergencyStop(); break;
            case 4u: result = Chassis_ClearFaults(); break;
            case 5u: result = Chassis_SetCommandEcho(true); break;
            case 6u: result = Chassis_SetCommandEcho(false); break;
            default: result = MOTOR_CAN_INVALID_ARGUMENT; break;
        }
        if ((result == MOTOR_CAN_OK) &&
            ((action == 1u) || (action == 2u) || (action == 3u)))
            motor_watchdog_refresh(0.0f, 0.0f);
        send_motor_command_result(m->seq, sub, action, result);
        return;
    }
    if ((sub == MOTOR_SUB_RAW_COMMAND) && (m->len >= 7u) &&
        (m->payload[1] == (uint8_t)(m->len - 2u)))
    {
        result = MotorCAN_QueueRawCommand(&m->payload[2], m->payload[1]);
        if (result == MOTOR_CAN_OK)
        {
            uint8_t function = m->payload[4];
            if ((function == 0xE0u) || (function == 0xE4u) ||
                (function == 0xF0u) ||
                (function == 0xF1u))
            {
                g_motor_watchdog_active = 1u;
                g_motor_watchdog_last_ms = HAL_GetTick();
                F103Link_SetVehicleMotion(0.10f, 0.10f,
                                          F103_MOTION_HINT_VALIDITY_MS);
            }
            else if ((function == 0xFCu) ||
                     ((function == 0xFAu) && (m->payload[5] == 1u)))
            {
                motor_watchdog_refresh(0.0f, 0.0f);
            }
        }
        send_motor_command_result(m->seq, sub, m->payload[1], result);
        return;
    }
    if ((sub == MOTOR_SUB_RAW_CAN_ID) && (m->len >= 11u) &&
        (m->payload[1] == (uint8_t)(m->len - 6u)))
    {
        uint8_t function;
        can_id = rd_u32(&m->payload[2]);
        result = MotorCAN_QueueRawCommandOnId(&m->payload[6],
                                              m->payload[1], can_id);
        if (result == MOTOR_CAN_OK)
        {
            function = m->payload[8];
            if ((function == 0xE0u) || (function == 0xE4u) ||
                (function == 0xF0u) ||
                (function == 0xF1u))
            {
                g_motor_watchdog_active = 1u;
                g_motor_watchdog_last_ms = HAL_GetTick();
                F103Link_SetVehicleMotion(0.10f, 0.10f,
                                          F103_MOTION_HINT_VALIDITY_MS);
            }
            else if ((function == 0xFCu) ||
                     ((function == 0xFAu) && (m->payload[9] == 1u)))
            {
                motor_watchdog_refresh(0.0f, 0.0f);
            }
        }
        send_motor_command_result(m->seq, sub, m->payload[1], result);
        return;
    }
    if ((sub == MOTOR_SUB_RX_POP) && (m->len == 1u))
    {
        send_motor_rx_frame(m->seq);
        return;
    }
    send_motor_command_result(m->seq, sub, 0u,
                              MOTOR_CAN_INVALID_ARGUMENT);
}

static void dispatch_host_message(const ProtocolMessage *m);
static void on_usb_message(const ProtocolMessage *m)
{
 ProtocolMessage u;const ProtocolMessage *a=m;uint8_t fresh=0,error[2];
 if(WifiPort_Selected()){
  if(m->cmd==0x41){
   if(!WifiPort_Envelope(m->payload,m->len,F103Link_NowUs())){
    error[0]=0x40;error[1]=STATUS_BAD_PAYLOAD;(void)queue_usb_frame(RSP_ERROR,m->seq,error,2);return;
   }
   u.cmd=m->payload[0];u.seq=m->seq;u.len=(uint16_t)(m->len-9);
   memcpy(u.payload,m->payload+9,u.len);a=&u;fresh=1;
  }
  if(!WifiPort_Allowed(a->cmd,a->payload,a->len,fresh)){
   if(a->cmd==0x40){error[0]=APP_LOCKED;error[1]=a->len?a->payload[0]:0;(void)queue_usb_frame(0xC0,a->seq,error,2);}
   else{error[0]=a->cmd;error[1]=STATUS_UNSUPPORTED;(void)queue_usb_frame(RSP_ERROR,a->seq,error,2);}return;
  }
 }
 dispatch_host_message(a);
}
static void dispatch_host_message(const ProtocolMessage *m)
{
    uint8_t error[2];
    if (VehicleApp_Command(m->cmd, m->seq, m->payload, m->len)) return;
    if (m->cmd == CMD_JY901B)
    {
        uint8_t valid = 0u;
        const uint8_t *p = m->payload;
        uint16_t n = m->len;
        if (n != 0u)
        {
            switch (p[0])
            {
            case 1: case 9: valid = n == 1u; break;
            case 2: valid = n == 4u && p[3] != 0u && p[3] <= 125u; break;
            case 3: valid = n == 6u; break;
            case 4: case 8: valid = n == 3u; break;
            case 5: case 6: valid = n == 2u; break;
            case 7: valid = (n == 3u && p[2] == 0u) || (n == 8u && p[2] == 1u); break;
            case 11: valid = (n == 2u && (p[1] == 0u || p[1] == 2u)) || (n == 14u && p[1] == 1u); break;
            case 12: valid = (n == 2u && (p[1] == 0u || p[1] == 2u)) || (n == 50u && p[1] == 1u); break;
            default: break;
            }
        }
        error[0] = CMD_JY901B;
        error[1] = STATUS_BAD_PAYLOAD;
        if (valid)
        {
            error[1] = STATUS_BUSY;
            if (VehicleApp_Mode() == APP_DEBUG && g_f103_compatible &&
                !g_proxy_pending && g_transaction != TXN_DEBUG_PROXY)
            {
                memcpy(g_proxy_request, p, n); g_proxy_length = n;
                g_proxy_usb_seq = m->seq; g_proxy_pending = 1u; g_proxy_internal = 0u;
                /* Register writes/calibration may block the F103 sampler.
                   Stop vehicle motion before allowing those operations. */
                if (p[0] == 1u || p[0] == 3u || p[0] == 4u || p[0] == 7u ||
                    p[0] == 8u || p[0] == 11u || p[0] == 12u) VehicleApp_Stop();
                return;
            }
        }
        (void)queue_usb_frame(RSP_ERROR, m->seq, error, 2u); return;
    }
    /* ECHO proves that the selected USB CDC port is this F407 gateway.  It
     * must not depend on the downstream F103 being connected, otherwise the
     * PC cannot open the diagnostic UI to investigate that downstream link. */
    if (m->cmd == CMD_ECHO)
    {
        (void)queue_usb_frame(RSP_ECHO, m->seq, m->payload, m->len);
        return;
    }
    if (m->cmd == CMD_F407_DEBUG && m->len >= 1u)
    {
        if (m->payload[0] == F407_SUB_GET && m->len == 1u)
            send_f407_pose(m->seq);
        else if (m->payload[0] == F407_SUB_SET_MODE && m->len == 2u &&
                 m->payload[1] <= 1u && VehicleApp_Mode()==APP_DEBUG)
            request_f407_control(m->seq, F407_SUB_SET_MODE,
                                 m->payload[1] ? 4u : 3u);
        else if (m->payload[0] == F407_SUB_CONTROL && m->len == 2u && VehicleApp_Mode()==APP_DEBUG &&
                 (m->payload[1] == 0u || m->payload[1] == 1u ||
                  m->payload[1] == 2u || m->payload[1] == 5u))
            request_f407_control(m->seq, F407_SUB_CONTROL, m->payload[1]);
        else if (m->payload[0] == F407_SUB_TIME_SYNC && m->len == 9u)
            send_f407_time_sync(m->seq, m->payload);
        else
        {
            error[0] = CMD_F407_DEBUG;
            error[1] = STATUS_BAD_PAYLOAD;
            (void)queue_usb_frame(RSP_ERROR, m->seq, error, 2u);
        }
        return;
    }
    if (m->cmd == CMD_SYSTEM_INFO && m->len == 1u)
    {
        if (m->payload[0] == SYSTEM_SUB_PROTOCOL_INFO)
            send_system_protocol_info(m->seq);
        else if (m->payload[0] == SYSTEM_SUB_DIAGNOSTICS)
            send_system_diagnostics(m->seq);
        else if (m->payload[0] == 4u)
            send_pps_diagnostics(m->seq);
        else if (m->payload[0] == SYSTEM_SUB_UART_RECOVERY)
            send_uart_recovery_diagnostics(m->seq);
        else
        {
            error[0] = CMD_SYSTEM_INFO;
            error[1] = STATUS_UNSUPPORTED;
            (void)queue_usb_frame(RSP_ERROR, m->seq, error, 2u);
        }
        return;
    }
    if (m->cmd == CMD_MOTOR)
    {
        /* 旧CMD30的准入和有界CAN入队必须是同一原子区，STOP不能穿插后补发旧动作。
         * handler只组帧/入队，不等待总线发送；恢复进入前PRIMASK，兼容已有屏蔽上下文。 */
        uint32_t key = __get_PRIMASK();
        __disable_irq();
        if (!VehicleApp_LegacyAllowed(m->payload, m->len))
        { __set_PRIMASK(key); error[0] = CMD_MOTOR; error[1] = STATUS_BUSY;
          (void)queue_usb_frame(RSP_ERROR, m->seq, error, 2u); return; }
        handle_motor_usb(m);
        __set_PRIMASK(key);
        return;
    }

    /* The vehicle firmware intentionally exposes only the P3 cache/control
     * API. P1/P2 calibration is performed by connecting the PC to F103. */
    error[0] = m->cmd;
    error[1] = STATUS_UNSUPPORTED;
    (void)queue_usb_frame(RSP_ERROR, m->seq, error, 2u);
}

static void parser_feed(FrameParser *p, uint8_t byte, uint8_t uart_source)
{
    ProtocolMessage message;
    switch (p->state)
    {
        case 0: if (byte == HEAD1) p->state = 1u; break;
        case 1:
            if (byte == HEAD2) p->state = 2u;
            else
            {
                if (uart_source) g_diag.uart_resync_count++;
                else g_diag.usb_resync_count++;
                p->state = byte == HEAD1 ? 1u : 0u;
            }
            break;
        case 2: p->cmd = byte; p->state = 3u; break;
        case 3: p->seq = byte; p->state = 4u; break;
        case 4: p->len = byte; p->state = 5u; break;
        case 5:
            p->len |= (uint16_t)byte << 8;
            p->pos = 0u;
            if (p->len > MAX_PAYLOAD)
            {
                if (uart_source) g_diag.uart_length_errors++;
                else g_diag.usb_length_errors++;
                p->state = 0u;
            }
            else p->state = p->len == 0u ? 7u : 6u;
            break;
        case 6:
            p->payload[p->pos++] = byte;
            if (p->pos >= p->len) p->state = 7u;
            break;
        case 7: p->received_crc = byte; p->state = 8u; break;
        case 8:
            p->received_crc |= (uint16_t)byte << 8;
            if (validate_message(p))
            {
                message.cmd = p->cmd;
                message.seq = p->seq;
                message.len = p->len;
                if (p->len != 0u) memcpy(message.payload, p->payload, p->len);
                if (uart_source) on_uart_message(&message);
                else on_usb_message(&message);
            }
            else if (uart_source) g_diag.uart_crc_errors++;
            else g_diag.usb_crc_errors++;
            p->state = 0u;
            break;
        default: p->state = 0u; break;
    }
}

static uint8_t begin_transaction(TransactionKind kind, uint8_t cmd,
                                 const uint8_t *payload, uint16_t len,
                                 uint64_t now)
{
    uint16_t frame_len;
    uint32_t key;
    uint8_t seq = ++g_bus_seq;
    if (g_uart_tx_busy)
    {
        g_diag.f103_tx_start_busy++;
        return 0u;
    }
    frame_len = build_frame(g_uart_tx_buffer, cmd, seq, payload, len);
    key = __get_PRIMASK();
    __disable_irq();
    /* 必须在DMA可产生完成中断前发布上下文；失败不留下伪忙/伪事务。 */
    g_uart_tx_busy = 1u;
    g_transaction_seq = seq;
    g_transaction_start_us = now;
    g_transaction = kind;
    if (HAL_UART_Transmit_DMA(&huart3, g_uart_tx_buffer, frame_len) != HAL_OK)
    {
        g_uart_tx_busy = 0u;
        g_transaction = TXN_NONE;
        g_diag.f103_tx_start_busy++;
        __set_PRIMASK(key);
        return 0u;
    }
    __set_PRIMASK(key);
    return 1u;
}

static void service_usb_tx(void)
{
    uint8_t tail, next, wireless;
    uint16_t len;
    if (g_usb_tx_active || g_usb_tx_tail == g_usb_tx_head) return;
    tail = g_usb_tx_tail;
    next = tail;
    wireless = WifiPort_Selected();
    len = 0u;
    /* Prompt/SEND OK are per AT transaction, not per protocol frame. Pack
       complete queued frames without waiting to fill, reordering, or splitting.
       The gateway is the sole queue producer; the modem owns its accepted copy. */
    do {
        uint16_t size = g_usb_tx_length[next];
        if ((uint32_t)len + size > sizeof(g_usb_tx_active_buffer)) break;
        memcpy(g_usb_tx_active_buffer + len, g_usb_tx_queue[next], size);
        len = (uint16_t)(len + size);
        next = (uint8_t)((next + 1u) % USB_TX_QUEUE_SIZE);
    } while (wireless && next != g_usb_tx_head);
    g_usb_tx_active = 1u; /* Publish before the completion IRQ can run. */
    if (wireless?WifiPort_Send(g_usb_tx_active_buffer,len):(CDC_Transmit_FS(g_usb_tx_active_buffer, len) == USBD_OK))
    {
        g_usb_tx_tail = next; /* Backpressure leaves the entire batch queued. */
    }
    else
    {
        g_usb_tx_active = 0u;
        g_diag.usb_tx_busy_retries++;
    }
}

static void record_process_timing(uint64_t start)
{
    uint64_t elapsed = F103Link_NowUs() - start;
    if (elapsed > g_diag.process_max_us)
        g_diag.process_max_us = elapsed > 0xFFFFFFFFu
                              ? 0xFFFFFFFFu : (uint32_t)elapsed;
}

static void fail_active_transaction(uint64_t now, uint8_t uart_fault)
{
    TransactionKind failed = (TransactionKind)g_transaction;
    uint8_t response[3];
    uint8_t usb_control = g_control_usb_pending;

    if (failed == TXN_NONE)
        return;
    if (now - g_transaction_start_us > g_diag.f103_max_transaction_us)
        g_diag.f103_max_transaction_us =
            now - g_transaction_start_us > 0xFFFFFFFFu
            ? 0xFFFFFFFFu : (uint32_t)(now - g_transaction_start_us);
    if (uart_fault)
        g_uart_recovery_diag.transaction_abort_count++;
    else
        g_diag.f103_request_timeouts++;

    if (failed == TXN_CONTROL && usb_control)
    {
        response[0] = STATUS_DOWNSTREAM_TIMEOUT;
        response[1] = g_control_usb_sub;
        response[2] = g_control_action;
        (void)queue_usb_frame(RSP_F407_DEBUG, g_control_usb_seq,
                              response, sizeof(response));
        g_control_usb_pending = 0u;
    }
    if (failed == TXN_DEBUG_PROXY)
    {
        response[0] = CMD_JY901B; response[1] = STATUS_DOWNSTREAM_TIMEOUT;
        if (!g_proxy_internal) (void)queue_usb_frame(RSP_ERROR, g_proxy_usb_seq, response, 2u);
        g_proxy_internal = 0u;
    }
    g_transaction = TXN_NONE;
    if (failed == TXN_TIME_SYNC)
        g_next_sync_us = now + F103_TIME_SYNC_WARMUP_US;
    else if (failed == TXN_PROTOCOL_INFO)
    {
        g_protocol_info_pending = 1u;
        g_next_protocol_info_us = now + F103_TIME_SYNC_PERIOD_US;
    }
    else if (failed == TXN_CONTROL && !usb_control)
        g_control_pending = 1u;
    else if (failed == TXN_UART_RECOVERY_DIAG)
        g_next_uart_recovery_diag_us = now + F103_UART_RECOVERY_PERIOD_US;
    else if (failed == TXN_MOTION)
        g_next_motion_us = now + F103_MOTION_REFRESH_US;
}

static void service_uart_rx_recovery(uint64_t now)
{
    HAL_StatusTypeDef result;
    UartRxRecoveryState state =
        (UartRxRecoveryState)g_uart_rx_recovery_state;

    if (state == UART_RX_RECOVERY_IDLE || now < g_uart_rx_retry_after_us)
        return;
    if (state == UART_RX_RECOVERY_ABORT)
    {
        g_uart_recovery_diag.rx_abort_attempt_count++;
        result = HAL_UART_AbortReceive(&huart3);
        if (result == HAL_OK)
        {
            g_uart_rx_recovery_state = UART_RX_RECOVERY_START;
            g_uart_rx_retry_after_us = now;
        }
        else
        {
            g_uart_recovery_diag.rx_abort_fail_count++;
            g_uart_rx_retry_after_us = now + UART_RX_RECOVERY_RETRY_US;
        }
        return;
    }

    g_uart_recovery_diag.rx_restart_attempt_count++;
    g_uart_dma_pos = 0u;
    g_uart_rx_tail = g_uart_rx_head;
    memset(&g_uart_parser, 0, sizeof(g_uart_parser));
    result = HAL_UARTEx_ReceiveToIdle_DMA(&huart3, g_uart_dma_rx,
                                         UART_DMA_RX_SIZE);
    if (result == HAL_OK)
    {
        if (huart3.hdmarx != 0)
            __HAL_DMA_DISABLE_IT(huart3.hdmarx, DMA_IT_HT);
        g_uart_rx_running = 1u;
        g_uart_rx_recovery_state = UART_RX_RECOVERY_IDLE;
        g_uart_recovery_diag.rx_restart_success_count++;
    }
    else
    {
        g_uart_rx_running = 0u;
        g_uart_recovery_diag.rx_restart_fail_count++;
        g_uart_rx_recovery_state = UART_RX_RECOVERY_ABORT;
        g_uart_rx_retry_after_us = now + UART_RX_RECOVERY_RETRY_US;
    }
}

void F103Link_Init(void)
{
    uint64_t now;
    memset(&g_pose, 0, sizeof(g_pose));g_full_valid=0;
    memset(&g_usb_parser, 0, sizeof(g_usb_parser));
    memset(&g_uart_parser, 0, sizeof(g_uart_parser));
    memset(&g_diag, 0, sizeof(g_diag));
    memset(&g_uart_recovery_diag, 0, sizeof(g_uart_recovery_diag));
    memset(g_f103_uart_recovery_diag, 0,
           sizeof(g_f103_uart_recovery_diag));
    /* VehicleTime_Init owns TIM5, including its overflow interrupt. */
    if (huart3.Init.BaudRate != F103_UART_BAUDRATE) Error_Handler();
    now = F103Link_NowUs();
    init_f407_identity();
    g_uart_rx_running = 0u;
    g_uart_rx_recovery_state = UART_RX_RECOVERY_START;
    g_uart_rx_retry_after_us = now;
    service_uart_rx_recovery(now);
    g_control_action = VQF_config ? 4u : 3u;
    g_control_pending = 1u;
    g_control_usb_pending = 0u;
    g_protocol_info_pending = 1u;
    g_next_protocol_info_us = now;
    g_next_uart_recovery_diag_us = now;
    g_next_motion_us = now;
    g_next_pose_us = now + F103_POSE_QUERY_PERIOD_US;
    g_next_sync_us = now;
    g_last_process_us = now;
    g_motor_watchdog_active = 0u;
    g_motor_watchdog_last_ms = HAL_GetTick();
    g_motor_watchdog_stop_count = 0u;
}

void F103Link_Process(void)
{
    uint8_t byte;
    uint16_t budget;
    uint64_t now;
    uint64_t process_start;
    uint64_t loop_gap;
    uint8_t payload[11];

    process_start = F103Link_NowUs();
    loop_gap = process_start - g_last_process_us;
    g_last_process_us = process_start;
    if (loop_gap > g_diag.main_loop_max_gap_us)
        g_diag.main_loop_max_gap_us = loop_gap > 0xFFFFFFFFu
                                    ? 0xFFFFFFFFu : (uint32_t)loop_gap;

    service_sync_lifetime(process_start, OtaNode_Owns(1));
    if (!OtaNode_Owns(1)) {
        if (ota_was_active) {
            ota_was_active=0;g_transaction=TXN_NONE;g_uart_tx_busy=0;
            g_uart_rx_tail=g_uart_rx_head;memset(&g_uart_parser,0,sizeof(g_uart_parser));
            invalidate_sync(process_start);g_f103_info_valid=0;g_f103_compatible=0;
            g_protocol_info_pending=1;g_next_protocol_info_us=process_start;
            g_uart_rx_recovery_state=UART_RX_RECOVERY_ABORT;g_uart_rx_retry_after_us=process_start;
        }
        service_uart_rx_recovery(process_start);
    } else ota_was_active=1;
    service_motor_watchdog();

    /* 先服务已排队ACK；回复背压时暂停USB解包，字节留在有界ring中，不执行后丢ACK。
     * 每次仍最多512B；UART/PPS和更高优先级MotorControl不被这个背压阻塞。 */
    service_usb_tx();
    budget = 512u;
    while (budget-- && F103Link_UsbFree()>=2u && ring_pop(&g_usb_rx_tail, &g_usb_rx_head, g_usb_rx_ring, &byte))
        parser_feed(&g_usb_parser, byte, 0u);
    budget = 512u;
    while (budget-- && !OtaNode_Owns(1) && ring_pop(&g_uart_rx_tail, &g_uart_rx_head, g_uart_rx_ring, &byte))
        parser_feed(&g_uart_parser, byte, 1u);

    service_usb_tx();
    /* 升级独占串口期间不发业务请求；恢复业务后先重新发现节点并重建时间映射。 */
    if (OtaNode_Owns(1)) return;
    /* 解析可能更新了最后接收/对时时刻，后续超时判断必须重新采样当前时间。 */
    now = F103Link_NowUs();

    if (g_uart_transaction_abort_pending)
    {
        g_uart_transaction_abort_pending = 0u;
        fail_active_transaction(now, 1u);
    }

    if (g_last_f103_response_us != 0u && !f103_is_online(now) &&
        (g_sync_valid || g_f103_info_valid || g_f103_compatible))
    {
        invalidate_sync(now);
        g_f103_info_valid = 0u;
        g_f103_compatible = 0u;
        g_protocol_info_pending = 1u;
        g_next_protocol_info_us = now;
    }

    if (g_transaction != TXN_NONE &&
        now - g_transaction_start_us > (g_transaction == TXN_DEBUG_PROXY ?
                                       1000000u : F103_TRANSACTION_TIMEOUT_US))
    {
        fail_active_transaction(now, 0u);
    }
    if (g_transaction != TXN_NONE)
    {
        record_process_timing(process_start);
        return;
    }

    if (!g_uart_rx_running ||
        g_uart_rx_recovery_state != UART_RX_RECOVERY_IDLE ||
        g_uart_tx_busy)
    {
        record_process_timing(process_start);
        return;
    }

    if (g_protocol_info_pending && now >= g_next_protocol_info_us)
    {
        payload[0] = SUB_PROTOCOL_INFO;
        if (begin_transaction(TXN_PROTOCOL_INFO, CMD_JY901B,
                              payload, 1u, now))
            g_protocol_info_pending = 0u;
        record_process_timing(process_start);
        return;
    }

    /* Protocol discovery is the hard gate for every downstream operation.
     * An older or malformed F103 may be electrically online, but it must not
     * participate in control, time sync, or P3 pose output. */
    if (!g_f103_compatible)
    {
        record_process_timing(process_start);
        return;
    }

    if (g_control_pending)
    {
        payload[0] = SUB_VQF_CONTROL;
        payload[1] = F103_JY901B_ADDRESS;
        payload[2] = g_control_action;
        if (begin_transaction(TXN_CONTROL, CMD_JY901B, payload, 3u, now))
            g_control_pending = 0u;
        record_process_timing(process_start);
        return;
    }

    if (now >= g_next_sync_us)
    {
        payload[0] = SUB_TIME_SYNC;
        wr_u64(&payload[1], now);
        (void)begin_transaction(TXN_TIME_SYNC, CMD_JY901B,
                                payload, 9u, now);
        record_process_timing(process_start);
        return;
    }

    if (g_sync_valid && (g_f103_capabilities&CAP_PPS_SYNC)) {
        PpsOutputSnapshot edge;PpsOutput_Get(&edge);
        if(edge.valid && edge.sequence!=g_pps_last_query_seq &&
           now>=edge.edge_us+20000u && now<edge.edge_us+200000u) {
            payload[0]=SUB_PPS_CAPTURE;wr_u64(payload+1,now);
            if(begin_transaction(TXN_PPS_CAPTURE,CMD_JY901B,payload,9u,now)) {
                g_pps_query=edge;g_pps_last_query_seq=edge.sequence;
            }
            record_process_timing(process_start);return;
        }
    }

    if (!g_proxy_pending && g_debug_stream && now >= g_next_debug_register_us)
    {
        g_proxy_request[0] = 2u; g_proxy_request[1] = F103_JY901B_ADDRESS;
        g_proxy_request[2] = g_debug_register_phase ? 0x51u : 0x34u;
        g_proxy_request[3] = g_debug_register_phase ? 4u : 21u;
        g_debug_register_phase ^= 1u; g_proxy_length = 4u;
        g_proxy_internal = 1u; g_proxy_pending = 1u;
        g_next_debug_register_us = now + 50000u;
    }
    if (g_proxy_pending)
    {
        if (VehicleApp_Mode() != APP_DEBUG) g_proxy_pending = 0u;
        else if (begin_transaction(TXN_DEBUG_PROXY, CMD_JY901B,
                                   g_proxy_request, g_proxy_length, now))
            g_proxy_pending = 0u;
        record_process_timing(process_start); return;
    }

    if ((g_f103_capabilities & F103_CAP_VEHICLE_MOTION) != 0u &&
        (g_motion_update_pending || g_motion_clear_pending ||
         (g_motion_source_validity_ms != 0u && now >= g_next_motion_us)))
    {
        uint32_t primask = __get_PRIMASK();
        uint32_t generation;
        uint32_t source_update_ms;
        uint16_t source_validity_ms;
        uint8_t update_pending;
        uint8_t clear_pending;
        uint8_t source_fresh;
        float vx;
        float wz;
        uint16_t validity = F103_MOTION_HINT_VALIDITY_MS;

        __disable_irq();
        generation = g_motion_generation;
        source_update_ms = g_motion_source_update_ms;
        source_validity_ms = g_motion_source_validity_ms;
        update_pending = g_motion_update_pending;
        clear_pending = g_motion_clear_pending;
        vx = g_motion_vx_mps;
        wz = g_motion_wz_rads;
        if (primask == 0u) __enable_irq();

        source_fresh = source_validity_ms != 0u &&
            (uint32_t)(HAL_GetTick() - source_update_ms) < source_validity_ms;
        if (!update_pending && !clear_pending && source_fresh &&
            now < g_next_motion_us)
        {
            record_process_timing(process_start);
            return;
        }
        if (clear_pending || !source_fresh)
        {
            vx = 0.0f;
            wz = 0.0f;
            validity = 0u;
        }
        payload[0] = SUB_VQF_MOTION;
        wr_f32(&payload[1], vx);
        wr_f32(&payload[5], wz);
        wr_u16(&payload[9], validity);
        if (begin_transaction(TXN_MOTION, CMD_JY901B, payload, 11u, now))
        {
            primask = __get_PRIMASK();
            __disable_irq();
            if (generation == g_motion_generation)
            {
                g_motion_update_pending = 0u;
                if (validity == 0u)
                {
                    g_motion_clear_pending = 0u;
                    g_motion_source_validity_ms = 0u;
                }
            }
            if (primask == 0u) __enable_irq();
            g_next_motion_us = now + F103_MOTION_REFRESH_US;
        }
        else
            g_next_motion_us = now + F103_MOTION_REFRESH_US;
        record_process_timing(process_start);
        return;
    }

    if ((g_f103_capabilities & F407_CAP_UART_RECOVERY_DIAG) != 0u &&
        now >= g_next_uart_recovery_diag_us)
    {
        payload[0] = SUB_UART_RECOVERY;
        if (begin_transaction(TXN_UART_RECOVERY_DIAG, CMD_JY901B,
                              payload, 1u, now))
            g_next_uart_recovery_diag_us =
                now + F103_UART_RECOVERY_PERIOD_US;
        record_process_timing(process_start);
        return;
    }

    if (now >= g_next_pose_us)
    {
        payload[0] = ((g_f103_capabilities&CAP_COMPACT_POSE)&&VehicleApp_Mode()!=APP_DEBUG)?((g_f103_capabilities&0x800u)?0x12u:0x11u):SUB_VQF_GET;
        /* NORMAL remains compact toward PC. DEBUG alternates real full
         * diagnostics with the dedicated navigation packet, never fabricated full data. */
        if(g_f103_capabilities&CAP_INERTIAL_POSE){
            g_inertial_query_phase^=1u;
            if(VehicleApp_Mode()!=APP_DEBUG||g_inertial_query_phase)payload[0]=0x13u;
        }
        g_pose_query_sub=payload[0];
        if (begin_transaction(TXN_POSE, CMD_JY901B, payload, 1u, now))
        {
            g_diag.pose_queries_started++;
            advance_pose_deadline(now);
        }
    }
    record_process_timing(process_start);
}

void F103Link_UsbRxBytes(const uint8_t *data, uint32_t length)
{
    g_diag.usb_rx_dropped_bytes +=
        ring_push(&g_usb_rx_head, &g_usb_rx_tail, g_usb_rx_ring,
                  data, length);
}

void F103Link_UsbTxComplete(void)
{
    g_usb_tx_active = 0u;
}

uint8_t F103Link_GetPose(F103Pose *out)
{
    uint32_t key;
    uint64_t now;
    if (!out) return 0;
    key = __get_PRIMASK(); __disable_irq();
    /* A higher-priority reader must not spin on a preempted writer. */
    if (g_pose_lock & 1u) { memset(out, 0, sizeof(*out)); }
    else { *out = g_pose; }
    now=F103Link_NowUs();
    /* Normal telemetry must not label an old/future or unsynchronized
       cached observation as valid just because the source's valid bit was set. */
    if (!g_pose_payload_valid || !g_f103_compatible || !g_sync_valid ||
        !out->enabled || !out->f407_sample_time_us ||
        now < out->f407_sample_time_us ||
        now-out->f407_sample_time_us > F103_POSE_STALE_US ||
        now < g_last_sync_sample_us ||
        now-g_last_sync_sample_us >= F103_TIME_SYNC_MAX_AGE_US ||
        (g_pps_used && !PpsFit_Locked(&g_pps,now))) out->valid=0u;
    if(out->compact_only&&!out->accel_valid&&VehicleApp_Mode()==APP_DEBUG)out->valid=0u;
    if (!key) __enable_irq();
    return out->valid;
}

void F103Link_SetVehicleMotion(float vx_mps, float wz_rads,
                               uint16_t source_validity_ms)
{
    uint32_t primask = __get_PRIMASK();

    /* A non-finite hint must never suppress F103's own motion detection.
     * Convert it into an explicit clear, which is safe even if a caller has
     * just produced NaN/Inf during odometry initialization or division. */
    if (!float_is_finite(vx_mps) || !float_is_finite(wz_rads))
    {
        vx_mps = 0.0f;
        wz_rads = 0.0f;
        source_validity_ms = 0u;
    }
    __disable_irq();
    g_motion_vx_mps = vx_mps;
    g_motion_wz_rads = wz_rads;
    g_motion_source_validity_ms = source_validity_ms;
    g_motion_source_update_ms = HAL_GetTick();
    g_motion_generation++;
    g_motion_update_pending = source_validity_ms != 0u;
    g_motion_clear_pending = source_validity_ms == 0u;
    if (primask == 0u) __enable_irq();
}

void HAL_UARTEx_RxEventCallback(UART_HandleTypeDef *huart, uint16_t size)
{
    uint16_t count;
    HAL_UART_RxEventTypeTypeDef event_type;
    if(huart&&huart->Instance==USART1){WifiPort_RxEvent(huart,size);return;}
    if (huart && ((huart->Instance==USART2 && OtaNode_Owns(2)) || (huart->Instance==USART3 && OtaNode_Owns(1)))) return;
    if (huart != 0 && huart->Instance == USART2) { ArmLink_RxEvent(huart, size); return; }
    if (huart == 0 || huart->Instance != USART3) return;
    event_type = HAL_UARTEx_GetRxEventType(huart);
    if (size > UART_DMA_RX_SIZE) size = UART_DMA_RX_SIZE;

    /* In circular DMA mode this HAL reports TC with Size == buffer size,
     * then may report an immediately following IDLE with the same Size even
     * though DMA has received no new byte after wrapping.  TC already moved
     * the complete buffer and reset our cursor to zero, so consuming that
     * boundary IDLE would duplicate 128 stale bytes. */
    if (event_type == HAL_UART_RXEVENT_IDLE &&
        size == UART_DMA_RX_SIZE)
        return;

    if (size >= g_uart_dma_pos)
    {
        count = (uint16_t)(size - g_uart_dma_pos);
        g_diag.uart_rx_dropped_bytes +=
            ring_push(&g_uart_rx_head, &g_uart_rx_tail, g_uart_rx_ring,
                      &g_uart_dma_rx[g_uart_dma_pos], count);
    }
    else
    {
        count = (uint16_t)(UART_DMA_RX_SIZE - g_uart_dma_pos);
        g_diag.uart_rx_dropped_bytes +=
            ring_push(&g_uart_rx_head, &g_uart_rx_tail, g_uart_rx_ring,
                      &g_uart_dma_rx[g_uart_dma_pos], count);
        g_diag.uart_rx_dropped_bytes +=
            ring_push(&g_uart_rx_head, &g_uart_rx_tail, g_uart_rx_ring,
                      g_uart_dma_rx, size);
    }
    g_uart_dma_pos = size == UART_DMA_RX_SIZE ? 0u : size;
}

void HAL_UART_TxCpltCallback(UART_HandleTypeDef *huart)
{
    if(huart&&huart->Instance==USART1){WifiPort_TxComplete();return;}
    if (huart && ((huart->Instance==USART2 && OtaNode_Owns(2)) || (huart->Instance==USART3 && OtaNode_Owns(1)))) return;
    if (huart != 0 && huart->Instance == USART2) ArmLink_TxComplete();
    if (huart != 0 && huart->Instance == USART3) g_uart_tx_busy = 0u;
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    uint32_t error;
    uint8_t tx_was_busy;
    if(huart&&huart->Instance==USART1){WifiPort_Error();return;}
    if (huart && ((huart->Instance==USART2 && OtaNode_Owns(2)) || (huart->Instance==USART3 && OtaNode_Owns(1)))) return;
    if (huart != 0 && huart->Instance == USART2) { ArmLink_Error(); return; }
    if (huart == 0 || huart->Instance != USART3) return;
    error = huart->ErrorCode;
    tx_was_busy = g_uart_tx_busy;
    g_diag.uart_error_count++;
    g_uart_recovery_diag.last_error_code = error;
    if ((error & (HAL_UART_ERROR_PE | HAL_UART_ERROR_NE |
                  HAL_UART_ERROR_FE | HAL_UART_ERROR_ORE)) != 0u)
        g_uart_recovery_diag.line_error_count++;
    if ((error & HAL_UART_ERROR_DMA) != 0u)
    {
        g_uart_recovery_diag.dma_error_count++;
        /* The HAL DMA-error path can terminate both DMA directions.  Only
         * mirror a TX abort when TX was actually active; ordinary RX line
         * errors must never truncate an unrelated request transmission. */
        if (tx_was_busy)
        {
            g_uart_recovery_diag.tx_abort_count++;
            g_uart_tx_busy = 0u;
        }
    }
    g_uart_rx_running = 0u;
    g_uart_rx_recovery_state = UART_RX_RECOVERY_ABORT;
    g_uart_rx_retry_after_us = F103Link_NowUs();
    g_uart_transaction_abort_pending = 1u;
}

/* Only ImuUsbGateway may produce USB packets. Other tasks use AppReply. */
uint8_t F103Link_QueueUsb(uint8_t cmd, uint8_t seq, const uint8_t *p, uint16_t n)
{ if (n > MAX_PAYLOAD) return 0; return queue_usb_frame(cmd, seq, p, n); }
uint8_t F103Link_UsbFree(void)
{ return (uint8_t)((g_usb_tx_tail + USB_TX_QUEUE_SIZE - g_usb_tx_head - 1u) % USB_TX_QUEUE_SIZE); }
void F103Link_ResetUsb(void)
{
    uint32_t key = __get_PRIMASK(); __disable_irq();
    g_usb_rx_tail = g_usb_rx_head; g_usb_tx_tail = g_usb_tx_head; g_usb_tx_active = 0;
    memset(&g_usb_parser, 0, sizeof(g_usb_parser)); g_control_usb_pending = 0;
    g_proxy_pending = 0;
    if (!key) __enable_irq();
}
void F103Link_SetDebugStream(uint8_t enabled)
{ g_debug_stream = enabled && VehicleApp_Mode() == APP_DEBUG; }

/* NORMAL USB topic7: 80B，保留新鲜度、时钟域、boot身份与姿态，不带加速度/角速度。 */
uint16_t F103Link_CompactPose(uint8_t *p)
{
 F103Pose s;uint64_t now=F103Link_NowUs(),age;unsigned i;uint8_t valid=F103Link_GetPose(&s);
 memset(p,0,80);p[0]=7;p[1]=1;p[2]=valid;p[3]=VehicleApp_Mode();
 p[4]=s.fusion_mode;p[5]=g_sync_valid;p[6]=s.enabled;p[7]=g_f103_compatible;
 age=now>=s.f407_sample_time_us?now-s.f407_sample_time_us:0xFFFFFFFFu;
 wr_u32(p+8,age>0xFFFFFFFFu?0xFFFFFFFFu:(uint32_t)age);wr_u32(p+12,s.sync_rtt_us);
 wr_u64(p+16,s.f407_sample_time_us);wr_u32(p+24,s.generation);wr_u32(p+28,s.sample_count);
 for(i=0;i<4;i++)wr_f32(p+32+i*4,s.quat_wxyz[i]);
 wr_f32(p+48,s.roll_rad);wr_f32(p+52,s.pitch_rad);wr_f32(p+56,s.yaw_rad);wr_f32(p+60,s.yaw_unwrapped_rad);
 wr_u64(p+64,s.f103_sample_time_us);wr_u64(p+72,g_f103_boot_id);return 80;
}

uint64_t F103Link_BootId(void){return g_f407_boot_id;}
