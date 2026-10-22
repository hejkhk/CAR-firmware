#include "odometry_live.c"
volatile unsigned tests_run,failure_line;
#define CHECK(x) do{tests_run++;if(!(x)){failure_line=__LINE__;return 1;}}while(0)
static void setup(OdomLive *s){uint8_t p[20]={0x60,1,15,1};float f=.23429f;
 memset(s,0,sizeof(*s));memcpy(p+4,&f,4);f=.065f;memcpy(p+8,&f,4);f=1;memcpy(p+12,&f,4);
 p[16]=p[17]=p[18]=p[19]=1;OdomLive_Configure(s,p,20,1000);
}
static void cycle(OdomLive *s,uint64_t t,int bad){unsigned k;for(k=0;k<4;k++)speed(s,(uint8_t)k,(int16_t)(bad&&k==0?100:0),t+k*1000);}
int main(void){OdomLive s;float before;setup(&s);
 cycle(&s,2000,0);CHECK(s.count==1);before=s.events[0].variance;
 cycle(&s,12000,1);CHECK(!s.fault_latched&&s.count==1);
 cycle(&s,22000,0);CHECK(!s.fault_latched&&s.count==2);
 cycle(&s,32000,1);cycle(&s,42000,1);CHECK(!s.fault_latched&&s.count==2);
 cycle(&s,52000,1);CHECK(s.fault_latched&&s.reason==OL_WHEEL_MISMATCH&&s.count==0);
 setup(&s);speed(&s,0,30,2000);speed(&s,1,0,3000);speed(&s,2,0,4000);speed(&s,3,0,5000);
 CHECK(s.count==1&&s.events[0].variance>before);
 setup(&s);s.started=1;s.ekf.have_wheel=1;s.ekf.wheel_us=2000;s.ekf.have_gyro=1;s.ekf.gyro_us=300000;
 cycle(&s,12000,1);OdomLive_Process(&s,300000);CHECK(s.fault_latched&&s.reason==OL_CAN_TIMEOUT);
 return 0;}
