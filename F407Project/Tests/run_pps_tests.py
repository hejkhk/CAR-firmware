"""Execute compiled production arithmetic/ports on ARM Unicorn; not a board test."""
from pathlib import Path
import subprocess
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
r=Path(__file__).resolve().parent
for name in ('pps_core','pps_capture','pps_output'):
    f1=name=='pps_capture';p=r.parent.parent/('103wit' if f1 else 'F407Project')
    fam='F1' if f1 else 'F4'
    incs=[p/'Core/Inc',r.parent/'TimeSync',p/f'Drivers/STM32{fam}xx_HAL_Driver/Inc',p/'Drivers/CMSIS/Include',p/f'Drivers/CMSIS/Device/ST/STM32{fam}xx/Include']
    out=r.parents[1]/'validation_runs/offline-build'/name;out.mkdir(parents=True,exist_ok=True)
    axf=out/(name+'_test.axf')
    cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3' if f1 else '--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB' if f1 else '-DSTM32F407xx',*['-I'+str(x) for x in incs],str(r/(name+'_test.c')),'-o',str(axf)]
    a=subprocess.run(cmd,capture_output=True,text=True,cwd=out);print(a.stdout+a.stderr,end='');assert a.returncode==0 and 'warning:' not in (a.stdout+a.stderr).lower()
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    for addr,size in [(0,0x100000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
    with axf.open('rb') as f:
        elf=ELFFile(f)
        for seg in elf.iter_segments():
            if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
        syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
    u.emu_start(syms['main']|1,0x30000000,count=100000000)
    rc=u.reg_read(UC_ARM_REG_R0);count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little')
    print(name,'ARM_ASSERTIONS',count,'RESULT',rc)
    assert u.reg_read(UC_ARM_REG_PC)==0x30000000 and rc==0
