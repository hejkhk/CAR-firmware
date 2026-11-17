#include "wifi_core.h"
#include "wifi_policy.h"
#include "route_control.h"
#include <math.h>
#include <string.h>
volatile float simulation[6];
volatile unsigned tests_run,failure_line;volatile unsigned cases[8];
#define CHECK(x) do{tests_run++;if(!(x)){failure_line=__LINE__;return __LINE__;}}while(0)
static unsigned writes,received,ups,downs,sent,low;static unsigned char tx[600],rx[5000];static unsigned txlen;
static uint8_t write(const uint8_t *p,uint16_t n){writes++;memcpy(tx,p,n);txlen=n;return 1;}
static void reset(uint8_t r){low=r;}
static void byte(uint8_t b){rx[received++]=b;}
static void session(uint8_t up){if(up)ups++;else downs++;}
static void done(void){sent++;}
static WifiOps ops={write,reset,byte,session,done};
static void feed(WifiCore *w,const char *s){while(*s)WifiCore_Byte(w,(uint8_t)*s++);}
static void ready(WifiCore *w){unsigned i;WifiCore_Init(w,&ops,0);WifiCore_Tick(w,100);WifiCore_Tick(w,1600);for(i=0;i<9;i++){feed(w,"\r\nOK\r\n");WifiCore_Tick(w,1601+i);}feed(w,"0,CONNECT\r\n");}
static void put32(uint8_t *p,uint32_t v){memcpy(p,&v,4);}static void putf(uint8_t *p,float v){memcpy(p,&v,4);}
static void config(uint8_t *p){memset(p,0,148);p[0]=0x70;p[5]=1;p[6]=4;p[18]=p[19]=1;putf(p+8,.1f);put32(p+12,120000);putf(p+20,.5f);putf(p+28,.5f);putf(p+32,.5f);putf(p+40,.5f);}
static int policy(void){unsigned c,s;uint8_t p[160]={0},e[20]={0x40};uint64_t until=100001;memcpy(e+1,&until,8);e[9]=5;
 CHECK(WifiPolicy_Envelope(e,14,1));CHECK(!WifiPolicy_Envelope(e,9,1));CHECK(!WifiPolicy_Envelope(e,14,100002));CHECK(!WifiPolicy_Envelope(e,14,0-1000000ull));
 for(c=0;c<256;c++)for(s=0;s<256;s++){p[0]=(uint8_t)s;if(c!=1&&c!=0x40&&c!=0x21)CHECK(!WifiPolicy_Allowed((uint8_t)c,p,1,1));}
 for(s=0x40;s<=0x46;s++){p[0]=(uint8_t)s;CHECK(!WifiPolicy_Allowed(0x40,p,5,1));}
 p[0]=2;p[1]=1;CHECK(!WifiPolicy_Allowed(0x40,p,2,1));p[1]=0;CHECK(WifiPolicy_Allowed(0x40,p,2,0));
 memset(p,0,25);p[0]=0x13;putf(p+9,50);CHECK(!WifiPolicy_Allowed(0x40,p,25,0));CHECK(WifiPolicy_Allowed(0x40,p,25,1));putf(p+9,50.1f);CHECK(!WifiPolicy_Allowed(0x40,p,25,1));put32(p+9,0x7fc00000);CHECK(!WifiPolicy_Allowed(0x40,p,25,1));return 0;}
static int framing(void){WifiCore w;unsigned i,before;ready(&w);CHECK(w.announced&&ups);CHECK(w.owner==0&&!low);
 feed(&w,"+IPD,0,14:+++\r\nSEND OK\r\n");CHECK(received==14);CHECK(!memcmp(rx,"+++\r\nSEND OK\r\n",14));CHECK(sent==0);
 feed(&w,"+IPD,1,3:bad");CHECK(received==14);CHECK(WifiCore_Send(&w,(const uint8_t*)"abc+++",6));CHECK(!WifiCore_Send(&w,rx,1));
 WifiCore_Tick(&w,1700);CHECK(!memcmp(tx,"AT+CIPSEND=0,6\r\n",16));feed(&w,">");WifiCore_Tick(&w,1700);CHECK(txlen==6&&!memcmp(tx,"abc+++",6));CHECK(!sent);feed(&w,"\r\nRecv 6 bytes\r\nSEND OK\r\n");CHECK(sent==1&&!w.tx_pending);
 feed(&w,"1,CONNECT\r\n");CHECK(w.drop_client==1);WifiCore_Tick(&w,1800);before=writes;WifiCore_Tick(&w,1801);CHECK(writes==before);feed(&w,"1,CLOSED\r\n\r\nOK\r\n");CHECK(w.announced);feed(&w,"0,CLOSED\r\n");CHECK(!w.announced&&!low&&downs&&!w.errors);
 ready(&w);before=w.errors;feed(&w,"+IPD,0,9999:");CHECK(w.errors==before+1&&!w.connected);
 ready(&w);before=w.errors;for(i=0;i<140;i++)WifiCore_Byte(&w,'A');CHECK(w.errors==before+1);return 0;}
static int timeout(void){WifiCore w;unsigned before;ready(&w);CHECK(WifiCore_Send(&w,rx,1));WifiCore_Tick(&w,2000);before=sent;WifiCore_Tick(&w,3001);CHECK(w.errors==1&&sent==before&&!w.connected);feed(&w,"SEND OK\r\n");CHECK(sent==before);
 WifiCore_Init(&w,&ops,0xfffffff0u);WifiCore_Tick(&w,0x53u);CHECK(low);WifiCore_Tick(&w,0x54u);CHECK(!low);return 0;}
static int validation(void){RouteControl r={0},save;uint8_t p[148];config(p);CHECK(Route_Configure(&r,p,52));save=r;
 p[6]=17;CHECK(!Route_Configure(&r,p,52));CHECK(!memcmp(&r,&save,sizeof(r)));config(p);put32(p+20,0x7fc00000);CHECK(!Route_Configure(&r,p,52));config(p);putf(p+8,.2f);CHECK(!Route_Configure(&r,p,52));config(p);p[16]=2;CHECK(!Route_Configure(&r,p,52));config(p);CHECK(!Route_Configure(&r,p,51));return 0;}
static int square(void){RouteControl r={0};RoutePose p={1,2,1.2f,1,4,1};uint8_t b[148];unsigned i;float v,w,s,c,x0=p.x,y0=p.y,yaw0=p.yaw;
 config(b);CHECK(Route_Configure(&r,b,52));CHECK(Route_Start(&r,&p,0));for(i=1;i<6000&&r.state==ROUTE_RUNNING;i++){
 p.stamp+=20000;Route_Step(&r,&p,i*20,1,&v,&w);CHECK(isfinite(v)&&isfinite(w)&&v+.117145f*fabsf(w)<=.17001f);
 p.x+=v*cosf(p.yaw)*.02f;p.y+=v*sinf(p.yaw)*.02f;p.yaw+=w*.02f;}
 simulation[0]=(float)r.state;simulation[1]=(float)r.index;simulation[2]=p.x-x0;simulation[3]=p.y-y0;simulation[4]=p.yaw-yaw0;simulation[5]=(float)i;
 s=sinf(yaw0);c=cosf(yaw0);CHECK(r.state==ROUTE_DONE);CHECK(hypotf(p.x-x0,p.y-y0)<.011f);CHECK(fabsf(p.yaw-yaw0-6.2831853f)<.04f);CHECK(c*c+s*s>.99f);return 0;}
static int final_drift(void){RouteControl r={0};RoutePose p={0,0,0,1,1,1};uint8_t b[148];float v,w;
 config(b);CHECK(Route_Configure(&r,b,52));CHECK(Route_Start(&r,&p,0));r.index=r.count;p.x=.2f;p.stamp++;
 Route_Step(&r,&p,20,1,&v,&w);CHECK(r.state==ROUTE_RUNNING&&r.index==r.count-1&&r.distance_error>.19f);
 return 0;}
static int aborts(void){RouteControl r={0};RoutePose p={0,0,0,1,1,1};uint8_t b[148];float v,w;config(b);CHECK(Route_Configure(&r,b,52));CHECK(Route_Start(&r,&p,100));Route_Step(&r,&p,351,1,&v,&w);CHECK(r.state==3&&r.reason==2&&v==0&&w==0);
 CHECK(Route_Start(&r,&p,400));p.epoch=2;Route_Step(&r,&p,401,1,&v,&w);CHECK(r.state==3&&r.reason==2);p.epoch=1;CHECK(Route_Start(&r,&p,500));Route_Step(&r,&p,501,0,&v,&w);CHECK(r.state==3&&r.reason==4);
 CHECK(Route_Start(&r,&p,600));Route_Stop(&r,1);Route_Step(&r,&p,610,1,&v,&w);CHECK(r.state==3&&v==0&&w==0);
 CHECK(Route_Start(&r,&p,0xfffffff0u));Route_Step(&r,&p,0x10,1,&v,&w);CHECK(r.state==1);p.stamp++;Route_Step(&r,&p,120000,1,&v,&w);CHECK(r.state==3&&r.reason==3);return 0;}
static int server_reinit(void){WifiCore w;unsigned i,absent;
 const char *expected[]={"AT\r\n","ATE0\r\n","AT+CWMODE=2\r\n","AT+CWSAP=\"F407_Debug\",\"12345678\",5,3\r\n","AT+CIPSERVER=0\r\n","AT+CIPMUX=0\r\n","AT+CIPMODE=0\r\n","AT+CIPMUX=1\r\n","AT+CIPSERVER=1,3333\r\n"};
 for(absent=0;absent<2;absent++){
  WifiCore_Init(&w,&ops,0);WifiCore_Tick(&w,100);WifiCore_Tick(&w,1600);
  for(i=0;i<9;i++){
   CHECK(txlen==strlen(expected[i])&&!memcmp(tx,expected[i],txlen));
   feed(&w,(absent&&i==4)?"ERROR\r\n":"OK\r\n");WifiCore_Tick(&w,1601+i);
  }
  CHECK(!w.errors&&!w.announced);feed(&w,"0,CONNECT\r\n");CHECK(w.announced&&w.connected);
  feed(&w,"0,CLOSED\r\n");CHECK(!w.errors&&!w.announced&&!low&&w.diag.soft_closes==1);
 }
 /* Only optional server deletion may report ERROR; mandatory MUX reset still fails closed. */
 WifiCore_Init(&w,&ops,0);WifiCore_Tick(&w,100);WifiCore_Tick(&w,1600);
 for(i=0;i<4;i++){feed(&w,"OK\r\n");WifiCore_Tick(&w,1601+i);}
 feed(&w,"ERROR\r\n");WifiCore_Tick(&w,1605);CHECK(!w.errors);
 feed(&w,"ERROR\r\n");CHECK(w.errors==1&&!w.announced&&low);return 0;}
int main(void){cases[0]=policy();cases[1]=framing();cases[2]=timeout();cases[3]=validation();cases[4]=square();cases[5]=aborts();cases[6]=final_drift();cases[7]=server_reinit();return cases[0]||cases[1]||cases[2]||cases[3]||cases[4]||cases[5]||cases[6]||cases[7];}
