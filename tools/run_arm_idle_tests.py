"""Run the actual ArmLink RTOS task until its first delay; no board IO."""
from pathlib import Path
import argparse,json,subprocess,sys,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R1
p=argparse.ArgumentParser();p.add_argument('--source',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
r=Path(__file__).resolve().parents[1];proj=r/'F407Project';o=a.out.resolve();o.mkdir(parents=True,exist_ok=True)
(o/'vehicle_app.c').write_bytes((a.source or proj/'Core/Src/vehicle_app.c').read_bytes())
s=(proj/'Tests/drive_profile_test.c').read_text('utf8')
f='static volatile unsigned backend_probe,storage_calls,process_calls;\n'+s.split('int main(void)',1)[0]
f=f.replace('memset(s,0,sizeof(*s));}', 'memset(s,0,sizeof(*s));s->backend=(uint8_t)backend_probe;storage_calls++;}')
f+='int main(void){(void)response_size;(void)echo_enabled;(void)raw_size;(void)command;test_ms=1234;arm_task(0);return 0;}\nIWDG_HandleTypeDef hiwdg;'+s.split('IWDG_HandleTypeDef hiwdg;',1)[1]
f=f.replace('void ArmLink_Process(void){}','void ArmLink_Process(void){process_calls++;}')
f=f.replace('void vTaskDelayUntil(', '__attribute__((noinline)) void vTaskDelayUntil(')
f=f.replace('(void)t;(void)p;}','(void)t;process_calls+=(p==0?1:0);}')
(o/'fixture.c').write_text(f,encoding='utf8')
incs=[o,proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
incs += [proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
rows=[]
for enabled in (0,1):
 axf=o/f'arm_schedule_{enabled}.axf'
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',f'-DAPP_ARM_INTERFACE_ENABLED={enabled}',*['-I'+str(x) for x in incs],str(o/'fixture.c'),'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);assert cp.returncode==0 and 'warning:' not in (cp.stdout+cp.stderr).lower(),cp.stdout+cp.stderr
 with axf.open('rb') as stream:
  elf=ELFFile(stream);segments=[(seg['p_vaddr'],seg.data()) for seg in elf.iter_segments() if seg['p_type']=='PT_LOAD' and seg['p_filesz']];symbols={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
 for mode in (0,1,2):
  for backend in (0,1,2,3):
   u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
   for base,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(base,size)
   for addr,data in segments:u.mem_write(addr,data)
   u.mem_write(symbols['backend_probe'],struct.pack('<I',backend));u.mem_write(symbols['mode'],bytes([mode]));delay=[]
   def stop(uc,addr,size,data):
    if addr==(symbols['vTaskDelayUntil']&~1):delay.append(uc.reg_read(UC_ARM_REG_R1));uc.emu_stop()
   u.hook_add(UC_HOOK_CODE,stop);u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=1000000)
   read=lambda name:int.from_bytes(u.mem_read(symbols[name],4),'little')
   active=bool(enabled or backend==3);expected=1 if active and mode==1 else 10
   beat=int.from_bytes(u.mem_read(symbols['beats']+8,4),'little')
   ok=delay==[expected] and read('process_calls')==int(active) and read('storage_calls')==(0 if enabled else 1) and beat==1234
   rows.append(dict(enabled=enabled,mode=mode,backend=backend,delay=delay,expected=expected,process=read('process_calls'),storage_reads=read('storage_calls'),heartbeat=beat,passed=ok))
(o/'results.json').write_text(json.dumps(rows,indent=2),encoding='utf8')
print('ARM_IDLE_SCHEDULE cases='+str(len(rows))+' failures='+str(sum(not x['passed'] for x in rows))+' physical_IO=0')
sys.exit(any(not x['passed'] for x in rows))
