"""Compile/run production NEC decoder and VehicleApp IR gates on ARM, no board IO."""
from pathlib import Path
import argparse,json,subprocess,sys
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True)
a=p.parse_args();root=a.root.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
test_root=Path(__file__).resolve().parents[1];proj=root/'F407Project'
if not (proj/'Core/Src/ir_remote.c').exists():
 print('IR_FEATURE_ABSENT: decoder/receiver and control integration not present');sys.exit(1)
includes=[proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
src=(proj/'Tests/drive_profile_test.c').read_text('utf8')
prefix=src.split('int main(void)',1)[0]
prefix=prefix.replace('return 1;}\nvoid VehicleStorage_GetStatus','return test_boot;}\nvoid VehicleStorage_GetStatus')
prefix=prefix.replace('memset(s,0,sizeof(*s));','memset(s,0,sizeof(*s));s->busy=test_storage_busy;')
prefix=prefix.replace('bool MotorCAN_RecoveryReady(void){return true;}','bool MotorCAN_RecoveryReady(void){return test_bus_ready;}')
fixture=(test_root/'tools/fixtures/ir_vehicle_control.c').read_text('utf8')
declarations,body=fixture.split('static void reset_ir',1)
vehicle='#include <stdint.h>\n'+declarations+prefix+'static void reset_ir'+body+src[src.index('IWDG_HandleTypeDef hiwdg;'):]
(out/'vehicle.c').write_text(vehicle,'utf8')
rows=[]
for name,source in [('decoder',test_root/'F407Project/Tests/ir_remote_test.c'),('vehicle',out/'vehicle.c'),('port',test_root/'F407Project/Tests/ir_receiver_test.c')]:
 axf=out/(name+'.axf');cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in includes],str(source),'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=out,capture_output=True,text=True)
 row=dict(test=name,command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=False)
 if cp.returncode or 'warning:' in row['compile_output'].lower():
  print(row['compile_output']);rows.append(row);break
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
 with axf.open('rb') as f:
  e=ELFFile(f)
  for seg in e.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  syms={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
 u.emu_start(syms['main']|1,0x30000000,count=100000000)
 row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(syms['tests_run'],4),'little'))
 rows.append(row);print('IR_'+name.upper(),'assertions='+str(row['assertions']),'result='+str(row['result']),'physical_IO=0')
(out/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')
sys.exit(0 if len(rows)==3 and all(x.get('result',-1)==0 and x.get('returned') for x in rows) else 1)
