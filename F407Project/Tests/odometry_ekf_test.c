#include "odometry_ekf.h"
#include <math.h>
#include <string.h>

volatile unsigned tests_run;
volatile unsigned failure_line;
float trace_result[8];
#define CHECK(v) do { tests_run++; if(!(v)){failure_line=__LINE__;return __LINE__;} }while(0)
#define NEAR(a,b,e) (fabsf((a)-(b)) <= (e))
static OdomEKF f,old;
static OdomConfig config(void) {
    OdomConfig c={0.30f,2.0f,10.0f,0.10f,0.20f,0.000001f,9.21f,9.0f,100000u,200000u};
    return c; /* 合成测试参数，不是用户小车已测轮距/噪声 */
}
static int spd(const OdomEKF *a) {
    float L[ODOM_DIM][ODOM_DIM]={{0}},s;unsigned i,j,k;
    for(i=0;i<ODOM_DIM;i++)for(j=0;j<=i;j++){
        if(fabsf(a->p[i][j]-a->p[j][i])>1e-5f)return 0;
        s=a->p[i][j];for(k=0;k<j;k++)s-=L[i][k]*L[j][k];
        if(i==j){if(!(s>0))return 0;L[i][j]=sqrtf(s);}else L[i][j]=s/L[j][j];
    }return 1;
}
static int config_tests(void) {
    OdomConfig c=config(),bad;OdomSnapshot s;float v=123;unsigned i;
    CHECK(OdomEKF_Reset(0,&c,0,1)==ODOM_INVALID);
    CHECK(OdomEKF_Reset(&f,&c,0,1)==ODOM_OK);old=f;
    bad=c;bad.track_m=0;CHECK(OdomEKF_Reset(&f,&bad,0,1)==ODOM_INVALID);CHECK(memcmp(&f,&old,sizeof(f))==0);
    bad=c;bad.max_step_us=0;CHECK(OdomEKF_Reset(&f,&bad,0,1)==ODOM_INVALID);
    bad=c;bad.sensor_timeout_us=999;CHECK(OdomEKF_Reset(&f,&bad,0,1)==ODOM_INVALID);
    bad=c;bad.bias_noise=0;CHECK(OdomEKF_Reset(&f,&bad,0,1)==ODOM_INVALID);
    CHECK(OdomEKF_Snapshot(&f,0,&s)==ODOM_OK&&!s.valid&&s.epoch==1);
    CHECK(OdomEKF_RpmToMps(60,0.065f,1,1,&v)==ODOM_OK&&NEAR(v,0.20420352f,1e-7f));
    CHECK(OdomEKF_RpmToMps(-60,0.065f,2,-1,&v)==ODOM_OK&&NEAR(v,0.10210176f,1e-7f));
    v=123;CHECK(OdomEKF_RpmToMps(60,0.065f,0,1,&v)==ODOM_INVALID&&v==123);
    CHECK(OdomEKF_RpmToMps(60,0.065f,1,0,&v)==ODOM_INVALID&&v==123);
    CHECK(OdomEKF_RpmToMps(6001,0.065f,1,1,&v)==ODOM_INVALID&&v==123);
    for(i=0;i<ODOM_DIM;i++)CHECK(f.p[i][i]>0);
    return 0;
}
static int timing_tests(void) {
    OdomConfig c=config();OdomSnapshot s;uint64_t t=5000000000ull;unsigned i;
    CHECK(OdomEKF_Reset(&f,&c,t,5)==ODOM_OK);
    CHECK(OdomEKF_Wheels(&f,t,0,0,0.0001f,0.0001f,0)==ODOM_OK);
    CHECK(OdomEKF_Gyro(&f,t,0,0.0001f)==ODOM_OK);
    CHECK(OdomEKF_Snapshot(&f,t,&s)==ODOM_OK&&s.valid);
    old=f;CHECK(OdomEKF_Gyro(&f,t,0,0.0001f)==ODOM_TIME_ORDER);CHECK(memcmp(&f,&old,sizeof(f))==0);
    CHECK(OdomEKF_Wheels(&f,t,0,0,0.0001f,0.0001f,0)==ODOM_TIME_ORDER);
    CHECK(OdomEKF_Predict(&f,t-1)==ODOM_TIME_ORDER);CHECK(memcmp(&f,&old,sizeof(f))==0);
    CHECK(OdomEKF_Gyro(&f,t+10000,0,0.0001f)==ODOM_OK);old=f;
    CHECK(OdomEKF_Wheels(&f,t+9999,0,0,0.0001f,0.0001f,0)==ODOM_TIME_ORDER);CHECK(memcmp(&f,&old,sizeof(f))==0);
    CHECK(OdomEKF_Snapshot(&f,t+200001,&s)==ODOM_OK&&!s.valid);
    CHECK(OdomEKF_Predict(&f,t+110000)==ODOM_OK); /* 步长恰100ms */
    CHECK(OdomEKF_Predict(&f,t+210000)==ODOM_GAP&&f.continuity_lost); /* 轮速已失效 */
    CHECK(OdomEKF_Gyro(&f,t+220000,0,0.0001f)==ODOM_GAP);
    CHECK(OdomEKF_Reset(&f,&c,t+220000,6)==ODOM_OK&&f.path_m==0);
    CHECK(OdomEKF_Snapshot(&f,t+220000,&s)==ODOM_OK&&!s.valid&&s.epoch==6);
    CHECK(OdomEKF_Predict(&f,t+320001)==ODOM_GAP);
    CHECK(OdomEKF_Reset(&f,&c,0,7)==ODOM_OK);
    for(i=1;i<30;i++){
        OdomResult r=OdomEKF_Wheels(&f,i*10000ull,0,0,0.0001f,0.0001f,0);
        CHECK(r==ODOM_OK); /* 无gyro时只允许无效输出 */
    }
    CHECK(OdomEKF_Snapshot(&f,290000,&s)==ODOM_OK&&!s.valid);
    CHECK(f.path_m==0&&f.x[0]==0&&f.x[1]==0);
    return 0;
}
static int validation_tests(void) {
    OdomConfig c=config();float nan;uint32_t bits=0x7fc00000u;memcpy(&nan,&bits,4);
    CHECK(OdomEKF_Reset(&f,&c,0,1)==ODOM_OK);old=f;
    CHECK(OdomEKF_Wheels(&f,0,nan,0,0.001f,0.001f,0)==ODOM_INVALID);
    CHECK(OdomEKF_Gyro(&f,0,nan,0.001f)==ODOM_INVALID);
    CHECK(OdomEKF_Gyro(&f,0,0,nan)==ODOM_INVALID);
    CHECK(OdomEKF_Wheels(&f,0,0,0,0,0.001f,0)==ODOM_INVALID);
    CHECK(OdomEKF_Wheels(&f,0,0,0,0.001f,0.001f,0.001f)==ODOM_INVALID);
    CHECK(OdomEKF_Wheels(&f,0,0,0,0.001f,0.001f,-0.001f)==ODOM_INVALID);
    CHECK(OdomEKF_Wheels(&f,0,2.1f,0,0.001f,0.001f,0)==ODOM_INVALID);
    CHECK(OdomEKF_Wheels(&f,0,-2,2,0.001f,0.001f,0)==ODOM_INVALID);
    CHECK(memcmp(&f,&old,sizeof(f))==0);
    CHECK(OdomEKF_Wheels(&f,0,0,0,0.0001f,0.0001f,0)==ODOM_OK);
    CHECK(OdomEKF_Gyro(&f,0,0,0.0001f)==ODOM_OK);
    CHECK(OdomEKF_Wheels(&f,10000,2,2,0.0001f,0.0001f,0)==ODOM_OUTLIER);
    CHECK(!f.continuity_lost&&f.rejected==1&&f.wheel_us==0);
    CHECK(OdomEKF_Wheels(&f,10000,2,2,0.0001f,0.0001f,0)==ODOM_TIME_ORDER&&f.rejected==1);
    CHECK(OdomEKF_Gyro(&f,10000,5,0.0001f)==ODOM_OUTLIER&&f.rejected==2&&f.gyro_us==0);
    CHECK(OdomEKF_Gyro(&f,10000,0,0.0001f)==ODOM_TIME_ORDER&&f.rejected==2);
    CHECK(spd(&f));
    f.p[0][0]=-1;CHECK(OdomEKF_Predict(&f,20000)==ODOM_NUMERIC&&f.continuity_lost);
    return 0;
}
static int motion_tests(void) {
    OdomConfig c=config();OdomSnapshot s;unsigned i;float x,y,yaw,bias;
    CHECK(OdomEKF_Reset(&f,&c,0,2)==ODOM_OK);
    for(i=0;i<=2000;i++){
        CHECK(OdomEKF_Wheels(&f,i*10000ull,0.2f,0.2f,0.0001f,0.0001f,0)==ODOM_OK);
        CHECK(OdomEKF_Gyro(&f,i*10000ull,0.02f,0.00001f)==ODOM_OK);
        if(i%100==0)CHECK(spd(&f));
    }
    CHECK(OdomEKF_Snapshot(&f,20000000,&s)==ODOM_OK&&s.valid);
    CHECK(NEAR(s.x_m,4,0.02f)&&fabsf(s.y_m)<0.02f&&fabsf(s.yaw_rad)<0.01f);
    CHECK(NEAR(s.path_m,4,0.01f)&&NEAR(s.bias_rads,0.02f,0.001f));
    x=s.x_m;y=s.y_m;yaw=s.yaw_rad;bias=s.bias_rads;
    trace_result[0]=x;trace_result[1]=y;trace_result[2]=yaw;trace_result[3]=bias;
    CHECK(OdomEKF_Reset(&f,&c,0,3)==ODOM_OK);
    for(i=0;i<=1000;i++){
        CHECK(OdomEKF_Wheels(&f,i*10000ull,-0.2f,-0.2f,0.0001f,0.0001f,0)==ODOM_OK);
        CHECK(OdomEKF_Gyro(&f,i*10000ull,0,0.00001f)==ODOM_OK);
    }
    CHECK(NEAR(f.x[0],-2,0.01f)&&NEAR(f.path_m,2,0.01f));
    CHECK(OdomEKF_Reset(&f,&c,0,4)==ODOM_OK);
    for(i=0;i<=4000;i++){
        CHECK(OdomEKF_Wheels(&f,i*10000ull,-0.15f,0.15f,0.0001f,0.0001f,0)==ODOM_OK);
        CHECK(OdomEKF_Gyro(&f,i*10000ull,1,0.00001f)==ODOM_OK);
        if(i%100==0)CHECK(spd(&f));
    }
    CHECK(fabsf(f.x[0])<0.001f&&fabsf(f.x[1])<0.001f&&f.path_m<0.001f);
    CHECK(NEAR(f.x[2],2.300888f,0.02f)); /* 40rad多圈后wrap，非丢掉圈数的积分输入 */
    CHECK(OdomEKF_Reset(&f,&c,0,5)==ODOM_OK);
    for(i=0;i<=2000;i++){
        CHECK(OdomEKF_Wheels(&f,i*10000ull,0.17f,0.23f,0.0001f,0.0001f,0)==ODOM_OK);
        CHECK(OdomEKF_Gyro(&f,i*10000ull,0.2f,0.00001f)==ODOM_OK);
    }
    CHECK(NEAR(f.x[0],sinf(4.0f),0.02f)&&NEAR(f.x[1],1-cosf(4.0f),0.02f));
    CHECK(NEAR(f.path_m,4,0.02f));trace_result[4]=f.x[0];trace_result[5]=f.x[1];
    trace_result[6]=f.x[2];trace_result[7]=f.path_m;
    return 0;
}
static int covariance_reference(void) {
    OdomConfig c=config();
    CHECK(OdomEKF_Reset(&f,&c,0,1)==ODOM_OK);
    /* 独立NumPy双精度2维Kalman参考见测试runner，包含非零R01。 */
    CHECK(OdomEKF_Wheels(&f,0,0.1f,0.2f,0.01f,0.04f,0.005f)==ODOM_OK);
    CHECK(NEAR(f.x[3],0.13664832f,1e-6f));
    CHECK(NEAR(f.x[4],0.22603910f,1e-6f));
    CHECK(NEAR(f.p[3][3],0.01309546f,1e-6f));
    CHECK(NEAR(f.p[3][4],0.03416208f,1e-6f));
    CHECK(NEAR(f.p[4][4],0.30650977f,1e-6f));
    CHECK(spd(&f));return 0;
}
static uint32_t rng=12345;
static float noise(void) { rng=1664525u*rng+1013904223u;return ((float)((rng>>8)&65535u)/32767.5f)-1.0f; }
static int noise_tests(void) {
    OdomConfig c=config();OdomSnapshot s;unsigned i;float y,px,py;
    CHECK(OdomEKF_Reset(&f,&c,0,8)==ODOM_OK);
    for(i=0;i<=3000;i++) {
        /* 独立左右反馈噪声、gyro常值偏置+噪声，不向滤波器注入真值位置。 */
        CHECK(OdomEKF_Wheels(&f,i*10000ull,0.20f+0.005f*noise(),0.20f+0.005f*noise(),0.000025f,0.000025f,0)==ODOM_OK);
        CHECK(OdomEKF_Gyro(&f,i*10000ull,0.025f+0.002f*noise(),0.000004f)==ODOM_OK);
        if(i%100==0)CHECK(spd(&f));
    }
    CHECK(OdomEKF_Snapshot(&f,30000000,&s)==ODOM_OK&&s.valid);
    CHECK(NEAR(s.x_m,6,0.05f)&&fabsf(s.y_m)<0.05f&&fabsf(s.yaw_rad)<0.03f);
    CHECK(NEAR(s.bias_rads,0.025f,0.003f));
    /* 独立轮速里程计与gyro-only可对照，不宣称真实路面精度。 */
    y=0;px=0;py=0;
    for(i=0;i<3000;i++){px+=0.002f*cosf(y+0.000125f);py+=0.002f*sinf(y+0.000125f);y+=0.00025f;}
    CHECK(sqrtf((px-6)*(px-6)+py*py)>1.0f);
    CHECK(sqrtf((s.x_m-6)*(s.x_m-6)+s.y_m*s.y_m)<0.05f);
    CHECK(spd(&f));return 0;
}
static int encoder_tests(void) {
    OdomEncoder e={0},saved;float d=123,v=123;
    CHECK(OdomEncoder_Update(&e,0,1,100000,0.065f,1,1,2,200000,&d,&v)==ODOM_BASELINE);
    CHECK(d==123&&v==123);
    CHECK(OdomEncoder_Update(&e,100000,1,105120,0.065f,1,1,2,200000,&d,&v)==ODOM_OK);
    CHECK(NEAR(d,0.020420352f,1e-8f)&&NEAR(v,0.20420352f,1e-6f));
    saved=e;CHECK(OdomEncoder_Update(&e,100000,1,105120,0.065f,1,1,2,200000,&d,&v)==ODOM_TIME_ORDER);
    CHECK(memcmp(&e,&saved,sizeof(e))==0);
    CHECK(OdomEncoder_Update(&e,200000,1,100000,0.065f,2,-1,2,200000,&d,&v)==ODOM_OK);
    CHECK(NEAR(d,0.010210176f,1e-8f)&&NEAR(v,0.10210176f,1e-6f));
    CHECK(OdomEncoder_Update(&e,300000,2,0,0.065f,1,1,2,200000,&d,&v)==ODOM_BASELINE);
    CHECK(OdomEncoder_Update(&e,500001,2,5120,0.065f,1,1,2,200000,&d,&v)==ODOM_GAP);
    CHECK(OdomEncoder_Update(&e,510001,2,2147483647,0.065f,1,1,2,200000,&d,&v)==ODOM_GAP);
    CHECK(OdomEncoder_Update(&e,520001,2,(-2147483647-1),0.065f,1,1,2,200000,&d,&v)==ODOM_OK);
    CHECK(d>0&&d<0.00001f);
    CHECK(OdomEncoder_Update(&e,530001,2,2147483647,0.065f,1,1,2,200000,&d,&v)==ODOM_OK);
    CHECK(d<0&&d>-0.00001f);
    saved=e;CHECK(OdomEncoder_Update(&e,540001,2,0,0.065f,0,1,2,200000,&d,&v)==ODOM_INVALID);
    CHECK(memcmp(&e,&saved,sizeof(e))==0);
    return 0;
}
int main(void) {
    int r;
    r=config_tests();if(r)return r;
    r=timing_tests();if(r)return r;
    r=validation_tests();if(r)return r;
    r=motion_tests();if(r)return r;
    r=covariance_reference();if(r)return r;
    r=noise_tests();if(r)return r;
    r=encoder_tests();if(r)return r;
    return 0;
}
