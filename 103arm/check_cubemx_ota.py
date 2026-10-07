"""Fail on generated configuration drift before packaging or flashing."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET
R=Path(__file__).resolve().parent
ioc=dict(line.split('=',1) for line in (R/'103arm.ioc').read_text().splitlines() if '=' in line)
checks=0
def check(ok, name):
 global checks
 checks+=1
 assert ok, name
for k,v in {
 'RCC.PLLMUL':'RCC_PLL_MUL9','RCC.PLLSourceVirtual':'RCC_PLLSOURCE_HSE',
 'RCC.SYSCLKFreq_VALUE':'72000000','RCC.APB1Freq_Value':'36000000','RCC.APB2Freq_Value':'72000000',
 'PA11.Signal':'CAN_RX','PA12.Signal':'CAN_TX','CAN.CalculateBaudRate':'500000',
 'USART1.BaudRate':'1000000','Dma.USART1_RX.0.Mode':'DMA_CIRCULAR','Dma.USART1_TX.1.Mode':'DMA_NORMAL',
 'PA9.Signal':'USART1_TX','PA10.Signal':'USART1_RX','PA4.GPIO_Label':'FLASH_CS','PA4.PinState':'GPIO_PIN_SET',
 'PA5.Signal':'SPI1_SCK','PA6.Signal':'SPI1_MISO','PA7.Signal':'SPI1_MOSI',
 'SPI1.BaudRatePrescaler':'SPI_BAUDRATEPRESCALER_16','PA8.Signal':'S_TIM1_CH1',
 'TIM1.Prescaler':'71','TIM2.Prescaler':'71','TIM2.Period':'999',
 'NVIC.PriorityGroup':'NVIC_PRIORITYGROUP_4','IWDG.Prescaler':'IWDG_PRESCALER_64','IWDG.Reload':'1249',
 'ProjectManager.DeletePrevious':'false','ProjectManager.KeepUserCode':'true',
 'PA13.Mode':'Serial_Wire','PA14.Mode':'Serial_Wire',
}.items():check(ioc.get(k)==v,k)
for pin,label in zip([0,1,10,11,12,13,14],['HOME_J1','HOME_J2','HOME_J3','HOME_J4','HOME_J5','HOME_J6','ESTOP_IN']):
 for key,value in [('GPIO_Label',label),('GPIO_PuPd','GPIO_PULLUP'),('GPIO_ModeDefaultEXTI','GPIO_MODE_IT_RISING_FALLING')]:
  check(ioc.get(f'PB{pin}.{key}')==value,f'PB{pin}.{key}')
for irq,priority in [('EXTI0',0),('EXTI1',0),('EXTI15_10',0),('TIM1_CC',1),('TIM1_UP',1),('TIM2',4),('DMA1_Channel4',3),('DMA1_Channel5',3),('USART1',3),('USB_HP_CAN1_TX',3),('USB_LP_CAN1_RX0',2),('CAN1_SCE',2)]:
 check(ioc['NVIC.'+irq+'_IRQn'].replace('\\','').split(':')[:3]==['true',str(priority),'0'],irq)
s=(R/'Core/Src/main.c').read_text();irq=(R/'Core/Src/stm32f1xx_it.c').read_text();msp=(R/'Core/Src/stm32f1xx_hal_msp.c').read_text()
for token in ['SCB->VTOR=0x08002000u','ArmNode_Init();','ArmNode_Process();','hcan.Init.AutoRetransmission = ENABLE','htim1.Init.Period = 65535','htim1.Init.Prescaler = 71','htim2.Init.Period = 999','huart1.Init.BaudRate = 1000000','GPIO_MODE_IT_RISING_FALLING']:
 check(token in s,token)
check(irq.count('PpsCapture_Irq();')==2,'TIM1 capture/update hooks')
check('HAL_CAN_IRQHandler(&hcan)' in irq,'CAN ISR')
check('GPIO_PIN_11' in msp and 'GPIO_PIN_12' in msp,'CAN pins generated')
p=ET.parse(R/'MDK-ARM/103arm.uvprojx')
check(p.findtext('.//IROM/StartAddress')=='0x08002000','link address')
check(p.findtext('.//IROM/Size')=='0xDC00','55 KiB app')
check(p.findtext('.//OCR_RVCT4/StartAddress')=='0x08002000','linker region')
files=[e.text for e in p.findall('.//FileName')]
for name in ['arm_node.c','arm_motor.c','vehicle_wire.c','pps_capture.c','pps_core.c','ota_engine.c','ota_port.c','ota_health.c']:
 check(name in files,'source '+name)
check('BOOT_NODE 2' in (R/'Core/Src/ota_port.c').read_text(),'OTA target 2')
print(f'ARM CONFIG PASS: {checks} checks; CAN PA11/12; dual-edge inputs; 1 MHz PPS; UART DMA; motion locked; 55 KiB OTA partition')
