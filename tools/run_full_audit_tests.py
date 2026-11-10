"""Execute actual VehicleApp control/config branches under interrupt injection; no physical IO."""
from pathlib import Path
import argparse,subprocess,json,sys,os,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();t=Path(__file__).resolve().parents[1];o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
src=(proj/'Tests/drive_profile_test.c').read_text(encoding='utf8')
prefix=src.split('int main(void)',1)[0]
prefix=prefix.replace('#define taskENTER_CRITICAL() ((void)0)', '#define taskENTER_CRITICAL() audit_enter()').replace('#define taskEXIT_CRITICAL() ((void)0)', '#define taskEXIT_CRITICAL() audit_exit()')
prefix=prefix.replace('(void)e;return fail_enable?', 'audit_enables++;(void)e;return fail_enable?')
prefix=prefix.replace('MotorCAN_Result_t Chassis_ClearFaults(void){return', 'MotorCAN_Result_t Chassis_ClearFaults(void){if(audit_preempt){audit_preempt=0;audit_injected++;VehicleApp_Stop();}audit_clears++;return')

tail=src[src.index('IWDG_HandleTypeDef hiwdg;'):]
fixture='static unsigned audit_preempt,audit_injected,audit_critical,audit_drain,audit_enables,audit_clears;\nstatic void audit_enter(void);static void audit_exit(void);\n'+prefix+(t/'tools/fixtures/full_audit_control.c').read_text(encoding='utf8')+tail
(o/'state_fixture.c').write_text(fixture,encoding='utf8')
incs=[o,proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
axf=o/'state.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(o/'state_fixture.c'),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode:print(row['compile_output']);sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for seg in e.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 symbols={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=100000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(symbols['tests_run'],4),'little'),cases=dict(zip(['stop_during_velocity','enable_atomic_gate','invalid_telemetry_no_mutation','drained_stop_velocity','drained_stop_enable','drained_stop_wheels','enable_dispatch_stop','legacy_stop_gate','clear_dispatch_stop'],struct.unpack('<9I',u.mem_read(symbols['audit_cases'],36)))))
(o/'results.json').write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding='utf8')
print('FULL_AUDIT_CONTROL failures='+str(row['result'])+' assertions='+str(row['assertions'])+' cases='+json.dumps(row['cases'],separators=(',',':'))+' physical_IO=0')
sys.exit(bool(row['result'] or not row['returned'] or 'warning:' in row['compile_output'].lower()))
