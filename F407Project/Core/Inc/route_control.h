#ifndef ROUTE_CONTROL_H
#define ROUTE_CONTROL_H
#include <stdint.h>
#define ROUTE_POINTS 16
/* No HAL/RTOS/network calls. A task-context owner supplies fresh measured pose. */
typedef struct {float x,y,yaw;uint64_t stamp,epoch;uint8_t valid;} RoutePose;
typedef struct {
 float points[ROUTE_POINTS][2],speed,origin_x,origin_y,origin_yaw,distance_error,heading_error;
 uint32_t duration_ms,started_ms,last_progress_ms;uint64_t epoch,last_stamp;
 uint8_t count,index,state,reason,dirs[4];
} RouteControl;
enum {ROUTE_IDLE=0,ROUTE_RUNNING=1,ROUTE_DONE=2,ROUTE_ABORTED=3};
enum {ROUTE_USER_STOP=1,ROUTE_SOURCE_LOSS=2,ROUTE_DEADLINE=3,ROUTE_AUTH_LOSS=4};
uint8_t Route_Configure(RouteControl *r,const uint8_t *p,uint16_t n);
uint8_t Route_Start(RouteControl *r,const RoutePose *pose,uint32_t now);
void Route_Stop(RouteControl *r,uint8_t reason);
void Route_Step(RouteControl *r,const RoutePose *pose,uint32_t now,uint8_t authorized,float *v,float *w);
#endif
