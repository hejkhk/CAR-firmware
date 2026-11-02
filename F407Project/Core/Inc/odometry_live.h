#ifndef ODOMETRY_LIVE_H
#define ODOMETRY_LIVE_H
#include "odometry_ekf.h"
#define ODOM_STARTUP_US 3000000u /* 必需的首个gyro/四轮观测最长等待3s。 */
enum { OL_WAIT=0, OL_RUNNING=1, OL_CAN_TIMEOUT=2, OL_GYRO_MISSING=3,
       OL_GAP=4, OL_QUEUE_LOSS=5, OL_SOURCE_RESET=6, OL_WHEEL_MISMATCH=7,
       OL_PAUSED=8, OL_UNCONFIGURED=9, OL_NUMERIC=10 };
typedef struct { uint64_t t; float a,b,c,variance,wheel[4],wheel_var[4]; uint8_t kind; } OdomEvent;
typedef struct {
 OdomEKF ekf; OdomSnapshot snapshot;
 float diameter,ratio,speeds[4]; int8_t signs[4];
 uint64_t wheel_t[4],quarantine[4],next_query,tx_us,deadline,gyro_boot,last_gyro;
 uint32_t serial,pending_serial,errors; uint64_t epoch,configured_us;
 OdomEvent events[32]; uint8_t count,configured,reason,mask,updated,node,pending,started,pending_node;
 uint8_t raw[8],used,fault_latched,mismatch_cycles; uint32_t rx_id;
 /* Rest qualification follows sorted source events, never current/future wheel cache. */
 uint64_t rest_since,rest_wheel_us,rest_gyro_us,distance_since,distance_mean_us;
 float distance_mean_x,distance_mean_y;
 uint32_t zero_updates;
 uint8_t rest_zero_wheels,rest_imu,rest_quiet,rest_confirmed,distance_angular_quiet;
} OdomLive;
uint8_t OdomLive_Configure(OdomLive *s,const uint8_t *p,uint16_t n,uint64_t now);
uint8_t OdomLive_Query(OdomLive *s,uint64_t now,uint32_t *serial);
void OdomLive_QueryQueued(OdomLive *s,uint8_t address,uint32_t serial,uint64_t now);
void OdomLive_Tx(OdomLive *s,uint8_t address,uint32_t serial,uint64_t now);
void OdomLive_Cancel(OdomLive *s,uint8_t address,uint32_t serial,uint64_t now);
void OdomLive_Rx(OdomLive *s,uint32_t id,const uint8_t *p,uint8_t n,uint64_t received);
void OdomLive_Inertial(OdomLive *s,uint64_t source,uint64_t boot,const float gyro[3],const float accel[3],uint64_t now,uint8_t rest);
void OdomLive_Gyro(OdomLive *s,uint64_t source,uint64_t boot,float gz,uint64_t now);
void OdomLive_GyroRest(OdomLive *s,uint64_t source,uint64_t boot,float gz,uint64_t now,uint8_t rest);
void OdomLive_Fault(OdomLive *s,uint8_t reason);
void OdomLive_Process(OdomLive *s,uint64_t now);
#endif
