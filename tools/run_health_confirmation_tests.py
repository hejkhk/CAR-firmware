"""Actual node OtaHealth bodies with failing-confirm/watchdog doubles; no hardware IO."""
from pathlib import Path
import argparse,subprocess,sys,json
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC,UC_ARM_REG_R0
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);rows=[]
for board in ('103wit','103arm'):
 source=(r/board/'Core/Src/ota_health.c').read_text(encoding='utf8');source='\n'.join(x for x in source.splitlines() if not x.startswith('#include'))
 code='''#include "boot_engine.h"
#include <stdint.h>
static uint32_t tick,feeds,confirms;static int accept;static unsigned state=B_TRIAL;
const B_Layout B_LAYOUT={0};
uint32_t HAL_GetTick(void){return tick;}
int B_PortInit(void){return 1;}
int B_Load(B_Context *b,const B_Layout *l){(void)l;b->valid=1;b->r.state=state;return 1;}
void B_FeedWatchdog(void){feeds++;}
int B_Confirm(B_Context *b){confirms++;B_FeedWatchdog();if(accept)b->r.state=B_STABLE;return accept;}
'''+source+'''
volatile unsigned tests_run;
#define CHECK(x) do{tests_run++;if(!(x))return __LINE__;}while(0)
int main(void){unsigned i;uint32_t before;
 tick=0;OtaHealth_Init();loops=999;tick=5000;OtaHealth_Poll();CHECK(confirms==1&&!confirmed);
 before=feeds;tick=10000;for(i=0;i<30;i++)OtaHealth_Poll();CHECK(confirms==1&&feeds==before);
 accept=1;tick=0;OtaHealth_Init();loops=999;tick=5000;OtaHealth_Poll();CHECK(confirmed);
 before=feeds;tick=10001;OtaHealth_Poll();CHECK(feeds==before+1);
 accept=0;state=B_TRIAL;tick=0xffffff00u;OtaHealth_Init();loops=999;tick=(uint32_t)(0xffffff00u+10001u);
 before=confirms;OtaHealth_Poll();CHECK(confirms==before&&!confirmed);
 return 0;}
'''
 c=o/(board+'.c');c.write_text(code,encoding='utf8');axf=c.with_suffix('.axf')
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3','--c99','-O2','--split_sections','-I'+str(r/'F407Project/Bootloader'),str(c),'-o',str(axf)]
 cp=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True);row=dict(board=board,command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
 if cp.returncode:print(row);sys.exit(2)
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for address,size in ((0,0x200000),(0x20000000,0x40000),(0x30000000,4096)):u.mem_map(address,size)
 with axf.open('rb') as f:
  elf=ELFFile(f)
  for seg in elf.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  symbols={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=1000000)
 row.update(result=u.reg_read(UC_ARM_REG_R0),assertions=int.from_bytes(u.mem_read(symbols['tests_run'],4),'little'));rows.append(row)
 print('NODE_HEALTH',board,'assertions',row['assertions'],'result',row['result'],'physical_IO=0')
(o/'results.json').write_text(json.dumps(rows,indent=2),encoding='utf8');sys.exit(int(any(x['result'] for x in rows)))
