"""Execute the actual RTOS odometry port with simulated queues/actual-RPM measurement devices, no board IO."""
from pathlib import Path
import argparse,json,subprocess,sys,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True)
if not (r/'F407Project/Core/Src/odometry_port.c').exists():
 print('ODOMETRY_LIVE_ABSENT firmware_producer=0 physical_IO=0');sys.exit(2)
proj=r/'F407Project';incs=[proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
axf=o/'live.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(Path(__file__).resolve().parents[3]/'F407Project/Tests/odometry_live_test.c'),str(proj/'Core/Src/odometry_live.c'),str(proj/'Core/Src/odometry_ekf.c'),str(proj/'Core/Src/vehicle_wire.c'),'-o',str(axf)]
module=(r/'103wit/Core/Src/module_gateway.c').read_text(encoding='utf8')
begin=module.index('if(sub==0x11u||sub==0x12u) {');end=module.index('return;',begin)+len('return;')
block=module[begin:end]+'\n}'
leaf=o/'leaf_packet.c'
leaf.write_text('''#include <stdint.h>
#include <string.h>
#include <math.h>
#define GW_STATUS_OK 0
#define GW_RSP_JY901B 0x90
static uint8_t rsp[232],captured[232],flags=3,seq=1;static unsigned i;static uint16_t length;
static struct {uint8_t addr7;uint32_t sample_count;uint64_t sample_time_us;float quat_wxyz[4],roll_rad,pitch_rad,yaw_rad,yaw_unwrapped_rad,gyro_scale[3];int16_t raw_gyr[3];} status;
static void wr_u32_le(uint8_t *p,uint32_t v){memcpy(p,&v,4);}
static void wr_u64_le(uint8_t *p,uint64_t v){memcpy(p,&v,8);}
static void wr_f32_le(uint8_t *p,float v){memcpy(p,&v,4);}
static void send_frame(uint8_t c,uint8_t s,const uint8_t *p,uint16_t n){(void)c;(void)s;memcpy(captured,p,n);length=n;}
static void generate(uint8_t sub){'''+block+'''
}
unsigned odometry_leaf_test(void){
 float gz;uint64_t t;uint8_t previous[48];
 status.addr7=0x50;status.sample_count=123;status.sample_time_us=7654321;status.quat_wxyz[0]=1;
 status.raw_gyr[2]=-200;status.gyro_scale[2]=1.25f;generate(0x11);
 if(length!=48||captured[1]!=0x11)return 1;memcpy(previous,captured,48);
 generate(0x12);if(length!=52||captured[1]!=0x12)return 2;
 captured[1]=0x11;if(memcmp(previous,captured,48))return 3;
 memcpy(&gz,captured+48,4);memcpy(&t,captured+8,8);
 if(fabsf(gz-(-.266316109f))>.000001f||t!=7654321)return 4;
 return 0;
}
''',encoding='utf8')
cmd.insert(-2,str(leaf))
cp=subprocess.run(cmd,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode or 'warning:' in row['compile_output'].lower():
 (o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8');print(row['compile_output']);sys.exit(1)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for s in e.iter_segments():
  if s['p_type']=='PT_LOAD' and s['p_filesz']:u.mem_write(s['p_vaddr'],s.data())
 symbols={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=2500000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(symbols['tests_run'],4),'little'),failure_line=int.from_bytes(u.mem_read(symbols['failure_line'],4),'little'))
count=int.from_bytes(u.mem_read(symbols['trace_count'],4),'little');payloads=bytes(u.mem_read(symbols['trace_payloads'],count*96));(o/'topic8.bin').write_bytes(payloads)
# Decode the actual C-serialized records through the production Python consumer/model.
sys.path.insert(0,str(r/'PC'));from odometry_live import decode;from odometry_recording import OdomRecording
model=OdomRecording();model.bind_connection(1);model.start(1_000_000)
for i in range(count):
 raw=payloads[i*96:(i+1)*96];now=struct.unpack_from('<Q',raw,28)[0]
 sample=decode(raw,1,42,0,now,now)
 if sample.valid:model.feed(sample,now)
row.update(recorded_distance_m=model.distance_m,recorded_x_m=model.dx_m,telemetry_records=count)
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8')
print('ODOMETRY_LIVE_ARM assertions={assertions} result={result} returned={returned} failure_line={failure_line} physical_IO=0'.format(**row))
print('CAN_RPM_IMU_EKF_TOPIC8_PC distance_m='+str(model.distance_m)+' x_m='+str(model.dx_m)+' records='+str(count))
sys.exit(0 if row['result']==0 and row['returned'] and model.distance_m>.5 else 1)
