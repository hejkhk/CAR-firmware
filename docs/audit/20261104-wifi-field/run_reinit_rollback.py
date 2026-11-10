"""Compile and execute portable WiFi parser/policy/local route using actual ARM sources. No board IO."""
from pathlib import Path
import argparse,json,subprocess,sys,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True)
sources=[r/'F407Project/Core/Src'/n for n in ('wifi_core.c','wifi_policy.c','route_control.c')]
if any(not f.exists() for f in sources):
 print('WIFI_ROUTE_FEATURE_ABSENT physical_IO=0');sys.exit(1)
sources[0]=r/'docs/audit/20261104-wifi-field/rollback_workspace/F407Project/Core/Src/wifi_core.c'
axf=o/'wifi_route.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-I'+str(r/'F407Project/Core/Inc'),str(r/'tools/fixtures/wifi_route.c'),*map(str,sources),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True,errors='replace');row=dict(command=subprocess.list2cmdline(cmd),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode or 'warning:' in row['compile_output'].lower():
 print(row['compile_output']);(o/'results.json').write_text(json.dumps(row,indent=2));sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for s in e.iter_segments():
  if s['p_type']=='PT_LOAD' and s['p_filesz']:u.mem_write(s['p_vaddr'],s.data())
 sy={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sy['main']|1,0x30000000,count=3000000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(sy['tests_run'],4),'little'),failure_line=int.from_bytes(u.mem_read(sy['failure_line'],4),'little'),cases=list(struct.unpack('<8I',u.mem_read(sy['cases'],32))))
row['simulation']=list(struct.unpack('<6f',u.mem_read(sy['simulation'],24)))
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8')
print('WIFI_ROUTE_ARM assertions={assertions} result={result} returned={returned} failure_line={failure_line} cases={cases} physical_IO=0'.format(**row))
sys.exit(bool(row['result'] or not row['returned']))
