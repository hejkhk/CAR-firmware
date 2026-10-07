from pathlib import Path
import os,sys,subprocess,json,re
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
from elftools.elf.elffile import ELFFile
r=Path(__file__).resolve().parent;root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else r.parents[1];label=sys.argv[2] if len(sys.argv)>2 else 'stability'
out=r/('review_'+label);out.mkdir(exist_ok=True);results=[]
for name,family in [('gateway','F4'),('imu','F1'),('clock_soak','F4')]:
    project=root/('103wit' if family=='F1' else 'F407Project')
    inc=[project/'Core/Inc',project/'Core/Src',project/'Core/Third_Party/VQF',root/'F407Project/TimeSync',root/'F407Project/USB_DEVICE/App',root/'F407Project/USB_DEVICE/Target',root/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Core/Inc',root/'F407Project/Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc',project/f'Drivers/STM32{family}xx_HAL_Driver/Inc',project/'Drivers/CMSIS/Include',project/f'Drivers/CMSIS/Device/ST/STM32{family}xx/Include']
    axf=out/(name+'.axf')
    source=r/'review_tests'/('clock_soak_test.c' if name=='clock_soak' else name+'_review_test.'+('cpp' if name=='imu' else 'c'))
    cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M3' if name=='imu' else '--cpu=Cortex-M4','--fpu=SoftVFP','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F103xB' if name=='imu' else '-DSTM32F407xx',*['-I'+str(p) for p in inc]]
    cmd+=['-DVQF_SINGLE_PRECISION',str(source),str(project/'Core/Third_Party/VQF/vqf.cpp')] if name=='imu' else ['--c99',str(source)]
    cmd+=['-o',str(axf)]
    p=subprocess.run(cmd,cwd=out,capture_output=True,text=True);assert p.returncode==0,p.stdout+p.stderr
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
    with axf.open('rb') as f:
        elf=ELFFile(f)
        for seg in elf.iter_segments():
            if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
        syms={s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
    u.emu_start(syms['main']|1,0x30000000,count=1000000000)
    assert u.reg_read(UC_ARM_REG_PC)==0x30000000,'simulation instruction budget exhausted'
    failures=u.reg_read(UC_ARM_REG_R0);count=int.from_bytes(u.mem_read(syms['tests_run'],4),'little')
    line=f'{name.upper()} REVIEW assertions={count} failures={failures}'
    print(line,flush=True);results.append(dict(test=name,command=subprocess.list2cmdline(cmd),compile_output=p.stdout+p.stderr,compile_exit=p.returncode,output=line,failures=failures))
env=os.environ.copy();env['PYTHONPATH']=str(root/'103wit/PC')
cmd=[r'C:\Users\Administrator\miniconda3\envs\gemini_yolo\python.exe','-X','utf8',str(r/'review_tests/test_dispatch_age.py')]
p=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace',env=env)
print(p.stdout+p.stderr);match=re.search(r'FAILED \(failures=(\d+)\)',p.stdout+p.stderr)
results.append(dict(test='PC',command=subprocess.list2cmdline(cmd),input=str(root/'103wit/PC'),output=p.stdout+p.stderr,exit=p.returncode,failures=int(match[1]) if match else p.returncode))
(r/(label+'_review_evidence.json')).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
failed=sum(x['failures'] for x in results)
print('REVIEW',label,'DETECTED_FAILURES',failed)
sys.exit(1 if failed else 0)
