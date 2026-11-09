"""Production queue->RTOS cancellation, EKF fault latching and PC lifecycle review checks. No board IO."""
from pathlib import Path
import argparse,subprocess,json,sys,os,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
r=a.root.resolve();t=Path(__file__).resolve().parents[1];o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
incs=[proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc']
axf=o/'review.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(t/'F407Project/Tests/odometry_review_test.c'),*[str(proj/'Core/Src'/n) for n in ['motor_can.c','odometry_live.c','odometry_ekf.c','vehicle_wire.c']],'-o',str(axf)]
cp=subprocess.run(cmd,cwd=Path(cmd[-1]).resolve().parent,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode:print(row['compile_output']);(o/'results.json').write_text(json.dumps(row,indent=2));sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for seg in e.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 symbols={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=100000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,cases=dict(zip(['yield_cancel','halt_cancel','ekf_gap_reason','ekf_numeric_reason','position_reset_not_distance','signed_actual_rpm','serial_across_rearm','cancel_not_freshness'],struct.unpack('<8I',u.mem_read(symbols['review_results'],32)))))
print('ODOMETRY_REVIEW_ARM failures='+str(row['result'])+' cases='+json.dumps(row['cases'],separators=(',',':'))+' physical_IO=0',flush=True)
env=dict(os.environ,CAR_REVIEW_ROOT=str(r));code='import sys,importlib.util,unittest;sys.path.insert(0,'+repr(str(r/'PC'))+');s=importlib.util.spec_from_file_location("review_cases",'+repr(str(t/'PC/test_odometry_review.py'))+');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);v=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromModule(m));sys.exit(not v.wasSuccessful())'
pc=subprocess.run([sys.executable,'-B','-X','utf8','-c',code],env=env,cwd=r,capture_output=True,text=True,encoding='utf8',errors='replace');row.update(pc_exit=pc.returncode,pc_output=pc.stdout+pc.stderr);(o/'pc.log').write_text(row['pc_output'],encoding='utf8');print('ODOMETRY_REVIEW_PC exit='+str(pc.returncode)+' physical_IO=0');print(row['pc_output'],end='')
(o/'results.json').write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding='utf8');sys.exit(bool(row['result'] or not row['returned'] or pc.returncode or 'warning:' in row['compile_output'].lower()))
