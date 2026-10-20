from pathlib import Path
import subprocess,sys,json
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
R=Path(sys.argv[1]).resolve();O=Path(sys.argv[2]).resolve();O.mkdir(parents=True,exist_ok=True)
T=Path(__file__).resolve().parent;rows=[]
for name,folder in [('profile','F407Project'),('compact','F407Project'),('acks','F407Project')]:
 source=(R/('F407Project/Tests/drive_profile_test.c' if name=='profile' else 'F407Project/Tests/compact_pose_test.c')).read_text(encoding='utf-8')
 if name=='acks':
  original=(R/'F407Project/Tests/drive_profile_test.c').read_text(encoding='utf-8')
  source=original.split('int main(void)',1)[0]+original[original.index('IWDG_HandleTypeDef hiwdg;'):]
  source=source.replace('uint8_t F103Link_UsbFree(void){return 8;}','uint8_t F103Link_UsbFree(void){return (uint8_t)usb_space;}')
  source=source.replace('response_size=n;return 1;}','response_size=n;if(c==0xC0){ack_sent++;usb_space--;}return 1;}')
  source=source.replace('BaseType_t xQueuePeek(QueueHandle_t q,void *p,TickType_t n){(void)q;(void)p;(void)n;return pdFALSE;}',
   'BaseType_t xQueuePeek(QueueHandle_t q,void *p,TickType_t n){if(q!=(QueueHandle_t)1||!ack_pending)return pdFALSE;memset(p,0,sizeof(AppReply));((AppReply*)p)->n=2;return pdTRUE;}')
  source=source.replace('BaseType_t xQueueReceive(QueueHandle_t q,void *p,TickType_t n){(void)q;(void)p;(void)n;return pdFALSE;}',
   'BaseType_t xQueueReceive(QueueHandle_t q,void *p,TickType_t n){if(q!=(QueueHandle_t)1||!ack_pending)return pdFALSE;ack_pending--;return pdTRUE;}')
  source='static unsigned ack_pending,ack_sent,usb_space;\n'+source+(T/'fixtures/send_ack.c').read_text(encoding='utf8')
 src=O/(name+'.c');src.write_bytes(source.encode('utf-8'))
 fam='F1' if folder=='103wit' else 'F4';p=R/folder
 inc=[p/'Middlewares/Third_Party/FreeRTOS/Source/include',p/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',p/'Core/Inc',p/'Core/Src',R/'F407Project/TimeSync',p/'Drivers/CMSIS/Include',p/f'Drivers/CMSIS/Device/ST/STM32{fam}xx/Include',p/f'Drivers/STM32{fam}xx_HAL_Driver/Inc',R/'F407Project/USB_DEVICE/App',R/'F407Project/USB_DEVICE/Target',R/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Core/Inc',R/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
 axf=O/(name+'.axf')
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3' if fam=='F1' else '--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB' if fam=='F1' else '-DSTM32F407xx',*['-I'+str(x) for x in inc],str(src),'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=O,capture_output=True,text=True)
 row=dict(test=name,command=subprocess.list2cmdline(cmd),input=str(R),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr);rows.append(row)
 if cp.returncode:print(name,cp.returncode,cp.stdout+cp.stderr,flush=True);continue
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for a,n in [(0,0x200000),(0x08000000,0x10000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(a,n)
 with axf.open('rb') as f:
  e=ELFFile(f)
  for seg in e.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  sym={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sym['main']|1,0x30000000,count=100000000)
 row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(sym['tests_run'],4),'little'))
 print(name,'ASSERTIONS',row['assertions'],'RESULT',row['result'],'RETURNED',row['returned'],flush=True)
(O/'results.json').write_bytes(json.dumps(rows,ensure_ascii=False,indent=2).encode('utf-8'))
failed=sum(bool(x['compile_exit'] or x.get('result') or not x.get('returned')) for x in rows)
print('DRIVE_PROFILE_ARM suites='+str(len(rows))+' failures='+str(failed)+' physical_board_IO=0');sys.exit(bool(failed))
