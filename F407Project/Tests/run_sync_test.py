from pathlib import Path
import subprocess,sys
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
r=Path(__file__).resolve().parent;p=r.parent
out=r.parents[1]/'validation_runs/offline-build/sync';out.mkdir(parents=True,exist_ok=True)
incs=['TimeSync','Core/Inc','Drivers/STM32F4xx_HAL_Driver/Inc','Drivers/CMSIS/Device/ST/STM32F4xx/Include','Drivers/CMSIS/Include','USB_DEVICE/App','USB_DEVICE/Target','Middlewares/ST/STM32_USB_Device_Library/Core/Inc','Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DSTM32F407xx','-DUSE_HAL_DRIVER',*['-I'+str(p/x) for x in incs],str(r/'sync_lifetime_test.c'),'-o',str(out/'sync_lifetime_test.axf')]
a=subprocess.run(cmd,capture_output=True,text=True,cwd=out);print(a.stdout+a.stderr);assert a.returncode==0
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x100000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(addr,size)
with (out/'sync_lifetime_test.axf').open('rb') as f:
 elf=ELFFile(f)
 for seg in elf.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
u.emu_start(syms['main']|1,0x30000000,count=10000000)
rc=u.reg_read(UC_ARM_REG_R0);count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little')
print('SYNC_ARM_ASSERTIONS',count,'RESULT',rc)
assert u.reg_read(UC_ARM_REG_PC)==0x30000000 and rc==0
