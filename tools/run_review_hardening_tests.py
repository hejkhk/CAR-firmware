"""ARMCC + Unicorn: production I2C bus-clear, odometry rejection and CAN scheduling; no hardware."""
from pathlib import Path
import argparse, json, subprocess, sys
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
r=a.root.resolve();t=Path(__file__).resolve().parents[1];o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
incs=[proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc',r/'103wit/Core/Inc',proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
rows=[]
for name in ('i2c','recovery','odom','can'):
 src=t/'tools/fixtures'/('review_hardening_'+name+'.c');extra=[]
 if name=='i2c' and not (r/'103wit/Core/Inc/i2c_bus_clear.h').exists():
  rows.append(dict(test=name,result=1,output='I2C_BUS_CLEAR_ABSENT',physical_IO=0));print('i2c I2C_BUS_CLEAR_ABSENT');continue
 if name=='recovery':
  imu=(r/'103wit/Core/Src/imu_vqf.cpp').read_text(encoding='utf8')
  begin=imu.index('    if (g_io_state == IMU_IO_ERROR)');brace=imu.index('{',begin);depth=1;end=brace+1
  while depth:
   depth+=(imu[end]=='{')-(imu[end]=='}');end+=1
  # Keep baseline compilation meaningful even though its branch has no recovery calls.
  prefix=(t/'tools/fixtures/review_hardening_recovery_prefix.c').read_text(encoding='utf8')
  src=o/'recovery.c';src.write_text(prefix+'\nstatic void process(void){uint32_t now=0;(void)now;(void)HAL_GetTick;(void)recoverI2cBus;(void)g_i2c_recovery_ms;(void)g_i2c_recovery_seen;\n'+imu[begin:end]+'\n}\n'+(t/'tools/fixtures/review_hardening_recovery_tail.c').read_text(encoding='utf8'),encoding='utf8')
 if name=='odom':extra=[proj/'Core/Src/odometry_ekf.c']
 if name=='can':
  raw=(proj/'Tests/drive_profile_test.c').read_text(encoding='utf8')
  prefix=raw.split('int main(void)',1)[0].replace('static unsigned speed_calls','static unsigned diff_calls;static unsigned speed_calls')
  prefix=prefix.replace('(void)l;(void)r;(void)a;return MOTOR_CAN_OK;','diff_calls++;(void)l;(void)r;(void)a;return MOTOR_CAN_OK;')
  s=prefix+src.read_text(encoding='utf8')+raw[raw.index('IWDG_HandleTypeDef hiwdg;'):];src=o/'can.c';src.write_text(s,encoding='utf8')
 axf=o/(name+'.axf');cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(src),*[str(x) for x in extra],'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);row=dict(test=name,command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
 if cp.returncode or 'warning:' in row['compile_output'].lower():row['result']=2;print(row['compile_output']);rows.append(row);continue
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
 with axf.open('rb') as f:
  elf=ELFFile(f)
  for seg in elf.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(syms['main']|1,0x30000000,count=10000000)
 row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(syms['tests_run'],4),'little'),failure_line=int.from_bytes(u.mem_read(syms['failure_line'],4),'little') if 'failure_line' in syms else u.reg_read(UC_ARM_REG_R0))
 rows.append(row);print(name,'result',row['result'],'assertions',row['assertions'],'line',row['failure_line'],'physical_IO=0')
(o/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
sys.exit(any(x['result'] or not x.get('returned',False) for x in rows))
