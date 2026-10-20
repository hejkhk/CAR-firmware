"""Execute actual OtaNode UART/DMA state transitions under ARM simulation; no physical board IO."""
from pathlib import Path
import argparse,json,subprocess,sys
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True)
proj=r/'F407Project';incs=[proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
supported='OtaNode_GetDiagnostics' in (proj/'Core/Inc/ota_node.h').read_text(encoding='utf8')
fixture=proj/'Tests/ota_node_test.c'
if not fixture.exists():fixture=Path(__file__).resolve().parents[1]/'F407Project/Tests/ota_node_test.c'
source=o/'ota_node_fixture.c';source.write_text(fixture.read_text(encoding='utf8').replace('../Core/Src/ota_node.c',(proj/'Core/Src/ota_node.c').as_posix()),encoding='utf8')
# Compile the actual uart_window body with deterministic UART/engine timing;
# this checks behavior, not a source-text pattern or a rewritten window model.
boot_text=(proj/'Bootloader/boot_main.c').read_text(encoding='utf8')
start=boot_text.index('static void uart_window(int ready)')
end=boot_text.index('\n#endif',start)
boot_source=o/'boot_window_probe.c'
boot_source.write_text(r'''#include "boot_engine.h"
#include "vehicle_wire.h"
#include <string.h>
#define B_APP_ADDRESS 0x08002000u
#define B_APP_CAPACITY 0xDC00u
static B_Context context;
const B_Layout B_LAYOUT={B_APP_ADDRESS,0x90010000,0x90020000,B_APP_CAPACITY,{0x90000000,0x90001000},0x1000,0x20005000,1};
static uint32_t clock_ms;
static unsigned flow,index_,received,begin_calls,chunk_calls,verify_calls,activate_calls,cancel_replies,replies;
unsigned boot_window_assertions,boot_window_failure;
#define BOOT_CHECK(x) do {boot_window_assertions++;if(!(x)){boot_window_failure=__LINE__;return __LINE__;}}while(0)
uint32_t B_Millis(void){return clock_ms;}
static uint32_t u32(const uint8_t *p){return VW_U32(p);}
static void p32(uint8_t *p,uint32_t n){VW_P32(p,n);}
static int receive(uint8_t *f,uint16_t *n){
 static const uint8_t normal[5]={1,0x40,0x41,0x42,0x43},failure[3]={1,0x40,0x44};uint8_t sub;
 if(flow>=2||index_>=(flow==0?5u:3u)){clock_ms++;return 0;}
 sub=flow==0?normal[index_]:failure[index_];index_++;received++;memset(f,0,264);f[3]=(uint8_t)index_;f[6]=sub;
 *n=sub==0x40?13:(sub==0x41?6:1);return 1;
}
static void reply(uint8_t seq,uint8_t *p,uint16_t n){(void)seq;(void)n;replies++;if(p[1]==0x44&&p[0]==0)cancel_replies++;}
int B_Begin(B_Context *c,uint32_t n,uint32_t crc,uint32_t version){(void)c;(void)n;(void)crc;(void)version;begin_calls++;clock_ms+=54999;return flow==0;}
int B_Chunk(B_Context *c,uint32_t off,const uint8_t *p,uint32_t n){(void)c;(void)off;(void)p;(void)n;chunk_calls++;clock_ms+=7999;return 1;}
int B_Verify(B_Context *c){(void)c;verify_calls++;clock_ms+=11999;return 1;}
int B_Activate(B_Context *c){(void)c;activate_calls++;clock_ms+=11999;return 1;}
'''+boot_text[start:end]+r'''
static void reset_probe(unsigned next_flow){flow=next_flow;index_=received=begin_calls=chunk_calls=verify_calls=activate_calls=cancel_replies=replies=0;clock_ms=0;}
unsigned boot_window_test(void){
 reset_probe(0);uart_window(1);
 BOOT_CHECK(begin_calls==1);BOOT_CHECK(chunk_calls==1);BOOT_CHECK(verify_calls==1);BOOT_CHECK(activate_calls==1);
 BOOT_CHECK(received==5&&replies==5);BOOT_CHECK(clock_ms==86996);
 reset_probe(1);uart_window(1);
 BOOT_CHECK(begin_calls==1&&chunk_calls==0);BOOT_CHECK(cancel_replies==1&&received==3&&replies==3);BOOT_CHECK(clock_ms==54999);
 reset_probe(2);uart_window(1);BOOT_CHECK(clock_ms==701&&replies==0);
 return 0;
}
''',encoding='utf8')
axf=o/'ota_node.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx','-DOTA_NODE_DIAGNOSTICS_SUPPORTED='+str(int(supported)),*['-I'+str(x) for x in incs],'-I'+str(proj/'Bootloader'),str(source),str(boot_source),str(proj/'Core/Src/vehicle_wire.c'),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0,diagnostics_supported=supported)
if cp.returncode or 'warning:' in row['compile_output'].lower():
 (o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8');print(row['compile_output']);sys.exit(1)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xE0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for s in e.iter_segments():
  if s['p_type']=='PT_LOAD' and s['p_filesz']:u.mem_write(s['p_vaddr'],s.data())
 symbols={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=100000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(symbols['tests_run'],4),'little'),failure_line=int.from_bytes(u.mem_read(symbols['failure_line'],4),'little'))
for key in ('baseline_late_hello_failed','baseline_begin_6001_failed','boot_window_assertions','boot_window_failure'):
 row[key]=int.from_bytes(u.mem_read(symbols[key],4),'little') if key in symbols else None
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8')
print('OTA_BOOT_WINDOW assertions={boot_window_assertions} failure_line={boot_window_failure} source=actual_uart_window physical_IO=0'.format(**row))
print('OTA_NODE_ARM assertions={assertions} result={result} returned={returned} failure_line={failure_line} diagnostics_supported={diagnostics_supported} physical_IO=0'.format(**row))
sys.exit(0 if row['result']==0 and row['returned'] else 1)
