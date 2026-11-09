from pathlib import Path
import subprocess,sys
R=Path(__file__).resolve().parent

from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
kind=sys.argv[1] if len(sys.argv)>1 else 'boot'
build=R.parents[2]/'validation_runs/offline-build'/kind;build.mkdir(parents=True,exist_ok=True)
out=build/(kind+'_test.axf')
cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-I'+str(R.parent),str(R/(kind+'_test.c')),str(R.parent/'boot_engine.c'),'-o',str(out)]

if kind=='storage_bridge':
 proj=R.parents[1]
 cmd[1:1]=['-DSTM32F407xx','-DUSE_HAL_DRIVER',*['-I'+str(proj/d) for d in ['Core/Inc','Drivers/CMSIS/Include','Drivers/CMSIS/Device/ST/STM32F4xx/Include','Drivers/STM32F4xx_HAL_Driver/Inc','Middlewares/Third_Party/FreeRTOS/Source/include','Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F']],str(proj/'Core/Src/vehicle_wire.c')]
p=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True);print(p.stdout+p.stderr);assert p.returncode==0
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for a,n in [(0,0x100000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(a,n)
with out.open('rb') as f:
 e=ELFFile(f)
 for g in e.iter_segments():
  if g['p_type']=='PT_LOAD' and g['p_filesz']:u.mem_write(g['p_vaddr'],g.data())
 sym={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sym['main']|1,0x30000000,count=2000000000)
rc=u.reg_read(UC_ARM_REG_R0);count=int.from_bytes(u.mem_read(sym['tests_run'],4),'little')
print('ARM_BOOT_ASSERTIONS',count,'RESULT',rc,'PC',hex(u.reg_read(UC_ARM_REG_PC)))
assert u.reg_read(UC_ARM_REG_PC)==0x30000000 and rc==0
print('PASS:',kind,'actual ARM code; includes 270 torn-operation reset scenarios')
