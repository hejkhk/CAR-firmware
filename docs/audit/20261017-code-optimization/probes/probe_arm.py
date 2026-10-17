import sys,subprocess,json,hashlib
from pathlib import Path
R=Path.cwd();O=R/'validation_runs/code_optimization_20261017';sys.path.insert(0,str(R/'validation_runs/pc_relocation_20261010/test_deps'));sys.path.insert(0,str(R/'validation_runs/f407_usb_diag_20261014/runtime'))
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
rows=[]
for name,folder,cpu,defines,vars in [('config_failure_probe','103wit','Cortex-M3',['STM32F103xB','USE_HAL_DRIVER'],['gyro_return','gyro_applied','gyro_cached','mag_return','mag_applied','mag_cached']),('can_completion_probe','F407Project','Cortex-M4',['STM32F407xx','USE_HAL_DRIVER'],['submitted','first_in_flight','second_in_flight','remaining','completed'])]:
 fam='f1' if folder=='103wit' else 'f4';proj=R/folder;axf=O/(name+'.axf')
 inc=[proj/'Core/Inc',proj/'Drivers/CMSIS/Include',proj/f'Drivers/CMSIS/Device/ST/STM32{fam.upper()}xx/Include',proj/f'Drivers/STM32{fam.upper()}xx_HAL_Driver/Inc']
 cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu='+cpu,'--fpu=SoftVFP','--c99','-O2','--split_sections',*['-D'+d for d in defines],*['-I'+str(p) for p in inc],str(O/(name+'.c')),'-o',str(axf)]
 p=subprocess.run(cmd,cwd=O,capture_output=True);log=(p.stdout+p.stderr).decode('utf8',errors='replace');(O/(name+'_compile.log')).write_text(log,encoding='utf8');row={'name':name,'argv':cmd,'compile_exit':p.returncode,'compile_output':log};rows.append(row)
 if p.returncode:print(json.dumps(row,indent=2));continue
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for a,n in [(0,0x100000),(0x08000000,0x10000),(0x20000000,0x40000),(0x30000000,4096)]:u.mem_map(a,n)
 with axf.open('rb') as f:
  e=ELFFile(f)
  for seg in e.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
  sym={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(sym['main']|1,0x30000000,count=10000000)
 row.update(rc=u.reg_read(UC_ARM_REG_R0),pc=hex(u.reg_read(UC_ARM_REG_PC)),observed={n:int.from_bytes(u.mem_read(sym[n],4),'little') for n in vars},kind='actual production C included; HAL failure/completion-preemption fixture; ARM emulation, not physical board')
 print(json.dumps(row,ensure_ascii=False,indent=2))
(O/'ARM_PROBES.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
if any(r['compile_exit'] or r.get('rc')!=0 for r in rows):raise SystemExit(1)
print('AUDIT_ARM_REPRO_PASS actual_production_C=2 physical_board_IO=0')
