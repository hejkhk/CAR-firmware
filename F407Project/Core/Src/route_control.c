#include "route_control.h"
#include <math.h>
#include <string.h>
static float scalar(const uint8_t *p){float v;memcpy(&v,p,4);return v;}
static float angle(float a){a=fmodf(a,6.28318530718f);if(a>3.14159265359f)a-=6.28318530718f;if(a< -3.14159265359f)a+=6.28318530718f;return a;}
static float limit(float x,float m){return x>m?m:(x< -m?-m:x);}
uint8_t Route_Configure(RouteControl *r,const uint8_t *p,uint16_t n){
 RouteControl a;float x=0,y=0,total=0;unsigned i;uint32_t duration;
 if(!r||!p||n<28||p[0]!=0x70||p[5]!=1||!p[6]||p[6]>ROUTE_POINTS||p[7]||n!=20+8*p[6]||r->state==ROUTE_RUNNING)return 0;
 memset(&a,0,sizeof(a));a.count=p[6];a.speed=scalar(p+8);memcpy(&duration,p+12,4);a.duration_ms=duration;
 if(!(a.speed>=.03f&&a.speed<=.15f)||duration<1000||duration>600000)return 0;
 for(i=0;i<4;i++){if(p[16+i]>1)return 0;a.dirs[i]=p[16+i];}
 for(i=0;i<a.count;i++){
  float xx=scalar(p+20+8*i),yy=scalar(p+24+8*i),dx=xx-x,dy=yy-y;
  if(!(xx>=-5&&xx<=5&&yy>=-5&&yy<=5))return 0;
  total+=sqrtf(dx*dx+dy*dy);a.points[i][0]=xx;a.points[i][1]=yy;x=xx;y=yy;
 }
 if(!(total>=.05f&&total<=20))return 0;*r=a;return 1;
}
uint8_t Route_Start(RouteControl *r,const RoutePose *p,uint32_t now){
 if(!r||!p||!p->valid||!p->stamp||!p->epoch||!r->count||r->state==ROUTE_RUNNING||
    !isfinite(p->x)||!isfinite(p->y)||!isfinite(p->yaw))return 0;
 r->origin_x=p->x;r->origin_y=p->y;r->origin_yaw=p->yaw;r->epoch=p->epoch;r->last_stamp=p->stamp;
 r->index=0;r->state=ROUTE_RUNNING;r->reason=0;r->started_ms=now;r->last_progress_ms=now;return 1;
}
void Route_Stop(RouteControl *r,uint8_t why){if(r&&r->state==ROUTE_RUNNING){r->state=ROUTE_ABORTED;r->reason=why;}}
void Route_Step(RouteControl *r,const RoutePose *p,uint32_t now,uint8_t authorized,float *v,float *w){
 float c,s,dx,dy,tx,ty,d,h;*v=*w=0;
 if(r->state!=ROUTE_RUNNING)return;
 if(!authorized){Route_Stop(r,ROUTE_AUTH_LOSS);return;}
 if((uint32_t)(now-r->started_ms)>=r->duration_ms){Route_Stop(r,ROUTE_DEADLINE);return;}
 if(!p||!p->valid||p->epoch!=r->epoch||p->stamp<r->last_stamp||!isfinite(p->x)||!isfinite(p->y)||!isfinite(p->yaw)){
  Route_Stop(r,ROUTE_SOURCE_LOSS);return;
 }
 if(p->stamp>r->last_stamp)r->last_progress_ms=now;
 if((uint32_t)(now-r->last_progress_ms)>250u){Route_Stop(r,ROUTE_SOURCE_LOSS);return;}
 r->last_stamp=p->stamp;c=cosf(r->origin_yaw);s=sinf(r->origin_yaw);
 {unsigned target=r->index<r->count?r->index:(unsigned)(r->count-1u);
  tx=r->origin_x+c*r->points[target][0]-s*r->points[target][1];
  ty=r->origin_y+s*r->points[target][0]+c*r->points[target][1];
 }
 dx=tx-p->x;dy=ty-p->y;d=sqrtf(dx*dx+dy*dy);r->distance_error=d;
 if(r->index==r->count){
  /* Turning can translate a skid-steer chassis. Recheck final position too,
     rather than declaring success from heading while drifting off the endpoint. */
  if(d>=.01f)r->index--;
  else{
   h=angle(r->origin_yaw-p->yaw);r->heading_error=h;
   if(fabsf(h)<.035f){r->state=ROUTE_DONE;return;}*w=limit(2*h,.6f);return;
  }
 }
 if(d<.01f){r->index++;return;}h=angle(atan2f(dy,dx)-p->yaw);r->heading_error=h;
 *w=limit(2*h,.6f);if(fabsf(h)<.35f)*v=fminf(r->speed,.8f*d)*fmaxf(0,cosf(h));
 /* 50RPM envelope also bounds a combined arc, not each component separately. */
 if(*v+.117145f*fabsf(*w)>.17f){float k=.17f/(*v+.117145f*fabsf(*w));*v*=k;*w*=k;}
}
