from pathlib import Path
import subprocess,sys,json
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
R=Path(__file__).resolve().parents[1];SOURCE=Path(sys.argv[1]).resolve();O=Path(sys.argv[2]).resolve();O.mkdir(parents=True,exist_ok=True)
T=Path(__file__).resolve().parent;rows=[]
for name,folder in [('can','F407Project')]:
 source=(T/'fixtures'/('optimization_'+name+'.c')).read_text(encoding='utf-8-sig').replace('@ROOT@',R.as_posix())
 source=source.split('int main(void)',1)[0]+(T/'fixtures/odometry_read_guard.c').read_text('utf8')+source[source.index('HAL_StatusTypeDef HAL_CAN_ActivateNotification'):]
 source=source.replace((R/'F407Project/Core/Src/motor_can.c').as_posix(),SOURCE.as_posix())
 if name in ('uart','usb'):
  prefix=(R/'F407Project/Tests/sync_lifetime_test.c').read_text().split('int main(void)',1)[0]
  prefix=prefix.replace('../Core/Src/f103_link.c',(R/'F407Project/Core/Src/f103_link.c').as_posix()).replace('../TimeSync/pps_core.c',(R/'F407Project/TimeSync/pps_core.c').as_posix())
  prefix=prefix.replace('HAL_StatusTypeDef HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,const uint8_t *p,uint16_t n){unexpected_stub_calls++;return HAL_OK;}',
    'HAL_StatusTypeDef HAL_UART_Transmit_DMA(UART_HandleTypeDef *h,const uint8_t *p,uint16_t n){submit_calls++;masked=__get_PRIMASK();published=g_uart_tx_busy && g_transaction==TXN_MOTION && g_transaction_start_us==12345;if(fail_submit)return HAL_ERROR;if(complete_inside)HAL_UART_TxCpltCallback(h);return HAL_OK;}')
  prefix=prefix.replace('uint8_t OtaNode_Owns(uint8_t n){unexpected_stub_calls++;return 0;}','uint8_t OtaNode_Owns(uint8_t n){return 0;}')
  if name=='usb':
   prefix=prefix.replace('uint8_t CDC_Transmit_FS(uint8_t *p,uint16_t n){unexpected_stub_calls++;return 0;}',
     'uint8_t CDC_Transmit_FS(uint8_t *p,uint16_t n){if(usb_blocked)return USBD_BUSY;usb_sent++;usb_last_seq=p[3];F103Link_UsbTxComplete();return USBD_OK;}')
   prefix=prefix.replace('uint8_t OtaNode_Owns(uint8_t n){return 0;}','uint8_t OtaNode_Owns(uint8_t n){return 1;}')
  source='static unsigned usb_blocked,usb_sent,usb_last_seq,submit_calls,masked,published,fail_submit,complete_inside;\n'+prefix+source
 src=O/(name+'.c');src.write_bytes(source.encode('utf-8'))
 fam='F1' if folder=='103wit' else 'F4';p=R/folder
 inc=[p/'Core/Inc',p/'Core/Src',R/'F407Project/TimeSync',p/'Drivers/CMSIS/Include',p/f'Drivers/CMSIS/Device/ST/STM32{fam}xx/Include',p/f'Drivers/STM32{fam}xx_HAL_Driver/Inc',R/'F407Project/USB_DEVICE/App',R/'F407Project/USB_DEVICE/Target',R/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Core/Inc',R/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
 axf=O/(name+'.axf')
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3' if fam=='F1' else '--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB' if fam=='F1' else '-DSTM32F407xx',*['-I'+str(x) for x in inc],str(src),'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=O,capture_output=True,text=True)
 row=dict(test=name,command=subprocess.list2cmdline(cmd),input=str(SOURCE),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr);rows.append(row)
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
print('ODOMETRY_READ_GUARD suites=1 failures='+str(failed)+' physical_board_IO=0');sys.exit(bool(failed))
