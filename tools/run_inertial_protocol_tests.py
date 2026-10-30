from pathlib import Path
import sys,subprocess,json,struct,os
ROOT=Path(sys.argv[1]).resolve()
OUT=Path(sys.argv[2]).resolve();OUT.mkdir(parents=True,exist_ok=True)
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
rows=[]
def arm(name,project,prefix,body,nobs):
    family='F1' if project=='103arm' else 'F4'
    p=ROOT/project
    incs=[p/'Core/Inc',p/'Core/Src',ROOT/'F407Project/Core/Inc',ROOT/'F407Project/Core/Src',ROOT/'F407Project/TimeSync',
          p/f'Drivers/STM32{family}xx_HAL_Driver/Inc',p/'Drivers/CMSIS/Include',p/f'Drivers/CMSIS/Device/ST/STM32{family}xx/Include',
          ROOT/'F407Project/Middlewares/Third_Party/FreeRTOS/Source/include',
          ROOT/'F407Project/Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',
          ROOT/'F407Project/USB_DEVICE/App',ROOT/'F407Project/USB_DEVICE/Target',
          ROOT/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Core/Inc',
          ROOT/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
    source=OUT/(name+'.c');source.write_text(prefix+body,encoding='utf-8')
    axf=OUT/(name+'.axf')
    cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3' if family=='F1' else '--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB' if family=='F1' else '-DSTM32F407xx',*['-I'+str(x) for x in incs],str(source),'-o',str(axf)]
    cp=subprocess.run(cmd,cwd=OUT,capture_output=True,text=True)
    assert cp.returncode==0,cp.stdout+cp.stderr
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    for a,n in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(a,n)
    with axf.open('rb') as f:
        elf=ELFFile(f)
        for seg in elf.iter_segments():
            if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
        syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
    u.emu_start(syms['main']|1,0x30000000,count=100000000)
    assert u.reg_read(UC_ARM_REG_PC)==0x30000000
    count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little');rc=u.reg_read(UC_ARM_REG_R0)
    observed=list(struct.unpack('<'+'I'*nobs,u.mem_read(syms['observed'],nobs*4)))
    row=dict(test=name,command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,
             input=str(ROOT/project),assertions=count,c_result=rc,observed=observed)
    rows.append(row);print(name,'ASSERTIONS',count,'CORRECTNESS_FAILURES',rc,'OBSERVED',observed,flush=True)
    return row
def prefix(path):return path.read_text(encoding='utf-8-sig').split('int main(void)',1)[0]

node_source=(ROOT/'103wit/Core/Src/module_gateway.c').read_text('utf8')
imu_source=(ROOT/'103wit/Core/Src/imu_vqf.cpp').read_text('utf8')
if 'if(sub==0x13u)' not in node_source:
 print('INERTIAL_PROTOCOL_ABSENT physical_IO=0');sys.exit(1)
begin=node_source.index('if(sub==0x13u)');end=node_source.index('return;',begin)+len('return;')
block=node_source[begin:end]+'\n}'
begin=imu_source.index('    {\n        float cr=std::cos(roll)');end=imu_source.index('    stabilizeTilt(',begin)
tilt=imu_source[begin:end].replace('std::cos(', 'cosf(').replace('std::sin(', 'sinf(').replace('std::fabs(', 'fabsf(')
node=arm('inertial_node_packet','F407Project',r'''
#include <stdint.h>
#include <math.h>
#include <string.h>
#define GW_STATUS_OK 0
#define GW_RSP_JY901B 0x90
volatile unsigned tests_run,failures,observed[6];
#define CHECK(x) do{tests_run++;if(!(x))failures++;}while(0)
static struct {uint8_t addr7;uint32_t sample_count;uint64_t sample_time_us;float quat_wxyz[4],roll_rad,pitch_rad,yaw_rad,yaw_unwrapped_rad,nav_yaw_rads,gyr_rads[3],level_acc_mps2[3],acc_mps2[3];} status,g_status;
static uint8_t rsp[232],captured[232],flags=3,seq=1;static unsigned i;static uint16_t length;
static void wr_u32_le(uint8_t *p,uint32_t v){memcpy(p,&v,4);}
static void wr_u64_le(uint8_t *p,uint64_t v){memcpy(p,&v,8);}
static void wr_f32_le(uint8_t *p,float v){memcpy(p,&v,4);}
static void send_frame(uint8_t c,uint8_t s,const uint8_t *p,uint16_t n){(void)c;(void)s;memcpy(captured,p,n);length=n;}
static void generate(uint8_t sub){'''+block+r'''
}
static void level(float roll,float pitch){'''+tilt+r'''
}
''',r'''
int main(void){
 float f,roll=.13f,pitch=-.19f,cr=cosf(roll),sr=sinf(roll),cp=cosf(pitch),sp=sinf(pitch);uint64_t t;
 status.addr7=0x50;status.sample_count=123;status.sample_time_us=7654321;status.quat_wxyz[0]=1;
 status.gyr_rads[0]=.1f;status.gyr_rads[1]=-.2f;status.gyr_rads[2]=.3f;status.nav_yaw_rads=.3f;
 status.level_acc_mps2[0]=.4f;status.level_acc_mps2[1]=-.5f;status.level_acc_mps2[2]=.6f;
 generate(0x13);CHECK(length==72&&captured[1]==0x13);
 memcpy(&t,captured+8,8);CHECK(t==7654321);memcpy(&f,captured+48,4);CHECK(f==.3f);
 memcpy(&f,captured+52,4);CHECK(f==.1f);memcpy(&f,captured+56,4);CHECK(f==-.2f);
 memcpy(&f,captured+60,4);CHECK(f==.4f);memcpy(&f,captured+64,4);CHECK(f==-.5f);
 memcpy(&f,captured+68,4);CHECK(f==.6f);
 /* Rotate known level acceleration + gravity into sensor frame, then run production removal. */
 g_status.acc_mps2[0]=cp*.4f-sp*9.80665f;
 g_status.acc_mps2[1]=sr*sp*.4f+cr*(-.3f)+sr*cp*9.80665f;
 g_status.acc_mps2[2]=cr*sp*.4f-sr*(-.3f)+cr*cp*9.80665f;
 g_status.gyr_rads[1]=sr*cp*.5f;g_status.gyr_rads[2]=cr*cp*.5f;
 level(roll,pitch);CHECK(fabsf(g_status.nav_yaw_rads-.5f)<.00001f);
 CHECK(fabsf(g_status.level_acc_mps2[0]-.4f)<.00001f);
 CHECK(fabsf(g_status.level_acc_mps2[1]+.3f)<.00001f);
 CHECK(fabsf(g_status.level_acc_mps2[2])<.00001f);
 g_status.acc_mps2[0]=-sp*9.80665f;g_status.acc_mps2[1]=sr*cp*9.80665f;g_status.acc_mps2[2]=cr*cp*9.80665f;
 level(roll,pitch);CHECK(fabsf(g_status.level_acc_mps2[0])+fabsf(g_status.level_acc_mps2[1])+fabsf(g_status.level_acc_mps2[2])<.00001f);
 observed[0]=length;return failures;
}
''',6)
# Actual production link parser, not a reimplementation.
prefix_text=prefix(ROOT/'F407Project/Tests/sync_lifetime_test.c')
prefix_text=prefix_text.replace('#include "../Core/Src/f103_link.c"','#include "f103_link.c"').replace('#include "../TimeSync/pps_core.c"','#include "pps_core.c"')
link=arm('inertial_link_packet','F407Project',prefix_text,r'''
volatile unsigned observed[6];
int main(void){
 uint8_t p[232]={0};ProtocolMessage m;
 g_f103_compatible=1;g_f103_boot_id=42;g_f103_capabilities=0x1FFF;
 g_sync_valid=1;g_clock_offset_us=5000;g_have_f103_epoch_sample=0;
 p[1]=0x13;p[2]=7;wr_u32(p+4,1);wr_u64(p+8,1000000);wr_f32(p+16,1);
 wr_f32(p+48,.3f);wr_f32(p+52,.1f);wr_f32(p+56,-.2f);wr_f32(p+60,.4f);wr_f32(p+64,-.5f);wr_f32(p+68,.6f);
 update_pose(p,71,1000000);CHECK(!g_pose_payload_valid);
 update_pose(p,72,1000000);CHECK(g_pose_payload_valid&&g_pose.accel_valid&&g_pose.compact_only);
 CHECK(!g_full_valid&&g_pose.f407_sample_time_us==995000);
 CHECK(g_pose.level_acc_mps2[0]==.4f&&g_pose.level_acc_mps2[1]==-.5f&&g_pose.level_acc_mps2[2]==.6f);
 CHECK(g_pose.gyro_rads[0]==.1f&&g_pose.gyro_rads[1]==-.2f&&g_pose.gyro_rads[2]==.3f);
 memset(&m,0,sizeof(m));m.cmd=RSP_JY901B;m.len=72;m.payload[1]=0x13;g_pose_query_sub=0x13;
 CHECK(uart_message_matches_transaction(TXN_POSE,&m));m.len=52;CHECK(!uart_message_matches_transaction(TXN_POSE,&m));
 memset(p,0,232);p[1]=SUB_VQF_GET;p[2]=3;wr_u32(p+8,2);wr_u64(p+120,1010000);
 update_pose(p,232,1010000);CHECK(g_full_valid&&!g_pose.accel_valid&&!g_pose.compact_only);
 CHECK(g_full_pose.sample_count==2);
 memset(p,0,232);p[1]=0x13;p[2]=3;wr_u32(p+4,3);wr_u64(p+8,1020000);
 update_pose(p,72,1020000);CHECK(g_pose.accel_valid&&g_full_pose.sample_count==2&&g_full_payload[1]==SUB_VQF_GET);
 clear_pose_cache();CHECK(!g_full_valid&&!g_pose_payload_valid);
 observed[0]=g_pose.sample_count;CHECK(unexpected_stub_calls==0);return 0;
}
''',6)
(OUT/'results.json').write_text(json.dumps(rows,indent=2),encoding='utf8')
print('INERTIAL_PROTOCOL',len(rows),'FAILURES',sum(bool(r['c_result']) for r in rows),'physical_IO=0')
sys.exit(bool(any(r['c_result'] or 'warning:' in r['compile_output'].lower() for r in rows)))
