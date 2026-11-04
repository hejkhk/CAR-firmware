"""Exercise the actual host parser/dispatcher and bounded WiFi snapshot queue in ARM."""
from pathlib import Path
import argparse,json,subprocess,sys,re
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
source=(r/'docs/audit/20261104-wifi-field/rollback_workspace/F407Project/Core/Src/f103_link.c').read_text('utf8')
source=source.replace('__weak uint8_t WifiPort_Send(const uint8_t *p,uint16_t n){(void)p;(void)n;return 0;}', '__weak uint8_t WifiPort_Send(const uint8_t *p,uint16_t n){wi_sent_calls++;wi_sent_len=n;memcpy(wi_sent,p,n);return wi_accept;}')
source=source.replace('__weak uint8_t WifiPort_Selected(void){return 0;}','__weak uint8_t WifiPort_Selected(void){return wi_selected;}')
source=source.replace('(void)c;(void)p;(void)n;(void)f;return 0;','return WifiPolicy_Allowed(c,p,n,f);').replace('(void)p;(void)n;(void)t;return 0;','return WifiPolicy_Envelope(p,n,t);')
(o/'f103_link.c').write_text('#include "wifi_policy.h"\n'+source,encoding='utf8')
fixture=(proj/'Tests/compact_pose_test.c').read_text('utf8').split('int main(void)',1)[0]
fixture='static unsigned wi_selected=1,wi_sent_calls,wi_sent_len,wi_accept=1; static unsigned char wi_sent[520];\n'+fixture+(r/'tools/fixtures/wifi_link.c').read_text('utf8')
(o/'fixture.c').write_text(fixture,encoding='utf8')
incs=[o,proj/'Core/Inc',proj/'Core/Src',proj/'TimeSync',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
axf=o/'wifi_link.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(o/'fixture.c'),str(proj/'Core/Src/wifi_policy.c'),'-o',str(axf)]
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
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(sy['tests_run'],4),'little'))
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8');print('WIFI_LINK_ARM assertions={assertions} result={result} returned={returned} physical_IO=0'.format(**row));sys.exit(bool(row['result'] or not row['returned']))
