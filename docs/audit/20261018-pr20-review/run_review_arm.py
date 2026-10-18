from pathlib import Path
import subprocess,sys,json
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
R=Path(sys.argv[1]).resolve();O=Path(sys.argv[2]).resolve();O.mkdir(parents=True,exist_ok=True)
T=Path(__file__).resolve().parent;rows=[]
for name,folder in [('flow','F407Project'),('probe','F407Project'),('cache','F407Project')]:
 if name=='cache':
  source=(R/'F407Project/Tests/compact_pose_test.c').read_text(encoding='utf-8').split('int main(void)',1)[0]
  source=source.replace('uint8_t VehicleApp_Mode(void){return 0;}','static uint8_t test_mode;\nuint8_t VehicleApp_Mode(void){return test_mode;}')
 else:
  original=(R/'F407Project/Tests/drive_profile_test.c').read_text(encoding='utf-8')
  source=original.split('int main(void)',1)[0]+original[original.index('IWDG_HandleTypeDef hiwdg;'):]
  source=source.replace('static uint32_t test_ms=100;','static uint32_t test_ms=100;\nstatic unsigned produced,delivered,queued_count,stream_enabled,unready,raw_fail;static uint8_t last_packet_seq;static unsigned packet_count;static uint8_t mock_usb_free=8;static CanSample fake_queue[32];')
  source=source.replace('uint8_t F103Link_UsbFree(void){return 8;}','uint8_t F103Link_UsbFree(void){return mock_usb_free;}')
  source=source.replace('response_size=n;return 1;}','response_size=n;if(c==0xE0&&p[0]==3){delivered+=p[2];last_packet_seq=p[3];packet_count++;}return 1;}')
  source=source.replace('p->initialized=p->listening=1;','p->initialized=p->listening=!unready;')
  source=source.replace('static void command(', 'static void command(')
  a=source.index('MotorCAN_Result_t MotorCAN_QueueRawCommand(');b=source.index('void HAL_GPIO_WritePin',a)
  source=source[:a]+"MotorCAN_Result_t MotorCAN_QueueRawCommand(const uint8_t *p,uint8_t n){unsigned i,count;if(raw_fail)return MOTOR_CAN_QUEUE_FULL;if(raw_count<64){memcpy(raw[raw_count],p,n);raw_size[raw_count]=n;}raw_count++;if(stream_enabled&&n==5){uint8_t bytes[8]={0};count=p[2]==0x31?6:(p[2]==0x32?7:2);for(i=0;i<count;i++){produced++;VehicleApp_CanRx(1,bytes,8,(uint64_t)test_ms*1000);}}return MOTOR_CAN_OK;}\n"+source[b:]
  a=source.index('BaseType_t xQueueGenericSend(');b=source.index('size_t xPortGetFreeHeapSize',a)
  source=source[:a]+"BaseType_t xQueueGenericSend(QueueHandle_t q,const void *p,TickType_t n,BaseType_t t){(void)n;(void)t;if(q==can_samples){if(queued_count==32)return errQUEUE_FULL;memcpy(&fake_queue[queued_count++],p,sizeof(CanSample));}return pdPASS;}\nBaseType_t xQueueGenericReceive(QueueHandle_t q,void *p,TickType_t n,BaseType_t peek){(void)n;(void)peek;if(q!=can_samples||!queued_count)return pdFALSE;memcpy(p,fake_queue,sizeof(CanSample));memmove(fake_queue,fake_queue+1,--queued_count*sizeof(CanSample));return pdTRUE;}\nBaseType_t xQueueGenericReset(QueueHandle_t q,BaseType_t n){(void)n;if(q==can_samples)queued_count=0;return pdPASS;}\n"+source[b:]
  source=source.replace('BaseType_t xQueueReceive(QueueHandle_t q,void *p,TickType_t n){(void)q;(void)p;(void)n;return pdFALSE;}','BaseType_t xQueueReceive(QueueHandle_t q,void *p,TickType_t n){return xQueueGenericReceive(q,p,n,0);}')
  source=source.replace('UBaseType_t uxQueueSpacesAvailable(const QueueHandle_t q){(void)q;return 32;}','')
  source=source.replace('UBaseType_t uxQueueMessagesWaiting(const QueueHandle_t q){(void)q;return 0;}','')
  source+='\nUBaseType_t uxQueueMessagesWaiting(const QueueHandle_t q){(void)q;return queued_count;}\n'
  source+='\nUBaseType_t uxQueueSpacesAvailable(const QueueHandle_t q){(void)q;return 32-queued_count;}\n'
 source+=(T/'fixtures'/('pr20_'+name+'.c')).read_text(encoding='utf-8')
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
 if name=='flow':
  row['metrics']={n:int.from_bytes(u.mem_read(sym[n],4),'little') for n in ('produced','delivered','packet_count','queued_count') if n in sym}
 row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(sym['tests_run'],4),'little'))
 print(name,'ASSERTIONS',row['assertions'],'RESULT',row['result'],'RETURNED',row['returned'],flush=True)
(O/'results.json').write_bytes(json.dumps(rows,ensure_ascii=False,indent=2).encode('utf-8'))
failed=sum(bool(x['compile_exit'] or x.get('result') or not x.get('returned')) for x in rows)
print('PR20_REVIEW_ARM suites='+str(len(rows))+' failures='+str(failed)+' physical_board_IO=0');sys.exit(bool(failed))
