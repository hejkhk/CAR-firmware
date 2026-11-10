from pathlib import Path
import subprocess,sys
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
T=Path(__file__).resolve().parent;R=T.parents[1];A=R/'F407Project'
incs=[A/'Core/Inc',A/'Core/Src',R/'F407Project/Core/Inc',R/'F407Project/Core/Src',R/'F407Project/TimeSync',A/'Drivers/STM32F4xx_HAL_Driver/Inc',A/'Drivers/CMSIS/Include',A/'Drivers/CMSIS/Device/ST/STM32F4xx/Include']
incs += [A/'Middlewares/Third_Party/FreeRTOS/Source/include',A/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F']
out=R/'validation_runs/offline-build/bridge';out.mkdir(parents=True,exist_ok=True)
axf=out/'bridge_test.axf'
cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(A/'Tests/arm_bridge_test.c'),'-o',str(axf)]
p=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True);print(p.stdout+p.stderr);assert p.returncode==0
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 elf=ELFFile(f)
 for seg in elf.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
u.emu_start(syms['main']|1,0x30000000,count=100000000)
rc=u.reg_read(UC_ARM_REG_R0);count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little')
print('ARM_BRIDGE production ARM_ASSERTIONS',count,'RESULT',rc)
assert u.reg_read(UC_ARM_REG_PC)==0x30000000 and rc==0
