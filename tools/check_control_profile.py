"""Ensure the withdrawn optional receiver is absent from the production project."""
from pathlib import Path
import argparse,json,re,sys,xml.etree.ElementTree as ET
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path)
a=p.parse_args();root=a.root.resolve();fail=[];checks=0
def check(ok,label):
 global checks
 checks+=1
 if not ok:fail.append(label)
old_files=['F407Project/Core/Inc/ir_remote.h','F407Project/Core/Src/ir_remote.c','F407Project/Core/Src/ir_receiver.c','F407Project/Tests/ir_remote_test.c','F407Project/Tests/ir_receiver_test.c','tools/run_ir_tests.py','tools/check_ir_config.py','tools/fixtures/ir_vehicle_control.c']
for name in old_files:check(not (root/name).exists(),'deleted '+name)
app=(root/'F407Project/Core/Src/vehicle_app.c').read_text('utf8')
for token in ['ir_remote.h','IrReceiver_','IrDecoder','ir_submit','ir_step','ir_active','IR_DRIVE_RPM']:
 check(token not in app,'no application hook '+token)
check(not re.search(r'case\s+0x61\s*:',app),'withdrawn command absent')
config=(root/'F407Project/Core/Inc/config.h').read_text('utf8')
check('IR_DRIVE_RPM' not in config and 'IR_MAX_HOLD_US' not in config,'no receiver configuration')
ioc=(root/'F407Project/F407Project.ioc').read_text('utf8')
check('PB0.GPIO_Label=WIFI_SELECT' in ioc and 'PB0.Signal=GPIO_Input' in ioc,'PB0 used only by wireless selector')
check('IR_RX' not in ioc and 'SH.GPXTI0.' not in ioc,'no input/EXTI0 mapping')
check(not re.search(r'^NVIC\.EXTI0_IRQn=true',ioc,re.M),'EXTI0 not enabled')
xml=ET.fromstring((root/'F407Project/MDK-ARM/F407Project.uvprojx').read_text('utf8'))
names=[x.text or '' for x in xml.findall('.//FileName')]
check(not any(x in names for x in ['ir_remote.c','ir_receiver.c']),'no Keil receiver sources')
for name in ['F407Project/Bootloader/build_release.py','tools/run_regressions.py']:
 text=(root/name).read_text('utf8')
 check(not any(x in text for x in ['IrReceiver_','IrDecoder_','check_ir_config','run_ir_tests']),'no build/test hook '+name)
check(not any('void EXTI0_IRQHandler(void)' in x.read_text('utf8') for x in (root/'F407Project/Core/Src').glob('*.c')),'no production EXTI0 handler')
if a.out:
 a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(dict(checks=checks,failures=fail,physical_IO=False),ensure_ascii=False,indent=2),'utf8')
print('CONTROL_PROFILE checks='+str(checks)+' failures='+str(len(fail)))
for x in fail:print('FAIL',x)
sys.exit(bool(fail))
