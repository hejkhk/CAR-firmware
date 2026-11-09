"""Stationary distance and low-speed retention on actual ARM code, no physical IO."""
from pathlib import Path
import argparse,subprocess,json,sys,struct,shutil
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--sources',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);sources=a.sources.resolve() if a.sources else r
t=Path(__file__).resolve().parents[1];proj=r/'F407Project'
prefix=(t/'F407Project/Tests/odometry_live_test.c').read_text('utf8').split('int main(void)',1)[0]
port=sources/'F407Project/Core/Src/odometry_port.c'
if not port.exists():port=proj/'Core/Src/odometry_port.c'
prefix=prefix.replace('#include "odometry_port.c"','#include "'+port.as_posix()+'"')
fixture=o/'inertial.c';fixture.write_text(prefix+(t/'tools/fixtures/stationary_distance.c').read_text('utf8'),encoding='utf8')
headers=o/'headers';shutil.copytree(proj/'Core/Inc',headers,dirs_exist_ok=True);shutil.copytree(sources/'F407Project/Core/Inc',headers,dirs_exist_ok=True)
incs=[headers,proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
axf=o/'inertial.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(fixture),*[str((sources if n!='vehicle_wire.c' else r)/'F407Project/Core/Src'/n) for n in ['odometry_live.c','odometry_ekf.c','vehicle_wire.c']],'-o',str(axf)]
cp=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True,errors='replace');row=dict(command=subprocess.list2cmdline(cmd),root=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode or 'warning:' in row['compile_output'].lower():
 print(row['compile_output']);(o/'results.json').write_text(json.dumps(row,indent=2));sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for seg in e.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 sy={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sy['main']|1,0x30000000,count=30000000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,assertions=int.from_bytes(u.mem_read(sy['tests_run'],4),'little'),failure_line=int.from_bytes(u.mem_read(sy['failure_line'],4),'little'),cases=list(struct.unpack('<20I',u.mem_read(sy['case_results'],80))))
row['failure_lines']=list(struct.unpack('<20I',u.mem_read(sy['failure_lines'],80)));row['sources']=str(sources);row['trace']=list(struct.unpack('<80f',u.mem_read(sy['stationary_trace'],320)))
(o/'results.json').write_text(json.dumps(row,indent=2),encoding='utf8')
print('CASE_FAILURE_LINES',row['failure_lines'],flush=True)
print('STATIONARY_DISTANCE_ARM assertions={assertions} result={result} returned={returned} failure_line={failure_line} cases={cases} physical_IO=0'.format(**row))
sys.exit(bool(row['result'] or not row['returned']))
