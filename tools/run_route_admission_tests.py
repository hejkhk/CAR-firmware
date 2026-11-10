"""Exercise actual VehicleApp route admission, STOP interleaving and lease expiry in ARM."""
from pathlib import Path
import argparse,json,subprocess,sys,re,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--source',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
source=(a.source or proj/'Core/Src/vehicle_app.c').read_text('utf8')
# Replace only standalone fixture dependency stubs; all actual route command/task branches remain byte-identical.
source=re.sub(r'^__weak .*Route_(Configure|Start|Stop|Step)\(.*\}\n','',source,flags=re.M)
source=re.sub(r'^__weak uint8_t Odometry_RouteReady.*\n','',source,flags=re.M)
source='uint8_t Odometry_RouteReady(uint64_t epoch){return epoch==1&&wi_profile_ready;}\n'+source
source=source.replace('(void)o;(void)why;return 0;','memset(o,0,sizeof(*o));o->valid=wi_pose_valid;o->epoch=1;o->time_us=VehicleTime_NowUs();*why=1;return 1;')
(o/'vehicle_app.c').write_text('#include <string.h>\n'+source,encoding='utf8')
fixture=(proj/'Tests/drive_profile_test.c').read_text('utf8').split('int main(void)',1)[0]
fixture=fixture.replace('#define taskENTER_CRITICAL() ((void)0)','#define taskENTER_CRITICAL() wi_enter()')
fixture='static unsigned wi_inject,wi_pose_valid=1,wi_profile_ready=1;static void wi_enter(void);\n'+fixture+'\nstatic void wi_enter(void){unsigned n=wi_inject;wi_inject=0;if(n==1)VehicleApp_Stop();else if(n==2)wi_profile_ready=0;else if(n==3)route.state=ROUTE_RUNNING;}\n'+(r/'tools/fixtures/route_admission.c').read_text('utf8').replace('int main(void)','static int legacy_main(void)')+'\n'+(r/'tools/fixtures/route_review.c').read_text('utf8')
original=(proj/'Tests/drive_profile_test.c').read_text('utf8')
fixture+=original.split('IWDG_HandleTypeDef hiwdg;',1)[1]
(o/'fixture.c').write_text(fixture,encoding='utf8')
incs=[o,proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
axf=o/'admission.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(o/'fixture.c'),str(proj/'Core/Src/route_control.c'),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True,errors='replace');row=dict(command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode or 'warning:' in row['compile_output'].lower():print(row['compile_output']);sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for seg in e.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 sy={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sy['main']|1,0x30000000,count=100000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,cases=list(struct.unpack('<11I',u.mem_read(sy['review_cases'],44))),assertions=int.from_bytes(u.mem_read(sy['tests_run'],4),'little'))
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8');print('ROUTE_ADMISSION_ARM assertions={assertions} result={result} returned={returned} cases={cases} physical_IO=0'.format(**row));sys.exit(bool(row['result'] or not row['returned']))
