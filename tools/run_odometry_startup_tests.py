"""Real motor-CAN queue/echo readiness, live warm-up and authoritative handoff checks. No device IO."""
from pathlib import Path
import argparse,subprocess,json,sys,re,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project';t=Path(__file__).resolve().parents[1]
text=(r/'tools/fixtures/optimization_can.c').read_text(encoding='utf-8-sig').replace('@ROOT@',r.as_posix());prefix=text.split('int main(void)',1)[0];tail=text[text.index('HAL_StatusTypeDef HAL_CAN_ActivateNotification'):]
prefix=prefix.replace('uint8_t VehicleApp_OdometryEchoReady(void){return 1;}','')
app=(proj/'Core/Src/vehicle_app.c').read_text(encoding='utf8');m=re.search(r'uint8_t VehicleApp_OdometryEchoReady\(void\)\{[^}]*\}',app)
helper=m[0] if m else 'uint8_t VehicleApp_OdometryEchoReady(void){return !stop_latch&&!echo_dirty;}'
# Baseline caller has no readiness hook and ignores the test's policy state.
fixture='#include <stdint.h>\nstatic uint8_t echo_dirty,stop_latch;\n'+prefix+'\n'+helper+r'''
#include "odometry_live.h"
#include "vehicle_wire.h"
volatile unsigned startup_cases[9];
static void reset_can(void){
 handle.Instance=&instance;g_can=&handle;g_diag.initialized=1;g_tx_count=g_tx_head=g_tx_tail=0;
 g_tx_frame_in_flight=g_command_gap_valid=g_odometry_echo_restore=g_tx_echo_clear=0;
 echo_model=echo_debug=1;echo_dirty=1;stop_latch=0;memset(driver_echo,0,sizeof(driver_echo));
 read_replies=motion_commands=submitted=0;clock_step=0;test_us+=100000;
}
static unsigned debug_gate(unsigned stop){
 reset_can();echo_dirty=(uint8_t)!stop;stop_latch=(uint8_t)stop;
 CHECK(MotorCAN_QueueOdometry(1,123)!=MOTOR_CAN_OK);CHECK(g_tx_count==0);return 0;
}
static unsigned debug_order(void){
 unsigned i;uint8_t ids[4]={1,2,3,4};reset_can();
 CHECK(MotorCAN_SetCommandEcho(ids,4,true)==MOTOR_CAN_OK);echo_dirty=0;
 CHECK(MotorCAN_QueueOdometry(1,124)==MOTOR_CAN_OK&&g_tx_count==5);
 for(i=0;i<4;i++)CHECK(g_tx_queue[(g_tx_tail+i)%32].data[2]==0x6F);
 for(i=0;i<5;i++){MotorCAN_TryTransmit();HAL_CAN_TxMailbox0CompleteCallback(&handle);test_us+=2000;}
 CHECK(read_replies==1&&driver_echo[1]&&motion_commands==0);CHECK(masked&&published);return 0;
}
static uint8_t cfg[20];
static void setup_live(OdomLive *s,uint64_t now){unsigned i;memset(s,0,sizeof(*s));memset(cfg,0,20);cfg[0]=0x60;cfg[1]=1;cfg[2]=15;cfg[3]=1;VW_PF32(cfg+4,.23429f);VW_PF32(cfg+8,.065f);VW_PF32(cfg+12,1);for(i=0;i<4;i++)cfg[16+i]=1;(void)OdomLive_Configure(s,cfg,20,now);}
static void rpm(uint8_t *p,uint8_t a){p[0]=0xC5;p[1]=a;p[2]=0x29;p[3]=1;p[4]=0;p[5]=44;p[6]=(uint8_t)(0xC5+a+0x29+1+44);p[7]=0x5C;}
static unsigned warmup(unsigned mode){
 OdomLive s;uint64_t now,start=1000000;uint8_t a,p[8],seen=0;uint32_t serial;unsigned i;
 setup_live(&s,start);
 for(i=0;i<=600;i++){
  now=start+(uint64_t)i*5000;
  if(mode!=0&&mode!=3)OdomLive_Gyro(&s,now,77,0,now);
  a=OdomLive_Query(&s,now,&serial);
  if(a){OdomLive_QueryQueued(&s,a,serial,now);OdomLive_Tx(&s,a,serial,now);
   if(mode==0||mode==4||(mode==2&&a!=1)){rpm(p,a);OdomLive_Rx(&s,1,p,8,now);seen|=(uint8_t)(1u<<(a-1));}}
  OdomLive_Process(&s,now);
  if(i<600)CHECK(!s.ekf.continuity_lost);
 }
 if(mode==4){CHECK(s.snapshot.valid&&!s.ekf.continuity_lost&&seen==15);}
 else{CHECK(s.ekf.continuity_lost&&s.fault_latched&&!s.pending&&!s.count&&!s.snapshot.valid);
      CHECK(s.reason==((mode==0||mode==3)?OL_GYRO_MISSING:OL_CAN_TIMEOUT));if(mode==2)CHECK(seen==14);}
 return 0;
}
static unsigned deadline_identity(void){
 OdomLive s;uint64_t t=1000000;setup_live(&s,t);OdomLive_Process(&s,t+2999999);CHECK(!s.ekf.continuity_lost);
 cfg[3]=0;CHECK(OdomLive_Configure(&s,cfg,20,t+2999999));OdomLive_Process(&s,t+3000000);CHECK(s.ekf.continuity_lost&&s.reason==OL_GYRO_MISSING);
 cfg[3]=1;CHECK(OdomLive_Configure(&s,cfg,20,t+4000000));OdomLive_Process(&s,t+6999999);CHECK(!s.ekf.continuity_lost);
 OdomLive_Process(&s,t+7000000);CHECK(s.ekf.continuity_lost);return 0;
}
int main(void){
 startup_cases[0]=debug_gate(0);startup_cases[1]=debug_gate(1);startup_cases[2]=debug_order();
 startup_cases[3]=warmup(0);startup_cases[4]=warmup(1);startup_cases[5]=warmup(2);startup_cases[6]=warmup(3);startup_cases[7]=deadline_identity();startup_cases[8]=warmup(4);
 {unsigned i,n=0;for(i=0;i<9;i++)if(startup_cases[i])n++;return n;}
}
'''+tail
(o/'startup.c').write_text(fixture,encoding='utf8')
incs=[proj/'Core/Inc',proj/'Core/Src',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
axf=o/'startup.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(o/'startup.c'),*[str(proj/'Core/Src'/n) for n in ['odometry_live.c','odometry_ekf.c','vehicle_wire.c']],'-o',str(axf)]
cp=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,production_echo_helper=bool(m),physical_IO=0)
if cp.returncode:print(row['compile_output']);(o/'results.json').write_text(json.dumps(row,indent=2));sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for seg in e.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 symbols={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=500000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,cases=dict(zip(['debug_dirty_gate','debug_stop_gate','debug_fifo_order','missing_gyro','missing_wheel','one_motor_offline','no_sources','rearm_deadline','healthy_sources'],struct.unpack('<9I',u.mem_read(symbols['startup_cases'],36)))))
line=[s for s in (r/'交接文档.md').read_text(encoding='utf8').splitlines() if s.startswith('当前NORMAL不是完全无CAN回复：')]
row['handoff_matches_rpm']=len(line)==1 and '带标签且未开始的0x29实际RPM读' in line[0] and '未开始的2A读' not in line[0]
(o/'results.json').write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding='utf8')
print('STARTUP_ARM_CASES=9 FAILURES='+str(row['result'])+'; HANDOFF_RPM='+str(int(row['handoff_matches_rpm']))+'; physical_IO=0')
sys.exit(bool(row['result'] or not row['returned'] or not row['handoff_matches_rpm'] or 'warning:' in row['compile_output'].lower()))
