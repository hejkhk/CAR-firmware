"""真实F407端口ARM代码的MMIO时序测试；不是实机Flash验收。"""
import argparse,json,struct,subprocess
from pathlib import Path
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_READ,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC,UC_ARM_REG_PRIMASK
from elftools.elf.elffile import ELFFile

def require(ok,msg):
 if not ok:raise AssertionError(msg)

def run(root,out):
 out.mkdir(parents=True,exist_ok=True);proj=root/'F407Project';boot=proj/'Bootloader';axf=out/'flash_wait_test.axf'
 argv=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DSTM32F407xx',*[f'-I{proj/p}' for p in ['Drivers/CMSIS/Include','Drivers/CMSIS/Device/ST/STM32F4xx/Include']],str(boot/'tests/flash_wait_test.c'),'-o',str(axf)]
 cp=subprocess.run(argv,cwd=out,capture_output=True,text=True);require(cp.returncode==0 and 'warning:' not in (cp.stdout+cp.stderr).lower(),cp.stdout+cp.stderr)
 with axf.open('rb') as f:
  elf=ELFFile(f);segments=[(s['p_vaddr'],s.data()) for s in elf.iter_segments() if s['p_type']=='PT_LOAD' and s['p_filesz']];syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
 results=[]
 cases=[('wait_1100ms_168',0,168000000,1100,0,0,0,1),('wait_1100ms_16',0,16000000,1100,0,0,0,1),('wait_1999ms',0,168000000,1999,0,0,0,1),('wait_wrap',0,168000000,1100,0xffff0000,0,0,1),('wait_timeout',0,168000000,5000,0,0,0,0),('wait_error',0,168000000,50,0,0x20,0,0),('idle_ok',0,168000000,0,0,0,0,1),('erase_1100',1,168000000,1100,0,0,0,1),('erase_irq_already_masked',1,16000000,1100,0,0,1,1),('erase_error',1,168000000,50,0,0x20,0,0),('erase_timeout_no_cr_cleanup_while_busy',1,168000000,5000,0,0,0,0),('program_20ms',2,168000000,20,0,0,0,1),('program_timeout_no_cr_cleanup_while_busy',2,168000000,5000,0,0,1,0)]
 for name,mode,hz,duration,start,error,primask,expected in cases:
  u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
  for a,n in [(0,0x100000),(0x08000000,0x80000),(0x20000000,0x40000),(0x30000000,0x1000),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(a,n)
  for a,b in segments:u.mem_write(a,b)
  def put(a,v):u.mem_write(a,struct.pack('<I',v&0xffffffff))
  put(syms['SystemCoreClock'],hz);put(syms['test_mode'],mode)
  state={'ms':0,'until':duration if mode==0 else 0,'cr':0x80000000,'started':mode==0,'busy_control_writes':[],'dwt_reads':0}
  def busy():return state['started'] and state['ms']<state['until']
  def rd(_u,_access,a,size,value,_):
   if a==0xe0001004:
    put(a,start+int(state['ms']*hz/1000));state['ms']+=1;state['dwt_reads']+=1
   elif a==0x40023c0c:put(a,0x10000 if busy() else (error if state['started'] else 0))
   elif a==0x40023c10:put(a,state['cr'])
  def wr(_u,_access,a,size,v,_):
   if a==0x40023c04 and v==0xcdef89ab:state['cr']&=~0x80000000
   elif a==0x40023c10:
    if busy():state['busy_control_writes'].append(hex(v))
    state['cr']=v
    if v&0x10000:state.update(started=True,until=state['ms']+duration)
   elif 0x08008000<=a<0x0800c000 and mode==2:state.update(started=True,until=state['ms']+duration)
  u.hook_add(UC_HOOK_MEM_READ,rd);u.hook_add(UC_HOOK_MEM_WRITE,wr)
  u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.reg_write(UC_ARM_REG_PRIMASK,primask)
  u.emu_start(syms['main']|1,0x30000000,count=2000000)
  rc=u.reg_read(UC_ARM_REG_R0);require(u.reg_read(UC_ARM_REG_PC)==0x30000000,name+': did not return');require(rc==expected,f'{name}: result {rc} expected {expected}')
  require(u.reg_read(UC_ARM_REG_PRIMASK)==primask,name+': IRQ state changed');require(not state['busy_control_writes'],name+': wrote CR while busy')
  results.append(dict(name=name,result=rc,**state))
 (out/'RESULTS.json').write_text(json.dumps(dict(command=argv,compile_stdout=cp.stdout,compile_stderr=cp.stderr,cases=results),indent=2),encoding='utf8')
 print('F407_FLASH_WAIT_MMIO_PASS',len(results),'CASES; no hardware IO')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[3]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();run(a.root.resolve(),a.out.resolve())
