"""Guard the custom PB0/EXTI0 receiver after CubeMX regeneration; no physical IO."""
from pathlib import Path
import sys,xml.etree.ElementTree as ET
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[1]
def read(p):return (root/p).read_text('utf8')
checks=[]
def check(ok,label):checks.append((bool(ok),label))
ioc=dict(x.split('=',1) for x in read('F407Project/F407Project.ioc').splitlines() if '=' in x)
for k,v in {'PB0.Signal':'GPXTI0','PB0.GPIO_PuPd':'GPIO_PULLUP','PB0.GPIO_ModeDefaultEXTI':'GPIO_MODE_IT_RISING_FALLING','PB0.GPIO_Label':'IR_RX'}.items():check(ioc.get(k)==v,k)
xml=ET.fromstring(read('F407Project/MDK-ARM/F407Project.uvprojx'))
names=[x.text for x in xml.findall('.//FileName')]
for n in ['ir_receiver.c','ir_remote.c']:check(names.count(n)==1,'Keil '+n)
port=read('F407Project/Core/Src/ir_receiver.c')
for token in ['gpio.Pin=GPIO_PIN_0','__HAL_RCC_GPIOB_CLK_ENABLE()','GPIO_MODE_IT_RISING_FALLING','HAL_GPIO_Init(GPIOB,&gpio)','HAL_NVIC_SetPriority(EXTI0_IRQn,4,0)','HAL_NVIC_EnableIRQ(EXTI0_IRQn)','GPIOB->IDR','__HAL_GPIO_EXTI_CLEAR_IT(GPIO_PIN_0)','VehicleTime_NowUs()']:
 check(token in port,'port '+token)
owners=[p.name for p in (root/'F407Project/Core/Src').glob('*.c') if 'void EXTI0_IRQHandler(void)' in p.read_text('utf8')]
check(owners==['ir_receiver.c'],'single IRQ owner (custom port, not generated duplicate)')
check('IrReceiver_Init();' in read('F407Project/Core/Src/vehicle_app.c'),'application init')
check('ir_step();' in read('F407Project/Core/Src/vehicle_app.c'),'motor task service')
release=read('F407Project/Bootloader/build_release.py')
check("('IrReceiver_Take','ir_receiver')" in release and "('IrDecoder_Edge','ir_remote')" in release,'release rejects weak hooks')
failed=[label for ok,label in checks if not ok]
print('IR_CONFIG',len(checks),'checks; failures='+str(len(failed)))
for x in failed:print(x)
sys.exit(bool(failed))
