"""Finite-difference Jacobian and actual ARM covariance propagation, no hardware."""
from pathlib import Path
import sys,subprocess,json,struct
import numpy as np
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
r=Path(__file__).resolve().parents[1];o=Path(sys.argv[1]).resolve();o.mkdir(parents=True,exist_ok=True)
def model(x,dt,acc):
 y=x.copy();h=x[2]+.5*x[4]*dt;c,s=np.cos(h),np.sin(h)
 mv=x[3]+.5*dt*(acc[0]-x[7]+x[4]*x[6]);my=x[6]+.5*dt*(acc[1]-x[8]-x[4]*x[3])
 y[0]+=dt*(mv*c-my*s);y[1]+=dt*(mv*s+my*c);y[2]+=x[4]*dt
 y[3]+=dt*(acc[0]-x[7]+x[4]*x[6]);y[6]+=dt*(acc[1]-x[8]-x[4]*x[3]);return y
def jacobian(x,dt,acc):
 h=x[2]+.5*x[4]*dt;c,s=np.cos(h),np.sin(h);half=.5*dt;y=model(x,dt,acc);dx,dy=y[:2]-x[:2];f=np.eye(9)
 f[0,2]=-dy;f[1,2]=dx;f[2,4]=dt
 f[0,3]=dt*(c+half*x[4]*s);f[1,3]=dt*(s-half*x[4]*c)
 f[0,6]=dt*(half*x[4]*c-s);f[1,6]=dt*(half*x[4]*s+c)
 f[0,4]=half*(-dy+dt*(x[6]*c+x[3]*s));f[1,4]=half*(dx+dt*(x[6]*s-x[3]*c))
 f[3,4]=dt*x[6];f[6,4]=-dt*x[3];f[3,6]=dt*x[4];f[6,3]=-dt*x[4]
 f[0,7]=-half*dt*c;f[1,7]=-half*dt*s;f[0,8]=half*dt*s;f[1,8]=-half*dt*c;f[3,7]=-dt;f[6,8]=-dt
 return f
def noise(x,dt):
 h=x[2]+.5*x[4]*dt;c,s=np.cos(h),np.sin(h);q=np.zeros((9,9))
 g=np.zeros(9);g[0]=.5*dt*c;g[1]=.5*dt*s;g[3]=1;q+=np.outer(g,g)*(.01+.04)*dt
 g=np.zeros(9);g[0]=-.25*x[3]*dt*dt*s;g[1]=.25*x[3]*dt*dt*c;g[2]=.5*dt;g[4]=1;q+=np.outer(g,g)*4*dt
 g=np.zeros(9);g[0]=-.5*dt*s;g[1]=.5*dt*c;g[6]=1;q+=np.outer(g,g)*.04*dt
 for k in (5,7,8):q[k,k]+=.00001*dt
 return q
rng=np.random.default_rng(103407);cases=[]
for _ in range(24):
 x=rng.uniform(-.3,.3,9);dt=int(rng.integers(5000,50000))/1e6;acc=rng.uniform(-.5,.5,2)
 f=jacobian(x,dt,acc);num=np.column_stack([(model(x+np.eye(9)[i]*1e-6,dt,acc)-model(x-np.eye(9)[i]*1e-6,dt,acc))/2e-6 for i in range(9)])
 np.testing.assert_allclose(f,num,atol=5e-10)
 a=rng.normal(size=(9,9))*.01;p=a@a.T+np.eye(9)*.01
 cases.append((x,dt,acc,p,model(x,dt,acc),f@p@f.T+noise(x,dt)))
def arr(x):return '{'+','.join(f'{v:.10e}f' for v in np.asarray(x).flatten())+'}'
rows=[]
for x,dt,a,p,y,q in cases:rows.append('{'+','.join([str(round(dt*1e6)),arr(x),arr(a),arr(p),arr(y),arr(q)])+'}')
source='''#include "odometry_ekf.h"
#include <math.h>
#include <string.h>
volatile unsigned tests_run,failure_line;
#define CHECK(x) do{tests_run++;if(!(x)){failure_line=__LINE__;return 1;}}while(0)
static const struct{unsigned us;float x[9],a[2],p[81],y[9],q[81];} cases[]={'''+','.join(rows)+'''};
int main(void){unsigned n,i,j;OdomEKF f;OdomConfig c={.23429f,1,10,1,4,.00001f,25,16,100000,250000};
for(n=0;n<24;n++){
CHECK(OdomEKF_Reset(&f,&c,1000000,1)==ODOM_OK);memcpy(f.x,cases[n].x,sizeof(f.x));memcpy(f.p,cases[n].p,sizeof(f.p));
f.have_wheel=f.have_gyro=f.have_accel=1;f.wheel_us=f.gyro_us=f.accel_us=1000000;
f.accel_x=cases[n].a[0];f.accel_y=cases[n].a[1];f.accel_variance=.04f;
CHECK(OdomEKF_Predict(&f,1000000+cases[n].us)==ODOM_OK);
for(i=0;i<9;i++){CHECK(fabsf(f.x[i]-cases[n].y[i])<2e-6f);for(j=0;j<9;j++)CHECK(fabsf(f.p[i][j]-cases[n].q[i*9+j])<2e-6f);}}
return 0;}
'''
p=o/'reference.c';p.write_text(source,encoding='utf8');axf=o/'reference.axf'
cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-I'+str(r/'F407Project/Core/Inc'),str(p),str(r/'F407Project/Core/Src/odometry_ekf.c'),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True);assert cp.returncode==0 and 'warning:' not in (cp.stdout+cp.stderr).lower(),cp.stdout+cp.stderr
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 elf=ELFFile(f)
 for seg in elf.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(syms['main']|1,0x30000000,count=100000000)
row=dict(command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(syms['tests_run'],4),'little'),failure_line=int.from_bytes(u.mem_read(syms['failure_line'],4),'little'),finite_difference_cases=24,physical_IO=0)
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8');print('INERTIAL_REFERENCE',json.dumps(row));sys.exit(bool(row['result'] or not row['returned']))
