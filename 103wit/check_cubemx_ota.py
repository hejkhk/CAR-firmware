"""Read-only post-CubeMX OTA integration check. Does not modify or flash hardware."""
from pathlib import Path
import sys,re,xml.etree.ElementTree as ET
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent
issues=[]
def check(ok,label):
 if not ok:issues.append(label)
def read(p):return (root/p).read_text(encoding='utf-8-sig')
d=dict(line.split('=',1) for line in read('103wit.ioc').splitlines() if '=' in line)
expected={'NVIC.PriorityGroup':'NVIC_PRIORITYGROUP_4','PA4.Signal':'GPIO_Output','PA4.PinState':'GPIO_PIN_SET','PA4.GPIO_Label':'FLASH_CS',
 'PA5.Signal':'SPI1_SCK','PA6.Signal':'SPI1_MISO','PA7.Signal':'SPI1_MOSI',
 'SPI1.Mode':'SPI_MODE_MASTER','SPI1.BaudRatePrescaler':'SPI_BAUDRATEPRESCALER_16',
 'SPI1.NSS':'SPI_NSS_SOFT','USART1.BaudRate':'460800','TIM2.Prescaler':'71','TIM2.Period':'9999',
 'Dma.USART1_RX.0.Mode':'DMA_CIRCULAR','Dma.USART1_TX.1.Mode':'DMA_NORMAL',
 'ProjectManager.KeepUserCode':'true','ProjectManager.BackupPrevious':'true','ProjectManager.DeletePrevious':'false'}
for k,v in expected.items():
 # CubeMX omits default settings on save. Check the generated C as well below.
 check(d.get(k,v if k=='SPI1.NSS' else None)==v,k+'='+v)
for prefix,count in [('Mcu.IP','Mcu.IPNb'),('Mcu.Pin','Mcu.PinsNb')]:
 items=[d.get(prefix+str(i)) for i in range(int(d[count]))]
 check(None not in items and len(set(items))==len(items),prefix+' index continuity')
main=read('Core/Src/main.c');conf=read('Core/Inc/stm32f1xx_hal_conf.h');msp=read('Core/Src/stm32f1xx_hal_msp.c')
for token in ['MX_SPI1_Init();','hspi1.Init.NSS = SPI_NSS_SOFT','hspi1.Init.BaudRatePrescaler = SPI_BAUDRATEPRESCALER_16','OtaHealth_Init();','OtaHealth_Poll();','SCB->VTOR = 0x08002000u','Gateway_Process();','FLASH_CS_Pin']:
 check(token in main,'main.c: '+token)
check(bool(re.search(r'^#define HAL_SPI_MODULE_ENABLED\b',conf,re.M)),'HAL SPI enabled')
check('void HAL_SPI_MspInit' in msp,'SPI GPIO MSP')
tree=ET.fromstring(read('MDK-ARM/103wit.uvprojx'))
for tag in ['IROM','OCR_RVCT4']:
 el=tree.find('.//'+tag)
 region=(int(el.findtext('StartAddress','0'),16),int(el.findtext('Size','0'),16)) if el is not None else None
 # Keil may restore IROM's device-default description when saving. The
 # effective configured RO region is OCR_RVCT4; verify generated image too.
 allowed={(0x08002000,0xDC00)}
 if tag=='IROM':allowed.add((0x08000000,0x10000))
 check(region in allowed,tag+' app/device memory description')
names={el.text for el in tree.findall('.//FileName')}
for name in ['ota_engine.c','ota_port.c','ota_health.c','stm32f1xx_hal_spi.c']:check(name in names,'Keil source: '+name)
for key,prio in [('TIM2',1),('I2C1_EV',2),('I2C1_ER',2),('USART1',3),('DMA1_Channel4',3),('DMA1_Channel5',3)]:
 parts=d.get('NVIC.'+key+'_IRQn','').replace('\\', '').split(':');check(len(parts)>1 and parts[:2]==['true',str(prio)],'NVIC '+key)
check((root.parent/'F407Project/Bootloader/boot_engine.c').is_file(),'sibling shared boot engine')
if issues:
 print('CONFIG FAIL: '+'; '.join(issues));sys.exit(1)
print('CONFIG PASS: SPI1/CS, existing IMU peripherals, OTA hooks, sources and 55KiB app partition.')
