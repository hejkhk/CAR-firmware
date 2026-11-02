#include "odometry_ekf.h"
#include <math.h>
#include <string.h>

#define N ODOM_DIM
#define PI 3.14159265358979323846f

static int finite_number(float x) { return x == x && x >= -1.0e30f && x <= 1.0e30f; }
static int positive(float x) { return finite_number(x) && x > 0.0f; }
static float wrap(float x) {
    /* fmodf有界执行；即使数值异常，也不能因循环归一化饿死任务。 */
    x=fmodf(x,2.0f*PI);
    if (x > PI) x -= 2.0f*PI;
    if (x < -PI) x += 2.0f*PI;
    return x;
}
static int config_valid(const OdomConfig *c) {
    return c && c->track_m >= 0.05f && c->track_m <= 3.0f &&
        c->max_speed_mps >= 0.01f && c->max_speed_mps <= 10.0f &&
        c->max_rate_rads >= 0.01f && c->max_rate_rads <= 30.0f &&
        positive(c->accel_noise) && c->accel_noise <= 100.0f &&
        positive(c->angular_accel_noise) && c->angular_accel_noise <= 1000.0f &&
        positive(c->bias_noise) && c->bias_noise <= 1.0f &&
        c->wheel_nis_limit >= 1.0f && c->wheel_nis_limit <= 1000.0f &&
        c->gyro_nis_limit >= 1.0f && c->gyro_nis_limit <= 1000.0f &&
        c->max_step_us >= 1000u && c->max_step_us <= 100000u &&
        c->sensor_timeout_us >= c->max_step_us && c->sensor_timeout_us <= 500000u;
}
/* Cholesky同时检查有限数、对称化及正定；异常候选不污染活动状态。 */
static int healthy(OdomEKF *f) {
    float l[N][N] = {{0}}, s; unsigned i,j,k;
    for (i=0;i<N;i++) {
        if (!finite_number(f->x[i])) return 0;
        for (j=i;j<N;j++) {
            s=0.5f*(f->p[i][j]+f->p[j][i]);
            if (!finite_number(s)) return 0;
            f->p[i][j]=f->p[j][i]=s;
        }
    }
    for (i=0;i<N;i++) for (j=0;j<=i;j++) {
        s=f->p[i][j];for(k=0;k<j;k++) s-=l[i][k]*l[j][k];
        if(i==j) { if(!(s>0.0f))return 0;l[i][j]=sqrtf(s); }
        else l[i][j]=s/l[j][j];
    }
    return finite_number(f->path_m) && f->path_m >= 0;
}
OdomResult OdomEKF_Reset(OdomEKF *f,const OdomConfig *c,uint64_t t,uint64_t epoch) {
    OdomConfig saved; unsigned i;
    if(!f||!config_valid(c))return ODOM_INVALID;
    saved=*c;memset(f,0,sizeof(*f));f->config=saved;f->time_us=t;f->epoch=epoch;
    for(i=0;i<N;i++)f->p[i][i]=(i<2?1.0e-6f:(i==ODOM_YAW?1.0e-6f:(i==ODOM_BIAS?0.01f:(i==ODOM_BAX||i==ODOM_BAY?.0025f:1.0f))));
    f->initialized=1;return ODOM_OK;
}
OdomResult OdomEKF_Predict(OdomEKF *f,uint64_t t) {
    OdomEKF a;float dt,h,c,s,v,w,dx,dy,dvw,dww,vy,ax,ay,mv,my,half;
    uint8_t inertial;
    float F[N][N]={{0}},tmp[N][N]={{0}},P[N][N]={{0}},g[N];
    unsigned i,j,k;
    if(!f||!f->initialized)return ODOM_INVALID;
    if(t<f->time_us)return ODOM_TIME_ORDER;
    if(f->continuity_lost)return ODOM_GAP;
    if(t-f->time_us>f->config.max_step_us ||
       (f->have_wheel&&t-f->wheel_us>f->config.sensor_timeout_us) ||
       (f->have_gyro&&t-f->gyro_us>f->config.sensor_timeout_us) ||
       (f->have_accel&&t-f->accel_us>f->config.sensor_timeout_us)) {
        f->continuity_lost=1;return ODOM_GAP;
    }
    if(t==f->time_us)return ODOM_OK;
    /* 两类数据尚未齐备时只推进时间，不偷偷积分单一来源的“历史路程”。 */
    if(!f->have_wheel||!f->have_gyro){f->time_us=t;return ODOM_OK;}
    a=*f;dt=(float)(t-f->time_us)*1.0e-6f;v=a.x[ODOM_V];w=a.x[ODOM_W];
    h=a.x[ODOM_YAW]+0.5f*w*dt;c=cosf(h);s=sinf(h);
    /* 中点离散运动模型；Jacobian与这个离散模型一致，不混用欧拉导数。
     * Q使用非负外积，v/w加速度噪声与对应位姿交叉项一起传播。 */
    inertial=(uint8_t)(a.have_accel&&t>=a.accel_us&&t-a.accel_us<=100000u);
    vy=a.have_accel?a.x[ODOM_VY]:0;half=.5f*dt;
    ax=inertial?a.accel_x-a.x[ODOM_BAX]:0;
    ay=inertial?a.accel_y-a.x[ODOM_BAY]:0;
    /* Body-frame velocity rotates with the chassis. Midpoint displacement
     * and explicit velocity propagation share the analytic Jacobian below. */
    mv=v+half*(ax+w*vy);my=vy+half*(ay-w*v);
    if(!a.have_accel){mv=v;my=0;}
    dx=dt*(mv*c-my*s);dy=dt*(mv*s+my*c);
    a.x[ODOM_X]+=dx;a.x[ODOM_Y]+=dy;a.x[ODOM_YAW]=wrap(a.x[ODOM_YAW]+w*dt);
    /* Prediction noise is not travelled distance. With inertial input the
     * path is updated AFTER accepted wheel corrections, not every IMU step.
     * Legacy gyro+wheel-only callers retain their existing integration. */
    if(!a.have_accel)a.path_m+=fabsf(v)*dt;
    for(i=0;i<N;i++)F[i][i]=1;
    F[ODOM_X][ODOM_YAW]=-dy;F[ODOM_Y][ODOM_YAW]=dx;
    F[ODOM_X][ODOM_V]=dt*c;F[ODOM_Y][ODOM_V]=dt*s;
    dvw=-0.5f*v*dt*dt*s;dww=0.5f*v*dt*dt*c;
    F[ODOM_X][ODOM_W]=dvw;F[ODOM_Y][ODOM_W]=dww;F[ODOM_YAW][ODOM_W]=dt;
    if(a.have_accel){
        a.x[ODOM_V]=v+dt*(ax+w*vy);a.x[ODOM_VY]=vy+dt*(ay-w*v);
        F[ODOM_X][ODOM_V]=dt*(c+half*w*s);
        F[ODOM_Y][ODOM_V]=dt*(s-half*w*c);
        F[ODOM_X][ODOM_VY]=dt*(half*w*c-s);
        F[ODOM_Y][ODOM_VY]=dt*(half*w*s+c);
        F[ODOM_X][ODOM_W]=half*(-dy+dt*(vy*c+v*s));
        F[ODOM_Y][ODOM_W]=half*(dx+dt*(vy*s-v*c));
        F[ODOM_V][ODOM_W]=dt*vy;F[ODOM_VY][ODOM_W]=-dt*v;
        F[ODOM_V][ODOM_VY]=dt*w;F[ODOM_VY][ODOM_V]=-dt*w;
        if(inertial){
            F[ODOM_X][ODOM_BAX]=-half*dt*c;F[ODOM_Y][ODOM_BAX]=-half*dt*s;
            F[ODOM_X][ODOM_BAY]=half*dt*s;F[ODOM_Y][ODOM_BAY]=-half*dt*c;
            F[ODOM_V][ODOM_BAX]=-dt;F[ODOM_VY][ODOM_BAY]=-dt;
        }
    }
    for(i=0;i<N;i++)for(j=0;j<N;j++)for(k=0;k<N;k++)tmp[i][j]+=F[i][k]*a.p[k][j];
    for(i=0;i<N;i++)for(j=0;j<N;j++)for(k=0;k<N;k++)P[i][j]+=tmp[i][k]*F[j][k];
    memset(g,0,sizeof(g));g[ODOM_X]=0.5f*dt*c;g[ODOM_Y]=0.5f*dt*s;g[ODOM_V]=1;
    for(i=0;i<N;i++)for(j=0;j<N;j++)P[i][j]+=g[i]*g[j]*(a.have_accel?.01f:a.config.accel_noise)*dt;
    memset(g,0,sizeof(g));g[ODOM_X]=0.5f*dvw;g[ODOM_Y]=0.5f*dww;g[ODOM_YAW]=0.5f*dt;g[ODOM_W]=1;
    for(i=0;i<N;i++)for(j=0;j<N;j++)P[i][j]+=g[i]*g[j]*a.config.angular_accel_noise*dt;
    P[ODOM_BIAS][ODOM_BIAS]+=a.config.bias_noise*dt;
    if(a.have_accel){
        /* Correlated held-input uncertainty is conservatively charged as
         * continuous noise; stale input uses larger uncertainty, not fake zero speed. */
        float noise=inertial?a.accel_variance:4.0f;
        memset(g,0,sizeof(g));g[ODOM_X]=half*c;g[ODOM_Y]=half*s;g[ODOM_V]=1;
        for(i=0;i<N;i++)for(j=0;j<N;j++)P[i][j]+=g[i]*g[j]*noise*dt;
        memset(g,0,sizeof(g));g[ODOM_X]=-half*s;g[ODOM_Y]=half*c;g[ODOM_VY]=1;
        for(i=0;i<N;i++)for(j=0;j<N;j++)P[i][j]+=g[i]*g[j]*noise*dt;
        P[ODOM_BAX][ODOM_BAX]+=.00001f*dt;P[ODOM_BAY][ODOM_BAY]+=.00001f*dt;
    }
    memcpy(a.p,P,sizeof(P));a.time_us=t;
    if(!healthy(&a)){f->continuity_lost=1;return ODOM_NUMERIC;}
    *f=a;return ODOM_OK;
}

/* 1/2维通用测量更新，Joseph形式：(I-KH)P(I-KH)' + KRK'。
 * 轮速成对更新，保留左右转换后的相关项；创新卡方门限拒绝突跳/部分打滑。
 * 两侧一致打滑本身不可观，不能据此保证无漂移。 */
static OdomResult correct(OdomEKF *f,unsigned m,float H[2][N],
                           const float z[2],float R[2][2],float limit) {
    OdomEKF a=*f;
    float ph[N][2]={{0}},S[2][2]={{0}},inv[2][2]={{0}},nu[2]={0};
    float K[N][2]={{0}},A[N][N]={{0}},tmp[N][N]={{0}},P[N][N]={{0}};
    float nis=0,det;unsigned i,j,k,q;
    for(i=0;i<m;i++){nu[i]=z[i];for(j=0;j<N;j++)nu[i]-=H[i][j]*a.x[j];}
    for(i=0;i<N;i++)for(j=0;j<m;j++)for(k=0;k<N;k++)ph[i][j]+=a.p[i][k]*H[j][k];
    for(i=0;i<m;i++)for(j=0;j<m;j++){S[i][j]=R[i][j];for(k=0;k<N;k++)S[i][j]+=H[i][k]*ph[k][j];}
    if(m==1){if(!positive(S[0][0]))return ODOM_NUMERIC;inv[0][0]=1/S[0][0];}
    else {
        det=S[0][0]*S[1][1]-S[0][1]*S[1][0];
        if(!positive(S[0][0])||!positive(S[1][1])||!positive(det))return ODOM_NUMERIC;
        inv[0][0]=S[1][1]/det;inv[1][1]=S[0][0]/det;inv[0][1]=-S[0][1]/det;inv[1][0]=-S[1][0]/det;
    }
    for(i=0;i<m;i++)for(j=0;j<m;j++)nis+=nu[i]*inv[i][j]*nu[j];
    if(!finite_number(nis)||nis<0)return ODOM_NUMERIC;
    if(nis>limit){f->rejected++;return ODOM_OUTLIER;}
    for(i=0;i<N;i++)for(j=0;j<m;j++)for(k=0;k<m;k++)K[i][j]+=ph[i][k]*inv[k][j];
    /* Wheel slip must not silently be learned as accelerometer bias.
     * Schmidt-style frozen bias means, Joseph covariance retained. */
    if(!f->bias_learning)for(j=0;j<m;j++)K[ODOM_BAX][j]=K[ODOM_BAY][j]=0;
    for(i=0;i<N;i++){
        for(j=0;j<m;j++)a.x[i]+=K[i][j]*nu[j];
        A[i][i]=1;
        for(j=0;j<N;j++)for(k=0;k<m;k++)A[i][j]-=K[i][k]*H[k][j];
    }
    a.x[ODOM_YAW]=wrap(a.x[ODOM_YAW]);
    for(i=0;i<N;i++)for(j=0;j<N;j++)for(k=0;k<N;k++)tmp[i][j]+=A[i][k]*a.p[k][j];
    for(i=0;i<N;i++)for(j=0;j<N;j++){
        for(k=0;k<N;k++)P[i][j]+=tmp[i][k]*A[j][k];
        for(k=0;k<m;k++)for(q=0;q<m;q++)P[i][j]+=K[i][k]*R[k][q]*K[j][q];
    }
    memcpy(a.p,P,sizeof(P));if(!healthy(&a))return ODOM_NUMERIC;
    *f=a;return ODOM_OK;
}
/* Integrate the fused POSTERIOR at real observation cadence. Never mutate
 * historical distance on correction, reuse rejected groups, or use UI clocks. */
static void posterior_path(OdomEKF *f,uint64_t t){
    float c=cosf(f->x[ODOM_YAW]),s=sinf(f->x[ODOM_YAW]);
    float vx=c*f->x[ODOM_V]-s*f->x[ODOM_VY],vy=s*f->x[ODOM_V]+c*f->x[ODOM_VY];
    float speed=sqrtf(vx*vx+vy*vy);
    if(f->path_wheel_us&&t>f->path_wheel_us&&f->have_gyro&&
       t-f->path_wheel_us<=f->config.sensor_timeout_us&&t>=f->gyro_us&&
       t-f->gyro_us<=f->config.sensor_timeout_us){
        float dt=(float)(t-f->path_wheel_us)*1e-6f,dx,dy;
        /* One wheel-observation lag: reconstruct translation from the two
         * accepted fused endpoint velocities. Raw IMU predictions remain
         * provisional between observations, not permanent signed drift.
         * This is velocity-conditioned odometry quadrature, not a position
         * sensor or a hard zero/deadband. Heading and bias gates stay live. */
        f->posterior_x_m+=.5f*(f->posterior_world_vx+vx)*dt;
        f->posterior_y_m+=.5f*(f->posterior_world_vy+vy)*dt;
        dx=f->posterior_x_m-f->x[ODOM_X];dy=f->posterior_y_m-f->x[ODOM_Y];
        f->x[ODOM_X]=f->posterior_x_m;f->x[ODOM_Y]=f->posterior_y_m;
        /* Do not make the EKF's position uncertainty smaller because a
         * quadrature revision removed a provisional prediction. Add its
         * squared discrepancy; retain all propagated cross-covariances.
         * Covariance remains an engineering estimate, not a cm guarantee. */
        f->p[ODOM_X][ODOM_X]+=dx*dx;f->p[ODOM_Y][ODOM_Y]+=dy*dy;
        f->path_m+=.5f*(f->path_speed_mps+speed)*dt;
    }else{f->posterior_x_m=f->x[ODOM_X];f->posterior_y_m=f->x[ODOM_Y];}
    f->path_wheel_us=t;f->path_speed_mps=speed;
    f->posterior_world_vx=vx;f->posterior_world_vy=vy;
}
OdomResult OdomEKF_Accel(OdomEKF *f,uint64_t t,float ax,float ay,float variance){
    OdomResult rc;
    if(!f||!f->initialized||!finite_number(ax)||!finite_number(ay)||
       fabsf(ax)>8||fabsf(ay)>8||!positive(variance)||variance>100)return ODOM_INVALID;
    if(f->seen_accel&&t<=f->accel_input_us)return ODOM_TIME_ORDER;
    rc=OdomEKF_Predict(f,t);if(rc!=ODOM_OK)return rc;
    if(!f->have_accel){
        f->path_wheel_us=f->wheel_us;f->path_speed_mps=fabsf(f->x[ODOM_V]);
        f->posterior_x_m=f->x[ODOM_X];f->posterior_y_m=f->x[ODOM_Y];
        f->posterior_world_vx=cosf(f->x[ODOM_YAW])*f->x[ODOM_V];
        f->posterior_world_vy=sinf(f->x[ODOM_YAW])*f->x[ODOM_V];
    }
    f->seen_accel=f->have_accel=1;f->accel_us=f->accel_input_us=t;
    f->accel_x=ax;f->accel_y=ay;f->accel_variance=variance;f->accepted_accel++;
    return ODOM_OK;
}
OdomResult OdomEKF_FourWheels(OdomEKF *f,uint64_t t,const float speed[4],const float variance[4]){
    OdomResult rc;OdomEKF a;float H[2][N]={{0}},z[2]={0},R[2][2]={{0}};
    float predicted,residual,scale,side,diff,weights[4];unsigned i;uint8_t accepted=0,mask=0,zero=1;
    if(!f||!speed||!variance||!f->initialized)return ODOM_INVALID;
    for(i=0;i<4;i++)if(!finite_number(speed[i])||fabsf(speed[i])>f->config.max_speed_mps||
       !positive(variance[i])||variance[i]>100)return ODOM_INVALID;
    for(i=0;i<4;i++)if(speed[i]!=0.0f)zero=0;
    if(!f->have_accel)return OdomEKF_Wheels(f,t,.5f*(speed[0]+speed[1]),.5f*(speed[2]+speed[3]),
            .5f*(variance[0]+variance[1]),.5f*(variance[2]+variance[3]),.0002f);
    if(f->seen_wheel&&t<=f->wheel_input_us)return ODOM_TIME_ORDER;
    rc=OdomEKF_Predict(f,t);if(rc!=ODOM_OK)return rc;
    f->seen_wheel=1;f->wheel_input_us=t;a=*f;
    /* Compute every residual against the SAME prior, avoiding first-wheel bias.
     * A discrepancy is evidence of inconsistency, not proof of which sensor failed. */
    for(i=0;i<4;i++){
        side=(i<2?-.5f:.5f)*f->config.track_m;
        predicted=f->x[ODOM_V]+side*f->x[ODOM_W];residual=speed[i]-predicted;
        diff=speed[i]-speed[i^1u];
        scale=2*variance[i]+.25f*diff*diff+.0004f;
        if(f->have_wheel&&f->have_gyro){
            float innovation=scale+f->p[ODOM_V][ODOM_V]+side*side*f->p[ODOM_W][ODOM_W]+
                             2*side*f->p[ODOM_V][ODOM_W];
            float excess=residual*residual/(9*innovation);
            if(excess>1){scale*=fminf(excess,100.0f);mask|=(uint8_t)(1u<<i);}
        }
        weights[i]=scale;
    }
    /* Do not count the same zero-wheel data twice. Collapse that group into
     * one (v,omega) observation: precise shared translation quantisation,
     * conservative angular uncertainty. Genuine residual disagreement keeps
     * the original robust four-wheel path instead of forcing standstill. */
    zero=(uint8_t)(zero&&!mask);
    if(zero){
        H[0][ODOM_V]=1;H[1][ODOM_W]=1;
        R[0][0]=fmaxf(1e-8f,.25f*(variance[0]+variance[1]+variance[2]+variance[3]));
        R[1][1]=.25f*(weights[0]+weights[1]+weights[2]+weights[3])/(f->config.track_m*f->config.track_m);
        rc=correct(&a,2,H,z,R,f->config.wheel_nis_limit);
        if(rc==ODOM_NUMERIC){f->continuity_lost=1;return rc;}
        if(rc==ODOM_OK)accepted=15;
    }else for(i=0;i<4;i++){
        memset(H,0,sizeof(H));H[0][ODOM_V]=1;H[0][ODOM_W]=(i<2?-.5f:.5f)*f->config.track_m;
        z[0]=speed[i];R[0][0]=weights[i];rc=correct(&a,1,H,z,R,f->config.wheel_nis_limit);
        if(rc==ODOM_NUMERIC){f->continuity_lost=1;return rc;}
        if(rc==ODOM_OK)accepted|=(uint8_t)(1u<<i);
    }
    /* Never turn a one-sided wheel result into a fresh complete observation. */
    if((accepted&3)==0||(accepted&12)==0){f->rejected++;return ODOM_OUTLIER;}
    a.slip_mask=mask;if(mask)a.wheel_downweighted++;
    /* Nonholonomic lateral velocity is a SOFT constraint for skid steering.
     * During turning/disagreement loosen it rather than forcing side slip to zero. */
    memset(H,0,sizeof(H));memset(R,0,sizeof(R));z[0]=z[1]=0;
    H[0][ODOM_VY]=1;
    /* Nonholonomic model constraint, not a second copy of encoder v.
     * Do not use this branch to learn accelerometer bias or zero yaw. */
    R[0][0]=zero?fmaxf(1e-8f,.25f*(variance[0]+variance[1]+variance[2]+variance[3])):
                      .0025f+.04f*fabsf(a.x[ODOM_W])+(mask?.1f:0);
    rc=correct(&a,1,H,z,R,1000);
    if(rc==ODOM_NUMERIC){f->continuity_lost=1;return rc;}
    a.wheel_us=t;a.have_wheel=1;a.accepted_wheel++;posterior_path(&a,t);*f=a;return ODOM_OK;
}
OdomResult OdomEKF_Wheels(OdomEKF *f,uint64_t t,float l,float r,float vl,float vr,float cov) {
    float H[2][N]={{0}},z[2],R[2][2]={{0}},b;OdomResult result;
    if(!f||!f->initialized||!finite_number(l)||!finite_number(r)||
       fabsf(l)>f->config.max_speed_mps||fabsf(r)>f->config.max_speed_mps||
       !finite_number(vl)||!finite_number(vr)||vl<1.0e-8f||vr<1.0e-8f||vl>100||vr>100||
       !finite_number(cov)||cov*cov>=vl*vr)return ODOM_INVALID;
    b=f->config.track_m;z[0]=0.5f*(l+r);z[1]=(r-l)/b;
    if(fabsf(z[1])>f->config.max_rate_rads)return ODOM_INVALID;
    if(f->seen_wheel&&t<=f->wheel_input_us)return ODOM_TIME_ORDER;
    result=OdomEKF_Predict(f,t);if(result!=ODOM_OK)return result;
    /* 输入水位与有效新鲜度分开：拒绝的跳点也不允许重复灌入。 */
    f->seen_wheel=1;f->wheel_input_us=t;
    H[0][ODOM_V]=1;H[1][ODOM_W]=1;
    R[0][0]=0.25f*(vl+vr+2*cov);R[1][1]=(vl+vr-2*cov)/(b*b);
    R[0][1]=R[1][0]=(vr-vl)/(2*b);
    result=correct(f,2,H,z,R,f->config.wheel_nis_limit);
    if(result==ODOM_OK){f->wheel_us=t;f->have_wheel=1;f->accepted_wheel++;if(f->have_accel)posterior_path(f,t);}
    if(result==ODOM_NUMERIC)f->continuity_lost=1;
    return result;
}
OdomResult OdomEKF_Gyro(OdomEKF *f,uint64_t t,float gz,float variance) {
    float H[2][N]={{0,0,0,0,1,1},{0,0,0,0,0,0}};
    float z[2]={0},R[2][2]={{0}};OdomResult result;
    if(!f||!f->initialized||!finite_number(gz)||fabsf(gz)>f->config.max_rate_rads+1.0f||
       !finite_number(variance)||variance<1.0e-8f||variance>100.0f)return ODOM_INVALID;
    if(f->seen_gyro&&t<=f->gyro_input_us)return ODOM_TIME_ORDER;
    result=OdomEKF_Predict(f,t);if(result!=ODOM_OK)return result;
    f->seen_gyro=1;f->gyro_input_us=t;
    z[0]=gz;R[0][0]=variance;result=correct(f,1,H,z,R,f->config.gyro_nis_limit);
    if(result==ODOM_OK){f->gyro_us=t;f->have_gyro=1;f->accepted_gyro++;}
    if(result==ODOM_NUMERIC)f->continuity_lost=1;
    return result;
}
OdomResult OdomEKF_ZeroMotion(OdomEKF *f) {
    float H[2][N]={{0,0,0,1,0,0},{0,0,0,0,1,0}};
    float z[2]={0,0},R[2][2]={{0.000001f,0},{0,0.000001f}};
    OdomResult rc;
    if(!f||!f->initialized||!f->have_wheel||!f->have_gyro)return ODOM_INVALID;
    if(f->continuity_lost)return ODOM_GAP;
    rc=correct(f,2,H,z,R,f->config.wheel_nis_limit);
    if(rc==ODOM_OK&&f->have_accel&&f->time_us>=f->accel_us&&f->time_us-f->accel_us<=100000u){
        memset(H,0,sizeof(H));H[0][ODOM_VY]=1;R[0][0]=.000001f;
        rc=correct(f,1,H,z,R,25);
        if(rc==ODOM_OK){
            memset(H,0,sizeof(H));H[0][ODOM_BAX]=1;H[1][ODOM_BAY]=1;
            z[0]=f->accel_x;z[1]=f->accel_y;R[0][0]=R[1][1]=.01f;
            f->bias_learning=1;rc=correct(f,2,H,z,R,25);f->bias_learning=0;
        }
    }
    if(rc==ODOM_NUMERIC)f->continuity_lost=1;
    return rc;
}
OdomResult OdomEKF_Snapshot(const OdomEKF *f,uint64_t now,OdomSnapshot *o) {
    unsigned i;
    if(!f||!o||!f->initialized)return ODOM_INVALID;
    if(now<f->time_us)return ODOM_TIME_ORDER;
    memset(o,0,sizeof(*o));o->x_m=f->x[ODOM_X];o->y_m=f->x[ODOM_Y];o->yaw_rad=f->x[ODOM_YAW];
    o->speed_mps=f->x[ODOM_V];o->rate_rads=f->x[ODOM_W];o->bias_rads=f->x[ODOM_BIAS];
    o->path_m=f->path_m;o->displacement_m=sqrtf(o->x_m*o->x_m+o->y_m*o->y_m);
    o->lateral_mps=f->x[ODOM_VY];o->accel_bias_x=f->x[ODOM_BAX];o->accel_bias_y=f->x[ODOM_BAY];
    o->inertial_active=f->have_accel;o->slip_mask=f->slip_mask;
    o->time_us=f->time_us;o->epoch=f->epoch;o->continuity_lost=f->continuity_lost;
    for(i=0;i<N;i++)o->variance[i]=f->p[i][i];
    o->valid=!f->continuity_lost&&f->have_wheel&&f->have_gyro&&
        now-f->wheel_us<=f->config.sensor_timeout_us&&now-f->gyro_us<=f->config.sensor_timeout_us&&
        (!f->have_accel||now-f->accel_us<=f->config.sensor_timeout_us);
    return ODOM_OK;
}
OdomResult OdomEKF_RpmToMps(float rpm,float diameter,float ratio,int sign,float *out) {
    float value;
    if(!out||!finite_number(rpm)||fabsf(rpm)>6000||diameter<0.02f||diameter>2||
       ratio<1||ratio>1000||!finite_number(diameter)||!finite_number(ratio)||(sign!=1&&sign!=-1))return ODOM_INVALID;
    value=rpm*PI*diameter/(60.0f*ratio)*(float)sign;*out=value;return ODOM_OK;
}
OdomResult OdomEncoder_Update(OdomEncoder *e,uint64_t t,uint64_t epoch,int32_t position,
                              float diameter,float ratio,int sign,float max_speed,
                              uint32_t max_interval,float *delta,float *speed) {
    uint32_t raw;int64_t counts;float distance,velocity,unused;
    if(!e||!delta||!speed||!positive(max_speed)||max_speed>10||max_interval<1000u||max_interval>500000u||
       OdomEKF_RpmToMps(0,diameter,ratio,sign,&unused)!=ODOM_OK)return ODOM_INVALID;
    if(e->initialized&&t<=e->time_us)return ODOM_TIME_ORDER;
    if(!e->initialized||epoch!=e->driver_epoch){
        e->position=position;e->time_us=t;e->driver_epoch=epoch;e->initialized=1;return ODOM_BASELINE;
    }
    /* uint32模减后显式转int64，既不触发signed overflow，也不依赖超界转int32行为。 */
    raw=(uint32_t)position-(uint32_t)e->position;
    counts=raw<=0x7FFFFFFFu?(int64_t)raw:(int64_t)raw-4294967296ll;
    distance=(float)counts*(PI*diameter/(51200.0f*ratio))*(float)sign;
    velocity=distance/((float)(t-e->time_us)*1.0e-6f);
    /* 断段/不可能的位置跳变只重建差分基准；不输出假距离，调用者须使EKF断段。 */
    if(t-e->time_us>max_interval||!finite_number(velocity)||fabsf(velocity)>max_speed){
        e->position=position;e->time_us=t;return ODOM_GAP;
    }
    e->position=position;e->time_us=t;*delta=distance;*speed=velocity;return ODOM_OK;
}
