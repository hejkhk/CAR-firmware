"""Execute actual VehicleApp control/config branches under interrupt injection; no physical IO."""
from pathlib import Path
import argparse,subprocess,json,sys,os,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();t=Path(__file__).resolve().parents[1];o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
src=(proj/'Tests/drive_profile_test.c').read_text(encoding='utf8');prefix=src.split('int main(void)',1)[0]
prefix=prefix.replace('#define taskENTER_CRITICAL() ((void)0)', '#define taskENTER_CRITICAL() (++audit_critical)').replace('#define taskEXIT_CRITICAL() ((void)0)', '#define taskEXIT_CRITICAL() (--audit_critical)')
tail=src[src.index('IWDG_HandleTypeDef hiwdg;'):]
fixture='volatile unsigned audit_armed,audit_critical;volatile unsigned audit_sub=0x11;\n'+prefix+r"""
int main(void){uint8_t p[17]={0};(void)echo_enabled;(void)raw_size;(void)response_size;
 mode=APP_NORMAL;geometry_valid=1;wheel_radius=.0325f;track_width=.23429f;gear_ratio=1;max_rpm=600;
 p[0]=(uint8_t)audit_sub;VW_P32(p+1,control_epoch);
 if(audit_sub==0x11){VW_P32(p+5,1);VW_PF32(p+9,.1f);VW_PF32(p+13,0);}else p[5]=1;
 audit_armed=1;command(p,audit_sub==0x11?17:6);audit_armed=0;
 return 0;
}
"""+tail
(o/'state_fixture.c').write_text(fixture,encoding='utf8')
incs=[o,proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
axf=o/'state.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(o/'state_fixture.c'),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode:print(row['compile_output']);sys.exit(2)

from unicorn import UC_HOOK_CODE
with axf.open('rb') as f:
 e=ELFFile(f);segments=[(seg['p_vaddr'],seg.data()) for seg in e.iter_segments() if seg['p_type']=='PT_LOAD' and seg['p_filesz']]
 syms={s.name:(s['st_value'],s['st_size']) for s in e.get_section_by_name('.symtab').iter_symbols()}
def run(sub,position=None):
 u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
 for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
 for addr,data in segments:u.mem_write(addr,data)
 def value(name):return int.from_bytes(u.mem_read(syms[name][0],syms[name][1]),'little')
 def setval(name,v):u.mem_write(syms[name][0],v.to_bytes(syms[name][1],'little'))
 setval('audit_sub',sub);count=[0];injected=[False]
 def hook(uc,address,size,user):
  if value('audit_armed') and not value('audit_critical'):
   index=count[0];count[0]+=1
   if index==position:
    # Exact observable writes of VehicleApp_Stop; ArmLink_Stop is inert in this fixture.
    for name,v in dict(stop_latch=1,drive_start_pending=0,lease_active=0,velocity_active=0,velocity_dirty=0,enable_requested=0,clear_requested=0,ping_active=0,echo_dirty=1).items():setval(name,v)
    if 'stop_generation' in syms:setval('stop_generation',(value('stop_generation')+1)&0xffffffff)
    injected[0]=True
 u.hook_add(UC_HOOK_CODE,hook)
 u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001)
 u.emu_start(syms['main'][0]|1,0x30000000,count=1000000)
 if u.reg_read(UC_ARM_REG_PC)!=0x30000000:raise RuntimeError('emulation budget exhausted')
 return dict(sites=count[0],injected=injected[0],lease=value('lease_active'),velocity=value('velocity_active'),enable=value('enable_requested'),stop=value('stop_latch'))
rows=[]
for sub in (0x11,0x12):
 base=run(sub);bad=[]
 for pos in range(base['sites']):
  result=run(sub,pos)
  if not result['injected']:raise RuntimeError('injection missed')
  if result['lease'] or result['velocity'] or result['enable']:bad.append(dict(position=pos,**result))
 rows.append(dict(sub=sub,sites=base['sites'],resurrections=len(bad),examples=bad[:3]))
 print('STOP_INTERRUPT_SWEEP sub='+hex(sub)+' sites='+str(base['sites'])+' resurrections='+str(len(bad))+' physical_IO=0',flush=True)
(o/'results.json').write_text(json.dumps(dict(compile=row,rows=rows),ensure_ascii=False,indent=2),encoding='utf8')
sys.exit(bool(any(r['resurrections'] for r in rows)))
