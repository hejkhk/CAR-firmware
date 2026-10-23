"""Execute actual VehicleApp legacy gate/publisher and PC lifecycle; no physical IO."""
from pathlib import Path
import argparse,subprocess,json,sys,os,struct
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_PC
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=a.root.resolve();t=Path(__file__).resolve().parents[1];o=a.out.resolve();o.mkdir(parents=True,exist_ok=True);proj=r/'F407Project'
app=(proj/'Core/Src/vehicle_app.c').read_text(encoding='utf8')
# Rename only inert weak definitions; all call sites and production branch bodies remain unchanged.
app=app.replace('__weak void Odometry_Invalidate(void)','__weak void Odometry_Invalidate_unused(void)').replace('__weak uint16_t Odometry_Telemetry(uint8_t *p)','__weak uint16_t Odometry_Telemetry_unused(uint8_t *p)')
(o/'state_vehicle_app.c').write_text(app,encoding='utf8')
src=(proj/'Tests/drive_profile_test.c').read_text(encoding='utf8');prefix=src.split('int main(void)',1)[0].replace('#include "vehicle_app.c"','#include "state_vehicle_app.c"');tail=src[src.index('IWDG_HandleTypeDef hiwdg;'):]
prefix=prefix.replace('return 8;}','return (uint8_t)usb_slots;}').replace('response_size=n;return 1;}','response_size=n;if(c==0xE0&&n==96&&p[0]==8)odom_sent++;return 1;}')
fixture=r'''static unsigned invalidations,odom_sent,usb_slots=8;
'''+prefix+r'''
void Odometry_Invalidate(void){invalidations++;}
uint16_t Odometry_Telemetry(uint8_t *p){memset(p,0,96);p[0]=8;p[1]=1;p[2]=4;return 96;}
volatile unsigned review_cases[2];
static uint8_t read_gate(uint8_t sub,uint8_t fn){
 uint8_t p[11]={0};unsigned off=sub==6?4u:0u;
 p[0]=sub;p[1+off]=5;p[2+off]=0xC5;p[3+off]=1;p[4+off]=fn;
 p[5+off]=(uint8_t)(0xC5+1+fn);p[6+off]=0x5C;
 return VehicleApp_LegacyAllowed(p,(uint16_t)(7+off));
}
static unsigned position_gate(void){
 invalidations=0;
 CHECK(read_gate(4,0x2A)&&invalidations==0);
 CHECK(read_gate(4,0x29)&&invalidations==1);
 CHECK(read_gate(6,0x2A)&&invalidations==1);
 CHECK(read_gate(6,0x29)&&invalidations==2);
 CHECK(read_gate(4,0x20)&&invalidations==2);
 (void)read_gate(4,9);CHECK(invalidations==3);
 return 0;
}
static unsigned independent_publisher(void){
 telemetry_period=0;telemetry_mask=0;mode=APP_NORMAL;test_ms=100;usb_slots=8;odom_sent=0;
 VehicleApp_GatewayTick();CHECK(odom_sent==1&&response_size==96&&response[0]==8);
 test_ms=150;VehicleApp_GatewayTick();CHECK(odom_sent==1);
 test_ms=200;usb_slots=3;VehicleApp_GatewayTick();CHECK(odom_sent==1);
 usb_slots=4;VehicleApp_GatewayTick();CHECK(odom_sent==2);
 test_ms=300;telemetry_period=1000;next_telemetry=999999999u;VehicleApp_GatewayTick();CHECK(odom_sent==3);
 test_ms=400;usb_slots=0;VehicleApp_GatewayTick();CHECK(odom_sent==3);
 return 0;
}
int main(void){(void)echo_enabled;(void)raw_size;(void)command;review_cases[0]=position_gate();review_cases[1]=independent_publisher();return !!review_cases[0]+!!review_cases[1];}
'''+tail
(o/'state_fixture.c').write_text(fixture,encoding='utf8')
incs=[o,proj/'Core/Inc',proj/'Core/Src',proj/'Middlewares/Third_Party/FreeRTOS/Source/include',proj/'Middlewares/Third_Party/FreeRTOS/Source/portable/RVDS/ARM_CM4F',proj/'Drivers/CMSIS/Include',proj/'Drivers/CMSIS/Device/ST/STM32F4xx/Include',proj/'Drivers/STM32F4xx_HAL_Driver/Inc',proj/'USB_DEVICE/App',proj/'USB_DEVICE/Target',proj/'Middlewares/ST/STM32_USB_Device_Library/Core/Inc',proj/'Middlewares/ST/STM32_USB_Device_Library/Class/CDC/Inc']
axf=o/'state.axf';cmd=[r'C:\Keil_v5\ARM\ARMCC\bin\armcc.exe','--cpu=Cortex-M4','--fpu=SoftVFP','--c99','-O2','--split_sections','-DUSE_HAL_DRIVER','-DSTM32F407xx',*['-I'+str(x) for x in incs],str(o/'state_fixture.c'),'-o',str(axf)]
cp=subprocess.run(cmd,cwd=o,capture_output=True,text=True);row=dict(command=subprocess.list2cmdline(cmd),input=str(r),compile_exit=cp.returncode,compile_output=cp.stdout+cp.stderr,physical_IO=0)
if cp.returncode:print(row['compile_output']);sys.exit(2)
u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
for addr,size in [(0,0x200000),(0x20000000,0x40000),(0x30000000,4096),(0x40000000,0x30000),(0xe0000000,0x100000)]:u.mem_map(addr,size)
with axf.open('rb') as f:
 e=ELFFile(f)
 for seg in e.iter_segments():
  if seg['p_type']=='PT_LOAD' and seg['p_filesz']:u.mem_write(seg['p_vaddr'],seg.data())
 symbols={s.name:s['st_value'] for s in e.get_section_by_name('.symtab').iter_symbols()}
u.reg_write(UC_ARM_REG_SP,0x2003fff0);u.reg_write(UC_ARM_REG_LR,0x30000001);u.emu_start(symbols['main']|1,0x30000000,count=100000000)
row.update(result=u.reg_read(UC_ARM_REG_R0),returned=u.reg_read(UC_ARM_REG_PC)==0x30000000,cases=dict(zip(['position_read_no_fault','independent_topic8'],struct.unpack('<2I',u.mem_read(symbols['review_cases'],8)))))
code='import sys,importlib.util,unittest;sys.path.insert(0,'+repr(str(r/'PC'))+');s=importlib.util.spec_from_file_location("state_cases",'+repr(str(t/'PC/test_odometry_state_review.py'))+');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);v=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromModule(m));sys.exit(not v.wasSuccessful())'
pc=subprocess.run([sys.executable,'-B','-X','utf8','-c',code],cwd=r,capture_output=True,text=True,encoding='utf8',errors='replace');row.update(pc_exit=pc.returncode,pc_output=pc.stdout+pc.stderr);(o/'results.json').write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding='utf8')
print('ODOMETRY_STATE_ARM failures='+str(row['result'])+' cases='+json.dumps(row['cases'],separators=(',',':'))+' physical_IO=0');print('ODOMETRY_STATE_PC exit='+str(pc.returncode)+' physical_IO=0');print(row['pc_output'],end='')
sys.exit(bool(row['result'] or not row['returned'] or pc.returncode or 'warning:' in row['compile_output'].lower()))
