#include "motor_can.h"
#include "config.h"
#include "vehicle_app.h"
#include "vehicle_time.h"
#include "odometry_port.h"
/* Standalone driver tests use this inert hook; production links the strong RTOS port. */
__weak void Odometry_CanTx(uint8_t a,uint32_t s,uint64_t t){(void)a;(void)s;(void)t;}
__weak void Odometry_CanCancelled(uint8_t a,uint32_t s,uint64_t t){(void)a;(void)s;(void)t;}

#include <string.h>

#define MOTOR_FRAME_HEAD                 0xC5u
#define MOTOR_FRAME_TAIL                 0x5Cu
#define MOTOR_FCT_SET_CMD_ECHO           0x6Fu
#define MOTOR_FCT_SPEED_MODE             0xF1u
#define MOTOR_FCT_POS_REL_MODE           0xF3u
#define MOTOR_FCT_MOTOR_ENABLE           0xFAu
#define MOTOR_FCT_CLEAR_STATE            0xFBu
#define MOTOR_FCT_STOP_NOW               0xFCu
#define MOTOR_COMMAND_MAX_BYTES          64u
#define MOTOR_ODOMETRY_ECHO_TRANSACTION 1
#define MOTOR_RX_QUEUE_DEPTH             16u
#define MOTOR_RECOVERY_RETRY_MS          100u

typedef struct
{
    uint8_t length;
    uint8_t offset;
    uint32_t ext_id;
    uint32_t odometry_serial;
    uint8_t odometry_echo_open;
    uint8_t data[MOTOR_COMMAND_MAX_BYTES];
} MotorTxCommand_t;

typedef struct
{
    CAN_RxHeaderTypeDef header;
    uint8_t data[8];
    uint32_t received_ms;
    uint64_t received_us;
} MotorRxItem_t;

static CAN_HandleTypeDef *g_can;
static MotorTxCommand_t g_tx_queue[MOTOR_CAN_TX_QUEUE_DEPTH];
static volatile uint16_t g_tx_head;
static volatile uint16_t g_tx_tail;
static volatile uint16_t g_tx_count;
/* Conservative hint, not an exact count. Stale true only costs one scan.
 * Only measurement admission sets it; cancellation clears it under the lock. */
static uint8_t g_odometry_may_be_queued;
static MotorRxItem_t g_rx_queue[MOTOR_RX_QUEUE_DEPTH];
static volatile uint8_t g_rx_head;
static volatile uint8_t g_rx_tail;
static MotorCAN_RxFrame_t g_app_rx_queue[MOTOR_CAN_APP_RX_QUEUE_DEPTH];
static volatile uint8_t g_app_rx_head;
static volatile uint8_t g_app_rx_tail;
static MotorCAN_RxFrame_t g_last_rx;
static volatile uint8_t g_last_rx_valid;
static MotorCAN_Diagnostics_t g_diag;
static volatile uint8_t g_recovery_requested;
static uint8_t g_recovery_abort_requested;
static volatile uint32_t g_recovery_started_ms;
static volatile uint8_t g_safety_stop_pending;
/* 每位对应1~4号电机；入队不算完成，仅成功TX完成IRQ清位。 */
static volatile uint8_t g_safety_disable_needed,g_tx_safety_clear;
static volatile uint8_t g_tx_frame_in_flight;
/* 手册4.1：完整C5指令之间至少2ms；分片之间不插入该间隔。
 * 以最后分片TX完成IRQ为起点，而非入队/邮箱提交或毫秒Tick边界。 */
static volatile uint8_t g_tx_finishes_command,g_command_gap_valid;
/* 仅跟踪里程查询临时打开的回响；STOP清队列/发送中止后仍须收尾。 */
static volatile uint8_t g_odometry_echo_restore,g_tx_echo_clear;
static volatile uint64_t g_command_complete_us;
/* Multi-frame readbacks may still be on the wire after the 2ms command gap.
 * Defer only subsequent reads for 6ms from TX completion; STOP/control retain
 * their original 2ms admission. No blocking wait and no odometry TTL extension. */
static volatile uint8_t g_tx_long_read,g_read_guard_valid;
static volatile uint64_t g_read_complete_us;
static uint8_t MotorCAN_LongRead(uint8_t fn){
 return fn==0x21u||fn==0x22u||fn==0x24u||fn==0x25u||fn==0x26u||fn==0x27u||
        fn==0x28u||fn==0x2Au||fn==0x2Bu||fn==0x31u||fn==0x32u;
}

static const uint8_t g_safety_stop_addresses[4] =
{
    MOTOR_ID_LEFT_1,
    MOTOR_ID_LEFT_2,
    MOTOR_ID_RIGHT_1,
    MOTOR_ID_RIGHT_2
};

static uint32_t MotorCAN_Lock(void)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    return primask;
}

static void MotorCAN_Unlock(uint32_t primask)
{
    if ((primask & 1u) == 0u)
    {
        __enable_irq();
    }
}

/* 控制只让尚未开始的只读查询让路；绝不丢参数写入、运动帧或长命令后半片。
 * 环形队列原位稳定压缩，不在MotorControl栈上放32条临时大数组。 */
uint16_t MotorCAN_YieldQueries(void)
{
    uint32_t key=MotorCAN_Lock();
    uint16_t i,kept=0,used=g_tx_count;
    for(i=0;i<used;i++) {
        uint16_t src=(uint16_t)((g_tx_tail+i)%MOTOR_CAN_TX_QUEUE_DEPTH);
        MotorTxCommand_t *item=&g_tx_queue[src];
        if(item->offset==0u&&item->length==5u&&item->data[0]==0xC5u&&item->data[2]>=0x20u&&item->data[2]<=0x32u) {
            if(item->odometry_serial)Odometry_CanCancelled(item->data[1],item->odometry_serial,VehicleTime_NowUs());
            ++g_diag.tx_queries_yielded;continue;
        }
        if(kept!=i)g_tx_queue[(g_tx_tail+kept)%MOTOR_CAN_TX_QUEUE_DEPTH]=*item;
        kept++;
    }
    g_tx_count=kept;g_tx_head=(uint16_t)((g_tx_tail+kept)%MOTOR_CAN_TX_QUEUE_DEPTH);
    MotorCAN_Unlock(key);return (uint16_t)(MOTOR_CAN_TX_QUEUE_DEPTH-kept);
}

static uint8_t MotorCAN_Checksum(const uint8_t *data, uint8_t length)
{
    uint8_t sum = 0u;
    uint8_t index;
    for (index = 0u; index < length; ++index)
    {
        sum = (uint8_t)(sum + data[index]);
    }
    return sum;
}

static bool MotorCAN_AddressValid(uint8_t address)
{
    return address != 0xFFu;
}

static bool MotorCAN_ExtIdValid(uint32_t ext_id)
{
    return (ext_id <= 0x1FFFFFFFu) &&
           ((ext_id & 0x1FFFFFF0u) == 0x00001000u);
}

static bool MotorCAN_RpmValid(float rpm)
{
    return (rpm == rpm) && (rpm >= 0.0f) && (rpm <= MOTOR_MAX_RPM);
}

static void MotorCAN_BuildSimple(uint8_t *command, uint8_t *length,
                                 uint8_t address, uint8_t function)
{
    command[0] = MOTOR_FRAME_HEAD;
    command[1] = address;
    command[2] = function;
    command[3] = MotorCAN_Checksum(command, 3u);
    command[4] = MOTOR_FRAME_TAIL;
    *length = 5u;
}

static void MotorCAN_BuildSimpleParam(uint8_t *command, uint8_t *length,
                                      uint8_t address, uint8_t function,
                                      uint8_t parameter)
{
    command[0] = MOTOR_FRAME_HEAD;
    command[1] = address;
    command[2] = function;
    command[3] = parameter;
    command[4] = MotorCAN_Checksum(command, 4u);
    command[5] = MOTOR_FRAME_TAIL;
    *length = 6u;
}

static bool MotorCAN_BuildSpeed(uint8_t *command, uint8_t *length,
                                const MotorCAN_SpeedTarget_t *target)
{
    uint32_t bits;
    if ((target == NULL) || !MotorCAN_AddressValid(target->address) ||
        (target->direction > 1u) || (target->acceleration > 200u) ||
        !MotorCAN_RpmValid(target->rpm))
    {
        return false;
    }

    memcpy(&bits, &target->rpm, sizeof(bits));
    command[0] = MOTOR_FRAME_HEAD;
    command[1] = target->address;
    command[2] = MOTOR_FCT_SPEED_MODE;
    command[3] = target->direction;
    command[4] = target->acceleration;
    command[5] = (uint8_t)(bits >> 24);
    command[6] = (uint8_t)(bits >> 16);
    command[7] = (uint8_t)(bits >> 8);
    command[8] = (uint8_t)bits;
    command[9] = MotorCAN_Checksum(command, 9u);
    command[10] = MOTOR_FRAME_TAIL;
    *length = 11u;
    return true;
}

static bool MotorCAN_BuildRelativePosition(uint8_t *command, uint8_t *length,
                                           const MotorCAN_PositionTarget_t *target)
{
    if ((target == NULL) || !MotorCAN_AddressValid(target->address) ||
        (target->direction > 1u) || (target->acceleration > 200u) ||
        (target->rpm > (uint16_t)MOTOR_MAX_RPM))
    {
        return false;
    }

    command[0] = MOTOR_FRAME_HEAD;
    command[1] = target->address;
    command[2] = MOTOR_FCT_POS_REL_MODE;
    command[3] = target->direction;
    command[4] = target->acceleration;
    command[5] = (uint8_t)(target->rpm >> 8);
    command[6] = (uint8_t)target->rpm;
    command[7] = (uint8_t)(target->pulses >> 24);
    command[8] = (uint8_t)(target->pulses >> 16);
    command[9] = (uint8_t)(target->pulses >> 8);
    command[10] = (uint8_t)target->pulses;
    command[11] = 0u; /* Legacy multi-machine synchronization flag. */
    command[12] = MotorCAN_Checksum(command, 12u);
    command[13] = MOTOR_FRAME_TAIL;
    *length = 14u;
    return true;
}

static MotorCAN_Result_t MotorCAN_QueueBatchOnIds(
    uint8_t commands[][MOTOR_COMMAND_MAX_BYTES],
    const uint8_t *lengths, const uint32_t *ext_ids, uint8_t count)
{
    uint32_t primask;
    uint8_t index;

    if ((g_can == NULL) || (g_diag.initialized == 0u))
    {
        return MOTOR_CAN_NOT_INITIALIZED;
    }
    if ((commands == NULL) || (lengths == NULL) || (count == 0u) ||
        (count > MOTOR_CAN_TX_QUEUE_DEPTH))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }

    primask = MotorCAN_Lock();
    if ((uint16_t)(MOTOR_CAN_TX_QUEUE_DEPTH - g_tx_count) < count)
    {
        ++g_diag.tx_queue_full;
        MotorCAN_Unlock(primask);
        return MOTOR_CAN_QUEUE_FULL;
    }

    /* 整批先校验，避免后一个非法条目使前半批已经入队。 */
    for (index = 0u; index < count; ++index)
    {
        uint32_t id = ext_ids == NULL ? MOTOR_CAN_EXT_ID : ext_ids[index];
        if (lengths[index] < 1u || lengths[index] > MOTOR_COMMAND_MAX_BYTES || !MotorCAN_ExtIdValid(id))
        {
            MotorCAN_Unlock(primask);
            return MOTOR_CAN_INVALID_ARGUMENT;
        }
    }
    for (index = 0u; index < count; ++index)
    {
        MotorTxCommand_t *slot = &g_tx_queue[g_tx_head];
        uint32_t ext_id = (ext_ids == NULL) ? MOTOR_CAN_EXT_ID : ext_ids[index];
        if ((lengths[index] < 1u) ||
            (lengths[index] > MOTOR_COMMAND_MAX_BYTES) ||
            !MotorCAN_ExtIdValid(ext_id))
        {
            MotorCAN_Unlock(primask);
            return MOTOR_CAN_INVALID_ARGUMENT;
        }
        slot->length = lengths[index];
        slot->offset = 0u;
        slot->odometry_serial = 0u;
        slot->odometry_echo_open = 0u;
        slot->ext_id = ext_id;
        memcpy(slot->data, commands[index], lengths[index]);
        g_tx_head = (uint16_t)((g_tx_head + 1u) % MOTOR_CAN_TX_QUEUE_DEPTH);
        ++g_tx_count;
        ++g_diag.tx_commands_queued;
    }
    if (g_tx_count > g_diag.tx_queue_peak)
    {
        g_diag.tx_queue_peak = g_tx_count;
    }
    MotorCAN_Unlock(primask);
    return MOTOR_CAN_OK;
}

static MotorCAN_Result_t MotorCAN_QueueBatch(
    uint8_t commands[][MOTOR_COMMAND_MAX_BYTES],
    const uint8_t *lengths, uint8_t count)
{
    return MotorCAN_QueueBatchOnIds(commands, lengths, NULL, count);
}

static MotorCAN_Result_t MotorCAN_QueueSimpleGroup(
    const uint8_t *addresses, uint8_t count, uint8_t function,
    bool has_parameter, uint8_t parameter)
{
    uint8_t commands[4][MOTOR_COMMAND_MAX_BYTES] = {{0u}};
    uint8_t lengths[4] = {0u};
    uint8_t index;

    if ((addresses == NULL) || (count == 0u) || (count > 4u))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }
    for (index = 0u; index < count; ++index)
    {
        if (!MotorCAN_AddressValid(addresses[index]))
        {
            return MOTOR_CAN_INVALID_ARGUMENT;
        }
        if (has_parameter)
        {
            MotorCAN_BuildSimpleParam(commands[index], &lengths[index],
                                      addresses[index], function, parameter);
        }
        else
        {
            MotorCAN_BuildSimple(commands[index], &lengths[index],
                                 addresses[index], function);
        }
    }
    return MotorCAN_QueueBatch(commands, lengths, count);
}

static void MotorCAN_DrainRxQueue(void)
{
    /* An IRQ may refill the ring during callbacks. Bound this control turn
     * to one ring's usable capacity; leave remaining frames in FIFO order. */
    unsigned budget = MOTOR_RX_QUEUE_DEPTH - 1u;
    while (budget-- && g_rx_tail != g_rx_head)
    {
        MotorRxItem_t *item = &g_rx_queue[g_rx_tail];
        uint8_t length = item->header.DLC;
        if (length > 8u)
        {
            length = 8u;
        }
        g_last_rx.ext_id = item->header.ExtId;
        g_last_rx.dlc = length;
        memcpy(g_last_rx.data, item->data, length);
        if (length < 8u)
        {
            memset(&g_last_rx.data[length], 0, (uint32_t)(8u - length));
        }
        g_last_rx.received_ms = item->received_ms;
        VehicleApp_CanRx(g_last_rx.ext_id, g_last_rx.data, length, item->received_us);
        g_last_rx_valid = 1u;
        {
            uint8_t next = (uint8_t)((g_app_rx_head + 1u) %
                                     MOTOR_CAN_APP_RX_QUEUE_DEPTH);
            if (next == g_app_rx_tail)
            {
                ++g_diag.rx_dropped;
            }
            else
            {
                g_app_rx_queue[g_app_rx_head] = g_last_rx;
                g_app_rx_head = next;
            }
        }
        g_rx_tail = (uint8_t)((g_rx_tail + 1u) % MOTOR_RX_QUEUE_DEPTH);
    }
}

static uint32_t MotorCAN_Notifications(void)
{
    return CAN_IT_TX_MAILBOX_EMPTY | CAN_IT_RX_FIFO0_MSG_PENDING |
           CAN_IT_RX_FIFO0_FULL | CAN_IT_RX_FIFO0_OVERRUN |
           CAN_IT_ERROR_WARNING | CAN_IT_ERROR_PASSIVE |
           CAN_IT_BUSOFF | CAN_IT_LAST_ERROR_CODE | CAN_IT_ERROR;
}

static void MotorCAN_TryRecovery(void)
{
    uint32_t now;
    if ((g_recovery_requested == 0u) || (g_can == NULL))
    {
        return;
    }
    if ((g_can->Instance->ESR & CAN_ESR_BOFF) == 0u)
    {
        uint32_t key=MotorCAN_Lock();
        /* ABOM只恢复总线状态，不证明软件已收到TX完成回调。
         * 有待发硬件邮箱时先请求中止并等待后续tick，绝不直接清busy或重放旧运动。 */
        if(HAL_CAN_GetTxMailboxesFreeLevel(g_can)!=3u) {
            now=HAL_GetTick();
            if(!g_recovery_abort_requested||(uint32_t)(now-g_recovery_started_ms)>=MOTOR_RECOVERY_RETRY_MS) {
                /* 记录“尝试过”而非“成功”：HAL_ERROR也必须消耗100ms退避窗。 */
                if(HAL_CAN_AbortTxRequest(g_can,CAN_TX_MAILBOX0|CAN_TX_MAILBOX1|CAN_TX_MAILBOX2)!=HAL_OK) {
                    ++g_diag.tx_hal_errors;g_diag.last_hal_error=HAL_CAN_GetError(g_can);
                }
                g_recovery_abort_requested=1u;
                g_recovery_started_ms=now;
            }
            MotorCAN_Unlock(key);return;
        }
        /* 三邮箱均空后清掉旧IRQ状态，再释放软件所有权；迟到完成不作用于新帧。 */
        __HAL_CAN_CLEAR_FLAG(g_can,CAN_FLAG_RQCP0);
        __HAL_CAN_CLEAR_FLAG(g_can,CAN_FLAG_RQCP1);
        __HAL_CAN_CLEAR_FLAG(g_can,CAN_FLAG_RQCP2);
        g_tx_frame_in_flight=g_tx_finishes_command=g_tx_echo_clear=g_tx_safety_clear=0u;
        g_command_complete_us=VehicleTime_NowUs();g_command_gap_valid=1u;
        /* 故障期间的完整/部分旧动作都失效；随后只排新失能帧与回响收尾。 */
        {
            uint16_t i;
            for(i=0;i<g_tx_count;i++) {
                MotorTxCommand_t *x=&g_tx_queue[(g_tx_tail+i)%MOTOR_CAN_TX_QUEUE_DEPTH];
                if(x->odometry_serial)Odometry_CanCancelled(x->data[1],x->odometry_serial,VehicleTime_NowUs());
            }
        }
        g_tx_head=g_tx_tail=g_tx_count=0u;
        (void)HAL_CAN_ResetError(g_can);
        g_recovery_requested=g_recovery_abort_requested=0u;
        MotorCAN_Unlock(key);return;
    }

    now = HAL_GetTick();
    if ((uint32_t)(now - g_recovery_started_ms) < MOTOR_RECOVERY_RETRY_MS)
    {
        return;
    }
    g_recovery_started_ms = now;
    if ((HAL_CAN_Stop(g_can) == HAL_OK) && (HAL_CAN_Start(g_can) == HAL_OK))
    {
        (void)HAL_CAN_ActivateNotification(g_can, MotorCAN_Notifications());
        /* Stop/Start返回不等于邮箱已空；下一轮仍走上方硬件空闲确认。 */
        g_recovery_abort_requested=0u;
        ++g_diag.restart_count;
    }
}

static void MotorCAN_TryTransmit(void)
{
    CAN_TxHeaderTypeDef header = {0};
    MotorTxCommand_t command;
    uint32_t odom_serial=0;uint8_t odom_address=0;uint64_t odom_stamp=0;
    uint8_t remaining;
    uint8_t chunk;
    uint8_t payload[8] = {0u};
    uint32_t mailbox;
    uint32_t primask;
    uint8_t old_echo_restore;

    /* 提交、忙标记和队列进度属于一个短临界区；完成IRQ只能看见完整状态。
     * HAL仅检查状态并写邮箱，不在这里等待总线。保留调用者原PRIMASK。 */
    primask = MotorCAN_Lock();
    if ((g_can == NULL) || (g_tx_count == 0u) ||
        (g_tx_frame_in_flight != 0u) || (g_recovery_requested != 0u) ||
        ((g_can->Instance->ESR & CAN_ESR_BOFF) != 0u) ||
        (HAL_CAN_GetTxMailboxesFreeLevel(g_can) == 0u))
    {
        MotorCAN_Unlock(primask);
        return;
    }
    command = g_tx_queue[g_tx_tail];
    if(command.offset==0u&&command.length==5u&&command.data[0]==MOTOR_FRAME_HEAD&&
       command.data[2]>=0x20u&&command.data[2]<=0x32u&&g_read_guard_valid&&
       VehicleTime_NowUs()-g_read_complete_us<6000u){MotorCAN_Unlock(primask);return;}
    if (command.offset == 0u && g_command_gap_valid &&
        VehicleTime_NowUs() - g_command_complete_us < 2000u)
    {
        MotorCAN_Unlock(primask);
        return;
    }
    remaining = (uint8_t)(command.length - command.offset);
    header.ExtId = command.ext_id;
    header.IDE = CAN_ID_EXT;
    header.RTR = CAN_RTR_DATA;
    header.TransmitGlobalTime = DISABLE;
    if (remaining > 0u)
    {
        chunk = (remaining > 8u) ? 8u : remaining;
        memcpy(payload, &command.data[command.offset], chunk);
        header.DLC = chunk;
        old_echo_restore = g_odometry_echo_restore;
        g_tx_echo_clear = 0u;
        if (command.offset == 0u && command.length == 6u &&
            command.data[2] == MOTOR_FCT_SET_CMD_ECHO && command.data[1] >= 1u && command.data[1] <= 4u)
        {
            uint8_t bit = (uint8_t)(1u << (command.data[1]-1u));
            if (command.odometry_echo_open) g_odometry_echo_restore |= bit;
            else g_tx_echo_clear = bit; /* 显式模式策略也可接管该电机的回响状态。 */
        }
        g_tx_safety_clear = 0u;
        if (command.length==6u && command.offset==0u && command.data[0]==MOTOR_FRAME_HEAD &&
            command.data[2]==MOTOR_FCT_MOTOR_ENABLE && command.data[3]==1u && command.data[1]>=1u && command.data[1]<=4u)
            g_tx_safety_clear=(uint8_t)((1u<<(command.data[1]-1u))&g_safety_disable_needed);
        g_tx_long_read=(uint8_t)(command.offset==0u&&command.length==5u&&
          command.data[0]==MOTOR_FRAME_HEAD&&MotorCAN_LongRead(command.data[2]));
        g_tx_finishes_command = (uint8_t)(chunk == remaining);
        g_tx_frame_in_flight = 1u;
        if (HAL_CAN_AddTxMessage(g_can, &header, payload, &mailbox) != HAL_OK)
        {
            g_tx_frame_in_flight = 0u;
            g_tx_safety_clear = 0u;
            g_odometry_echo_restore = old_echo_restore;
            g_tx_echo_clear = 0u;
            g_tx_finishes_command = 0u;
            ++g_diag.tx_hal_errors;
            g_diag.last_hal_error = HAL_CAN_GetError(g_can);
            MotorCAN_Unlock(primask);
            return;
        }
        if(command.odometry_serial&&command.offset==0u){odom_serial=command.odometry_serial;odom_address=command.data[1];odom_stamp=VehicleTime_NowUs();}
        ++g_diag.tx_frames_submitted;
        command.offset = (uint8_t)(command.offset + chunk);
        g_tx_queue[g_tx_tail].offset = command.offset;
        if (command.offset >= command.length)
        {
            g_tx_tail = (uint16_t)((g_tx_tail + 1u) % MOTOR_CAN_TX_QUEUE_DEPTH);
            --g_tx_count;
        }
    }
    MotorCAN_Unlock(primask);
    if(odom_serial)Odometry_CanTx(odom_address,odom_serial,odom_stamp);
}

MotorCAN_Result_t MotorCAN_Init(CAN_HandleTypeDef *hcan)
{
    CAN_FilterTypeDef filter = {0};
    if (hcan == NULL)
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }

    memset(&g_diag, 0, sizeof(g_diag));
    g_tx_head = 0u;
    g_tx_tail = 0u;
    g_tx_count = 0u;
    g_rx_head = 0u;
    g_odometry_may_be_queued = 0u;
    g_rx_tail = 0u;
    g_app_rx_head = 0u;
    g_app_rx_tail = 0u;
    g_last_rx_valid = 0u;
    g_recovery_requested = g_recovery_abort_requested = 0u;
    g_safety_stop_pending = 0u;
    g_safety_disable_needed = g_tx_safety_clear = 0u;
    g_tx_frame_in_flight = 0u;
    g_tx_finishes_command = g_command_gap_valid = 0u;
    g_command_complete_us = 0u;g_tx_long_read=g_read_guard_valid=0u;g_read_complete_us=0u;
    g_odometry_echo_restore = g_tx_echo_clear = 0u;
    g_can = hcan;

    filter.FilterBank = 0u;
    filter.FilterMode = CAN_FILTERMODE_IDMASK;
    filter.FilterScale = CAN_FILTERSCALE_32BIT;
    /* Commands are sent on 0x1000, but 0x6C configures the driver's reply
     * CAN ID and existing motors may use any 29-bit extended value.  Match
     * only the IDE bit so Ping can receive the factory/current reply ID. */
    filter.FilterIdHigh = 0x0000u;
    filter.FilterMaskIdHigh = 0x0000u;
    filter.FilterIdLow = CAN_ID_EXT;
    filter.FilterMaskIdLow = CAN_ID_EXT;
    filter.FilterFIFOAssignment = CAN_RX_FIFO0;
    filter.FilterActivation = ENABLE;
    filter.SlaveStartFilterBank = 14u;

    if (HAL_CAN_ConfigFilter(g_can, &filter) != HAL_OK)
    {
        ++g_diag.tx_hal_errors;
        return MOTOR_CAN_HAL_ERROR;
    }
    if (HAL_CAN_Start(g_can) != HAL_OK)
    {
        ++g_diag.tx_hal_errors;
        return MOTOR_CAN_HAL_ERROR;
    }
    if (HAL_CAN_ActivateNotification(g_can, MotorCAN_Notifications()) != HAL_OK)
    {
        (void)HAL_CAN_Stop(g_can);
        ++g_diag.tx_hal_errors;
        return MOTOR_CAN_HAL_ERROR;
    }

    g_diag.initialized = 1u;
    g_diag.listening = 1u;
    return MOTOR_CAN_OK;
}

void MotorCAN_Process(void)
{
    MotorCAN_DrainRxQueue();
    MotorCAN_TryRecovery();
    if ((g_safety_stop_pending != 0u) && (g_recovery_requested == 0u))
    {
        if (MotorCAN_DisableNow(g_safety_stop_addresses, 4u, true) == MOTOR_CAN_OK)
        {
            g_safety_stop_pending = 0u;
            ++g_diag.safety_stop_count;
        }
    }
    /* 空闲时补发被STOP清队列/中止丢掉的关闭操作，不插到停车指令前面。 */
    {
    uint32_t key=MotorCAN_Lock();
    if (!g_tx_count && !g_tx_frame_in_flight && g_odometry_echo_restore)
    {
        uint8_t address;
        for (address=1u; address<=4u; address++)
            if (g_odometry_echo_restore & (1u << (address-1u)))
            { (void)MotorCAN_SetCommandEcho(&address,1u,false); break; }
    }
    MotorCAN_Unlock(key);
    }
    MotorCAN_TryTransmit();
}

MotorCAN_Result_t MotorCAN_QueueSpeed(uint8_t address, uint8_t direction,
                                      uint8_t acceleration, float rpm)
{
    MotorCAN_SpeedTarget_t target;
    target.address = address;
    target.direction = direction;
    target.acceleration = acceleration;
    target.rpm = rpm;
    return MotorCAN_QueueSpeedTargets(&target, 1u);
}

MotorCAN_Result_t MotorCAN_QueueSpeedTargets(const MotorCAN_SpeedTarget_t *targets,
                                             uint8_t count)
{
    uint8_t commands[4][MOTOR_COMMAND_MAX_BYTES] = {{0u}};
    uint8_t lengths[4] = {0u};
    uint8_t index;
    if ((targets == NULL) || (count == 0u) || (count > 4u))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }
    for (index = 0u; index < count; ++index)
    {
        if (!MotorCAN_BuildSpeed(commands[index], &lengths[index], &targets[index]))
        {
            return MOTOR_CAN_INVALID_ARGUMENT;
        }
    }
    return MotorCAN_QueueBatch(commands, lengths, count);
}

/* 按键首帧一次保留12槽：清旧速度 -> 使能 -> 新目标；不等待四次串行回响。
 * 只负责原子入队，不表示驱动器已接受或车轮已转动。 */
MotorCAN_Result_t MotorCAN_StartSpeedTargets(const MotorCAN_SpeedTarget_t *targets, uint8_t count)
{
    uint8_t commands[12][MOTOR_COMMAND_MAX_BYTES] = {{0u}}, lengths[12] = {0u}, i;
    if (!targets || !count || count > 4u) return MOTOR_CAN_INVALID_ARGUMENT;
    for (i = 0; i < count; ++i)
    {
        MotorCAN_SpeedTarget_t zero = targets[i];
        zero.rpm = 0; zero.acceleration = 0;
        if (!MotorCAN_BuildSpeed(commands[i], &lengths[i], &zero) ||
            !MotorCAN_BuildSpeed(commands[2u*count+i], &lengths[2u*count+i], &targets[i]))
            return MOTOR_CAN_INVALID_ARGUMENT;
        MotorCAN_BuildSimpleParam(commands[count+i], &lengths[count+i], targets[i].address, MOTOR_FCT_MOTOR_ENABLE, 0u);
    }
    return MotorCAN_QueueBatch(commands, lengths, (uint8_t)(3u*count));
}

MotorCAN_Result_t MotorCAN_QueueRelativePosition(uint8_t address,
                                                 uint8_t direction,
                                                 uint8_t acceleration,
                                                 uint16_t rpm,
                                                 uint32_t pulses)
{
    MotorCAN_PositionTarget_t target;
    target.address = address;
    target.direction = direction;
    target.acceleration = acceleration;
    target.rpm = rpm;
    target.pulses = pulses;
    return MotorCAN_QueueRelativePositions(&target, 1u);
}

MotorCAN_Result_t MotorCAN_QueueRelativePositions(const MotorCAN_PositionTarget_t *targets,
                                                  uint8_t count)
{
    uint8_t commands[4][MOTOR_COMMAND_MAX_BYTES] = {{0u}};
    uint8_t lengths[4] = {0u};
    uint8_t index;
    if ((targets == NULL) || (count == 0u) || (count > 4u))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }
    for (index = 0u; index < count; ++index)
    {
        if (!MotorCAN_BuildRelativePosition(commands[index], &lengths[index], &targets[index]))
        {
            return MOTOR_CAN_INVALID_ARGUMENT;
        }
    }
    return MotorCAN_QueueBatch(commands, lengths, count);
}

MotorCAN_Result_t MotorCAN_SetCommandEcho(const uint8_t *addresses,
                                          uint8_t count, bool enabled)
{
    return MotorCAN_QueueSimpleGroup(addresses, count, MOTOR_FCT_SET_CMD_ECHO,
                                     true, enabled ? 0u : 1u);
}

MotorCAN_Result_t MotorCAN_EnableMotors(const uint8_t *addresses,
                                        uint8_t count, bool enabled)
{
    return MotorCAN_QueueSimpleGroup(addresses, count, MOTOR_FCT_MOTOR_ENABLE,
                                     true, enabled ? 0u : 1u);
}

MotorCAN_Result_t MotorCAN_ClearStates(const uint8_t *addresses, uint8_t count)
{
    return MotorCAN_QueueSimpleGroup(addresses, count, MOTOR_FCT_CLEAR_STATE,
                                     false, 0u);
}

static MotorCAN_Result_t MotorCAN_QueueHalt(const uint8_t *addresses,
                                   uint8_t count, bool prioritize, bool disable)
{
    uint8_t commands[4][MOTOR_COMMAND_MAX_BYTES] = {{0u}};
    uint8_t lengths[4] = {0u};
    MotorTxCommand_t partial;
    bool keep_partial = false;
    uint32_t primask;
    uint8_t index;

    if ((addresses == NULL) || (count == 0u) || (count > 4u))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }
    for (index = 0u; index < count; ++index)
    {
        if (!MotorCAN_AddressValid(addresses[index]))
        {
            return MOTOR_CAN_INVALID_ARGUMENT;
        }
        if (disable)
            MotorCAN_BuildSimpleParam(commands[index], &lengths[index], addresses[index], MOTOR_FCT_MOTOR_ENABLE, 1u);
        else
            MotorCAN_BuildSimple(commands[index], &lengths[index], addresses[index], MOTOR_FCT_STOP_NOW);
    }
    if (!prioritize)
    {
        return MotorCAN_QueueBatch(commands, lengths, count);
    }
    if ((g_can == NULL) || (g_diag.initialized == 0u))
    {
        return MOTOR_CAN_NOT_INITIALIZED;
    }

    primask = MotorCAN_Lock();
    if (disable) {
        /* 新优先失能批次须重新等对应轮完成；旧在途回调不替新批次确认。 */
        g_tx_safety_clear=0u;
        for(index=0u;index<count;index++)
            if(addresses[index]>=1u&&addresses[index]<=4u)g_safety_disable_needed|=(uint8_t)(1u<<(addresses[index]-1u));
    }
    if ((g_tx_count > 0u) && (g_tx_queue[g_tx_tail].offset > 0u) &&
        (g_tx_queue[g_tx_tail].offset < g_tx_queue[g_tx_tail].length))
    {
        partial = g_tx_queue[g_tx_tail];
        keep_partial = true;
    }
    {
        uint16_t i;
        for(i=0;i<g_tx_count;i++){MotorTxCommand_t *x=&g_tx_queue[(g_tx_tail+i)%MOTOR_CAN_TX_QUEUE_DEPTH];
            if(!x->offset&&x->odometry_serial)Odometry_CanCancelled(x->data[1],x->odometry_serial,VehicleTime_NowUs());}
    }
    g_tx_head = 0u;
    g_tx_tail = 0u;
    g_tx_count = 0u;
    if (keep_partial)
    {
        g_tx_queue[0] = partial;
        g_tx_head = 1u;
        g_tx_count = 1u;
    }
    for (index = 0u; index < count; ++index)
    {
        MotorTxCommand_t *slot = &g_tx_queue[g_tx_head];
        slot->length = lengths[index];
        slot->offset = 0u;
        slot->odometry_serial = 0u;
        slot->odometry_echo_open = 0u;
        slot->ext_id = MOTOR_CAN_EXT_ID;
        memcpy(slot->data, commands[index], lengths[index]);
        g_tx_head = (uint16_t)((g_tx_head + 1u) % MOTOR_CAN_TX_QUEUE_DEPTH);
        ++g_tx_count;
        ++g_diag.tx_commands_queued;
    }
    /* STOP优先清旧动作，但已经临时打开的回响必须在停车帧之后关闭。 */
    for (index=1u; index<=4u; index++)
    {
        if (g_odometry_echo_restore & (1u << (index-1u)))
        {
            MotorTxCommand_t *slot=&g_tx_queue[g_tx_head];
            memset(slot,0,sizeof(*slot));slot->ext_id=MOTOR_CAN_EXT_ID;
            MotorCAN_BuildSimpleParam(slot->data,&slot->length,index,0x6F,1u);
            g_tx_head=(uint16_t)((g_tx_head+1u)%MOTOR_CAN_TX_QUEUE_DEPTH);
            ++g_tx_count;++g_diag.tx_commands_queued;
        }
    }
    if (g_tx_count > g_diag.tx_queue_peak)
    {
        g_diag.tx_queue_peak = g_tx_count;
    }
    MotorCAN_Unlock(primask);
    return MOTOR_CAN_OK;
}

/* 日常驾驶松手/断连/超时采用FA失能，不依赖部分FW13.10拒绝的FC。
 * 失能是撤销驱动力，不等于机械刹车；原始FC接口仍留给显式调试。 */
MotorCAN_Result_t MotorCAN_DisableNow(const uint8_t *addresses, uint8_t count, bool prioritize)
{
    return MotorCAN_QueueHalt(addresses, count, prioritize, true);
}
MotorCAN_Result_t MotorCAN_StopNow(const uint8_t *addresses, uint8_t count, bool prioritize)
{
    return MotorCAN_QueueHalt(addresses, count, prioritize, false);
}

static MotorCAN_Result_t MotorCAN_QueueMeasurement(uint8_t address,uint8_t function,uint32_t serial);
MotorCAN_Result_t MotorCAN_QueueRawCommand(const uint8_t *command,
                                           uint8_t length)
{
    /* NORMAL probe and odometry share echo state. Keep open/read/close atomic;
     * a 60ms UI probe phase must not depend on echo surviving another poll. */
    if(command&&length==5u&&command[0]==MOTOR_FRAME_HEAD&&command[1]>=1u&&command[1]<=4u&&
       command[2]==0x20u&&command[3]==MotorCAN_Checksum(command,3u)&&command[4]==MOTOR_FRAME_TAIL&&
       VehicleApp_Mode()!=APP_MAINTENANCE)
        return MotorCAN_QueueMeasurement(command[1],0x20u,0);
    return MotorCAN_QueueRawCommandOnId(command, length, MOTOR_CAN_EXT_ID);
}

MotorCAN_Result_t MotorCAN_QueueRawCommandOnId(const uint8_t *command,
                                               uint8_t length,
                                               uint32_t ext_id)
{
    uint8_t commands[1][MOTOR_COMMAND_MAX_BYTES] = {{0u}};
    uint8_t lengths[1];
    uint32_t ext_ids[1];

    if ((command == NULL) || (length < 5u) ||
        (length > MOTOR_COMMAND_MAX_BYTES) ||
        (command[0] != MOTOR_FRAME_HEAD) ||
        (command[length - 1u] != MOTOR_FRAME_TAIL) ||
        !MotorCAN_ExtIdValid(ext_id) ||
        !MotorCAN_AddressValid(command[1]) ||
        (command[length - 2u] != MotorCAN_Checksum(command,
                                                   (uint8_t)(length - 2u))))
    {
        return MOTOR_CAN_INVALID_ARGUMENT;
    }

    memcpy(commands[0], command, length);
    lengths[0] = length;
    ext_ids[0] = ext_id;
    return MotorCAN_QueueBatchOnIds(commands, lengths, ext_ids, 1u);
}

uint16_t MotorCAN_GetQueueFree(void)
{
    uint16_t free_slots;
    uint32_t primask = MotorCAN_Lock();
    free_slots = (uint16_t)(MOTOR_CAN_TX_QUEUE_DEPTH - g_tx_count);
    MotorCAN_Unlock(primask);
    return free_slots;
}

bool MotorCAN_GetLastRxFrame(MotorCAN_RxFrame_t *frame)
{
    uint32_t primask;
    if ((frame == NULL) || (g_last_rx_valid == 0u))
    {
        return false;
    }
    primask = MotorCAN_Lock();
    *frame = g_last_rx;
    MotorCAN_Unlock(primask);
    return true;
}

bool MotorCAN_PopRxFrame(MotorCAN_RxFrame_t *frame)
{
    uint32_t primask;
    if (frame == NULL)
    {
        return false;
    }
    primask = MotorCAN_Lock();
    while (g_app_rx_tail != g_app_rx_head)
    {
        *frame = g_app_rx_queue[g_app_rx_tail];
        g_app_rx_tail = (uint8_t)((g_app_rx_tail + 1u) % MOTOR_CAN_APP_RX_QUEUE_DEPTH);
        if ((uint32_t)(HAL_GetTick() - frame->received_ms) <= 250u)
        {
            MotorCAN_Unlock(primask);
            return true;
        }
        ++g_diag.rx_dropped; /* 过期副本不冒充本次查询回复。 */
    }
    MotorCAN_Unlock(primask);
    return false;
}

void MotorCAN_GetDiagnostics(MotorCAN_Diagnostics_t *diagnostics)
{
    uint32_t primask;
    if (diagnostics == NULL)
    {
        return;
    }
    primask = MotorCAN_Lock();
    *diagnostics = g_diag;
    diagnostics->tx_queue_used = g_tx_count;
    if (g_can != NULL)
    {
        diagnostics->listening =
            (HAL_CAN_GetState(g_can) == HAL_CAN_STATE_LISTENING) ? 1u : 0u;
    }
    MotorCAN_Unlock(primask);
}

bool MotorCAN_RecoveryReady(void) {
    uint32_t key=MotorCAN_Lock();
    /* LISTENING不等于已恢复；FA失能须得到本地TX完成，不将CAN ACK当作驱动执行回读。 */
    bool ready=g_can!=NULL&&g_diag.initialized&&HAL_CAN_GetState(g_can)==HAL_CAN_STATE_LISTENING&&
        !(g_can->Instance->ESR&CAN_ESR_BOFF)&&!g_recovery_requested&&!g_safety_stop_pending&&
        !g_safety_disable_needed&&!g_tx_safety_clear;
    MotorCAN_Unlock(key);return ready;
}

static void MotorCAN_TxComplete(CAN_HandleTypeDef *hcan)
{
    if (hcan == g_can)
    {
        if(g_tx_frame_in_flight&&!g_recovery_requested&&!(hcan->Instance->ESR&CAN_ESR_BOFF))
            g_safety_disable_needed&=(uint8_t)~g_tx_safety_clear;
        g_tx_safety_clear=0u;
        if(g_tx_frame_in_flight&&g_tx_long_read){g_read_complete_us=VehicleTime_NowUs();g_read_guard_valid=1u;}
        g_tx_long_read=0u;
        if (g_tx_finishes_command)
        {
            g_command_complete_us = VehicleTime_NowUs();
            g_command_gap_valid = 1u;
        }
        g_odometry_echo_restore &= (uint8_t)~g_tx_echo_clear;
        g_tx_echo_clear = 0u;
        g_tx_finishes_command = 0u;
        g_tx_frame_in_flight = 0u;
        ++g_diag.tx_frames_completed;
    }
}

void HAL_CAN_TxMailbox0CompleteCallback(CAN_HandleTypeDef *hcan)
{
    MotorCAN_TxComplete(hcan);
}

void HAL_CAN_TxMailbox1CompleteCallback(CAN_HandleTypeDef *hcan)
{
    MotorCAN_TxComplete(hcan);
}

void HAL_CAN_TxMailbox2CompleteCallback(CAN_HandleTypeDef *hcan)
{
    MotorCAN_TxComplete(hcan);
}

void HAL_CAN_TxMailbox0AbortCallback(CAN_HandleTypeDef *hcan)
{
    if (hcan == g_can)
    {
        /* 中止不是完成：重排四轮失能，恢复锁保持到新一批成功发送完成。 */
        if(g_tx_safety_clear)g_safety_stop_pending=1u;
        g_tx_safety_clear=0u;
        g_tx_echo_clear = 0u;
        g_tx_finishes_command = 0u;
        g_tx_frame_in_flight = 0u;
        ++g_diag.tx_abort_count;
    }
}

void HAL_CAN_TxMailbox1AbortCallback(CAN_HandleTypeDef *hcan)
{
    HAL_CAN_TxMailbox0AbortCallback(hcan);
}

void HAL_CAN_TxMailbox2AbortCallback(CAN_HandleTypeDef *hcan)
{
    HAL_CAN_TxMailbox0AbortCallback(hcan);
}

void HAL_CAN_RxFifo0MsgPendingCallback(CAN_HandleTypeDef *hcan)
{
    CAN_RxHeaderTypeDef header;
    uint8_t data[8];
    if (hcan != g_can)
    {
        return;
    }

    while (HAL_CAN_GetRxFifoFillLevel(hcan, CAN_RX_FIFO0) > 0u)
    {
        uint8_t next;
        if (HAL_CAN_GetRxMessage(hcan, CAN_RX_FIFO0, &header, data) != HAL_OK)
        {
            ++g_diag.rx_dropped;
            break;
        }
        if (header.IDE != CAN_ID_EXT)
        {
            continue;
        }
        ++g_diag.rx_frames;
        next = (uint8_t)((g_rx_head + 1u) % MOTOR_RX_QUEUE_DEPTH);
        if (next == g_rx_tail)
        {
            ++g_diag.rx_dropped;
            continue;
        }
        g_rx_queue[g_rx_head].header = header;
        memcpy(g_rx_queue[g_rx_head].data, data, sizeof(data));
        g_rx_queue[g_rx_head].received_ms = HAL_GetTick();
        g_rx_queue[g_rx_head].received_us = VehicleTime_NowUs();
        g_rx_head = next;
    }
}

void HAL_CAN_RxFifo0FullCallback(CAN_HandleTypeDef *hcan)
{
    if (hcan == g_can)
    {
        ++g_diag.rx_fifo_full;
    }
}

void HAL_CAN_ErrorCallback(CAN_HandleTypeDef *hcan)
{
    uint32_t error;
    if (hcan != g_can)
    {
        return;
    }
    error = HAL_CAN_GetError(hcan);
    g_diag.last_hal_error = error;
    ++g_diag.error_interrupts;
    if ((error & HAL_CAN_ERROR_RX_FOV0) != 0u)
    {
        ++g_diag.rx_fifo_overrun;
    }
    if ((error & HAL_CAN_ERROR_BOF) != 0u)
    {
        ++g_diag.bus_off_count;
        if (g_recovery_requested == 0u)
        {
            g_recovery_started_ms = HAL_GetTick();
        }
        g_recovery_requested = 1u;
        g_safety_stop_pending = 1u;
        g_safety_disable_needed=0x0Fu;g_tx_safety_clear=0u;
    }
}

/* 手册4.3.35的0x6F会关闭应答，不能假定0x29读取仍会回包。
 * NORMAL一次原子保留三槽：开回响 -> 读实测RPM -> 关回响。
 * 只给RPM读取打serial，40ms窗口仍从读取实际入邮箱起算；不等待运动ACK。
 * DEBUG保持既有回响策略，模式读取与整批入队在同一短临界区内。 */
static MotorCAN_Result_t MotorCAN_QueueMeasurement(uint8_t address,uint8_t function,uint32_t serial) {
 uint8_t commands[3][MOTOR_COMMAND_MAX_BYTES]={{0}},lengths[3]={0};
 uint8_t quiet,index,count;uint16_t first;uint32_t key;MotorCAN_Result_t rc;
 if(address<1||address>4||(function==0x29u&&!serial))return MOTOR_CAN_INVALID_ARGUMENT;
 key=MotorCAN_Lock();quiet=(uint8_t)(VehicleApp_Mode()!=APP_DEBUG);
 if(VehicleApp_Mode()==APP_MAINTENANCE){MotorCAN_Unlock(key);return MOTOR_CAN_INVALID_ARGUMENT;}
 /* 模式变量先变DEBUG，不能据此假定6F策略已排入FIFO。
  * 在同一临界区暂缓，不建pending、不改变回响；策略入队后裸读排在它后面。 */
 if(!quiet&&!VehicleApp_OdometryEchoReady()){MotorCAN_Unlock(key);return MOTOR_CAN_BUSY;}
 index=quiet?1u:0u;count=quiet?3u:1u;first=g_tx_head;
 if(quiet){MotorCAN_BuildSimpleParam(commands[0],&lengths[0],address,0x6F,0);
           MotorCAN_BuildSimpleParam(commands[2],&lengths[2],address,0x6F,1);}
 MotorCAN_BuildSimple(commands[index],&lengths[index],address,function);
 rc=MotorCAN_QueueBatch(commands,lengths,count);
 if(rc==MOTOR_CAN_OK){
  g_tx_queue[(first+index)%MOTOR_CAN_TX_QUEUE_DEPTH].odometry_serial=serial;
  if(serial)g_odometry_may_be_queued=1;
  if(quiet)g_tx_queue[first].odometry_echo_open=1u;
 }
 MotorCAN_Unlock(key);return rc;
}
MotorCAN_Result_t MotorCAN_QueueOdometry(uint8_t address,uint32_t serial) {
 return MotorCAN_QueueMeasurement(address,0x29u,serial);
}
void MotorCAN_CancelOdometry(void) {
 uint32_t key=MotorCAN_Lock();uint16_t used=g_tx_count,i,kept=0;
 if(!g_odometry_may_be_queued){MotorCAN_Unlock(key);return;}
 g_odometry_may_be_queued=0;
 for(i=0;i<used;i++){uint16_t src=(uint16_t)((g_tx_tail+i)%MOTOR_CAN_TX_QUEUE_DEPTH);
  if(g_tx_queue[src].odometry_serial&&g_tx_queue[src].offset==0){
   Odometry_CanCancelled(g_tx_queue[src].data[1],g_tx_queue[src].odometry_serial,VehicleTime_NowUs());continue;}
  if(g_tx_queue[src].odometry_serial)g_odometry_may_be_queued=1;
  if(i!=kept)g_tx_queue[(g_tx_tail+kept)%MOTOR_CAN_TX_QUEUE_DEPTH]=g_tx_queue[src];kept++;}
 g_tx_count=kept;g_tx_head=(uint16_t)((g_tx_tail+kept)%MOTOR_CAN_TX_QUEUE_DEPTH);MotorCAN_Unlock(key);
}
