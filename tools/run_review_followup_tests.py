"""Run production ARM control/CAN follow-up fixtures; uses the existing ARMCC/Unicorn harness model."""
from pathlib import Path
import argparse, json, subprocess, sys, struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);parser.add_argument('--out',type=Path,required=True)
a=parser.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);t=Path(__file__).resolve().parent;proj=r/'F407Project';rows=[]
for name,count in [('control',35),('can',13)]:
 if name=='control':
  old=(r/'F407Project/Tests/drive_profile_test.c').read_text(encoding='utf8');prefix=old.split('int main(void)',1)[0]
  prefix=prefix.replace('uint32_t HAL_GetTick(void){return test_ms;}', 'uint32_t HAL_GetTick(void){if(follow_tick&&!__get_PRIMASK()){follow_tick=0;follow_stop();}return test_ms;}')
  prefix=prefix.replace('uint8_t VehicleStorage_BootConfirmed(void){return 1;}', 'uint8_t VehicleStorage_BootConfirmed(void){if(follow_boot){follow_boot=0;follow_stop();}return 1;}')
  tail=old[old.index('IWDG_HandleTypeDef hiwdg;'):]
  # 只在生成副本插入确定性IRQ探针，保留生产分支与短临界区原样。
  probe=(proj/'Core/Src/vehicle_app.c').read_text(encoding='utf8')
  for old,addition in [('case 0x16:\n  if(n!=5||VW_U32(p+1)!=control_epoch)break;','follow_admission_hook(0x16,1);'),
                       ('if(p[45]!=0) break;','follow_admission_hook(0x22,1);'),
                       ('\n case 0x23:\n','follow_admission_hook(0x23,1);'),
                       ('\n case 0x25:\n','follow_admission_hook(0x25,1);')]:
   if probe.count(old)!=1:raise RuntimeError('production probe anchor changed: '+old)
   probe=probe.replace(old,old+addition)
  if probe.count('clear_requested=1;')!=1:raise RuntimeError('clear commit anchor changed')
  probe=probe.replace('clear_requested=1;','follow_admission_hook(0x16,2);clear_requested=1;')
  instrumented=o/'vehicle_app_probe.c';instrumented.write_text(probe,encoding='utf8')
  prefix=prefix.replace('#include "vehicle_app.c"','#include "'+instrumented.as_posix()+'"')
  prefix=prefix.replace('void ArmLink_Stop(void){}','void ArmLink_Stop(void){follow_arm_pending=0;}')
  for sub,old in [(0x22,'(void)t;(void)u;(void)d;(void)q;return 2;'),(0x23,'(void)m;return 2;'),(0x25,'(void)m;(void)p;(void)n;return 2;')]:
   args=old.split('return')[0]
   prefix=prefix.replace(old,args+'follow_arm_calls++;follow_admission_hook('+str(sub)+',2);if(!follow_arm_result)follow_arm_pending=1;return follow_arm_result;')
  prefix=prefix.replace('void MotorCAN_GetDiagnostics(MotorCAN_Diagnostics_t *p){','void MotorCAN_GetDiagnostics(MotorCAN_Diagnostics_t *p){if(follow_handler==4||follow_handler==0x14)follow_admission_hook(follow_handler,1);')
  prefix=prefix.replace('bool MotorCAN_RecoveryReady(void){return true;}','')
  prefix+='\nbool MotorCAN_RecoveryReady(void){follow_ready_mask=__get_PRIMASK();return follow_recovery_ready!=0;}\n'
  epoch_unlock=int('epoch-bound recovery acknowledgement' in probe)
  source='static unsigned follow_recovery_ready,follow_ready_mask;static const unsigned follow_epoch_unlock='+str(epoch_unlock)+';static unsigned follow_boot,follow_tick,follow_drain,follow_injected,follow_handler,follow_stage,follow_deferred,follow_arm_calls,follow_arm_pending,follow_arm_result,follow_mask_seen;static void follow_stop(void);static void follow_admission_hook(unsigned,unsigned);\n'+prefix+(t/'fixtures/review_followup_control.c').read_text(encoding='utf-8-sig')+tail
 else:
  old=(t/'fixtures/optimization_can.c').read_text(encoding='utf-8-sig');prefix=old.split('int main(void)',1)[0]
  prefix=prefix.replace('submitted++;masked=', 'last_fn=data[2];last_param=data[3];submitted++;masked=')
  prefix=prefix.replace('return no_mailbox?0:3;', 'return no_mailbox?0:free_mailboxes;')
  tail=old[old.index('HAL_StatusTypeDef HAL_CAN_ActivateNotification'):]
  tail=tail.replace('(void)h;return 0;}','(void)h;return error_flags;}',1)
  tail=tail.replace('HAL_CAN_Start(CAN_HandleTypeDef *h){(void)h;return HAL_OK;}', 'HAL_CAN_Start(CAN_HandleTypeDef *h){(void)h;restart_calls++;return HAL_OK;}')
  tail=tail.replace('(void)h;(void)m;return HAL_OK;}', '(void)h;(void)m;abort_calls++;return abort_fail?HAL_ERROR:HAL_OK;}')
  tail=tail.replace('uint32_t HAL_GetTick(void){return 100;}', 'uint32_t HAL_GetTick(void){return follow_ms;}')
  # 基线没有新API：只适配其实际旧谓词initialized && HAL LISTENING，供同一专项对照。
  ready='return MotorCAN_RecoveryReady();' if 'bool MotorCAN_RecoveryReady(void)' in (proj/'Core/Src/motor_can.c').read_text(encoding='utf8') else 'MotorCAN_Diagnostics_t d;MotorCAN_GetDiagnostics(&d);return d.initialized&&d.listening;'
  prefix+='\nstatic bool follow_ready(void){'+ready+'}\n'
  tail=tail.replace('return HAL_CAN_STATE_LISTENING;', 'return h->State;')
  source='static unsigned free_mailboxes,abort_calls,restart_calls,error_flags,last_fn,last_param,abort_fail,follow_ms;\n'+prefix+(t/'fixtures/review_followup_can.c').read_text(encoding='utf-8-sig')+tail
  source=source.replace('@ROOT@',r.as_posix())
 src=o/(name+'.c');src.write_text(source,encoding='utf8');axf=o/(name+'.axf')
 inc=[proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in inc],str(src),'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);row=dict(test=name,command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0);rows.append(row)
 if cp.returncode:print(row['compile_output'],flush=True);continue
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
 with axf.open('rb') as f:
  e=ELFFile(f)
  for seg in e.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  sym={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sym['main']|1,0x30000000,count=100000000)
 row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(sym['tests_run'],4),'little'),cases=list(struct.unpack('<'+str(count)+'I',u.mem_read(sym['follow_cases'],count*4))))
 print('FOLLOWUP_ARM',name,'cases='+str(row['cases']),'assertions='+str(row['assertions']),'result='+str(row['result']),'physical_IO=0',flush=True)
(o/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
raise SystemExit(int(any(x['compile_exit'] or x.get('result') or not x.get('returned') or 'warning:' in x['compile_output'].lower() for x in rows)))
