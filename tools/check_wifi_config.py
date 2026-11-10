"""Static CubeMX/HAL/Keil ownership and single-host transport guards (not pin hardware tests)."""
from pathlib import Path
import argparse,json,sys,xml.etree.ElementTree as ET
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--out',type=Path);a=p.parse_args();r=a.root;rows=[]
def check(ok,detail):rows.append(dict(pass_=bool(ok),detail=detail))
def read(n):return (r/n).read_text('utf8')
ioc=dict(line.split('=',1) for line in read('F407Project/F407Project.ioc').splitlines() if '=' in line)
for k,v in [('PB0.Signal','GPIO_Input'),('PB0.GPIO_PuPd','GPIO_PULLDOWN'),('PB1.Signal','GPIO_Output'),('PB1.GPIO_ModeDefaultOutputPP','GPIO_MODE_OUTPUT_OD'),('PB6.Signal','USART1_TX'),('PB7.Signal','USART1_RX'),('USART1.BaudRate','115200')]:check(ioc.get(k)==v,k+'='+v)
for stream in ('DMA2_Stream2_IRQn','DMA2_Stream7_IRQn','USART1_IRQn'):check(stream in read('F407Project/Core/Src/main.c')+read('F407Project/Core/Src/stm32f4xx_hal_msp.c'),stream+' IRQ configured')
msp=read('F407Project/Core/Src/stm32f4xx_hal_msp.c')
for s in ('DMA2_Stream2','DMA2_Stream7','GPIO_AF7_USART1','GPIO_PIN_6|GPIO_PIN_7','DMA_PRIORITY_LOW'):check(s in msp,s)
usb=read('F407Project/USB_DEVICE/App/usb_device.c');check('if(WifiPort_Selected())return;' in usb.replace(' ',''),'USB boot-selection guard')
cdc=read('F407Project/USB_DEVICE/App/usbd_cdc_if.c');check('if(!WifiPort_Selected()) F103Link_UsbRxBytes' in cdc,'USB receive excluded in wireless')
port=read('F407Project/Core/Src/wifi_port.c');check('HAL_UART_DeInit(&huart1)' in port and '__HAL_RCC_DMA2_CLK_DISABLE()' in port,'USB deinitializes unused UART/DMA')
check('locked=1;reset(1);VehicleApp_UsbReset()' in port,'selector falling stops and latches until reboot')
link=read('F407Project/Core/Src/f103_link.c');check('WifiPort_Envelope(m->payload,m->len,F103Link_NowUs())' in link,'freshness checked at actual dispatch')
check('WifiPort_Allowed(a->cmd,a->payload,a->len,fresh)' in link,'firmware-side network allowlist')
proj=ET.fromstring(read('F407Project/MDK-ARM/F407Project.uvprojx'))
for n in ('wifi_core.c','wifi_policy.c','wifi_port.c','route_control.c'):check(sum(e.text==n for e in proj.iter('FileName'))==1,n+' exactly one Keil source')
check(ioc.get('PD8.Signal')=='USART3_TX' and ioc.get('PD9.Signal')=='USART3_RX','103-1 UART preserved')
check(ioc.get('PA2.Signal')=='USART2_TX' and ioc.get('PA3.Signal')=='USART2_RX','103-2 UART preserved')
check('0x70' in read('PC/tx_scheduler.py') and '0x71' in read('PC/tx_scheduler.py'),'route config/start share STOP cancellation lane')
result=dict(checks=rows,failures=sum(not x['pass_'] for x in rows),physical_IO=0)
if a.out:a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(result,indent=2))
print('WIFI_CONFIG checks='+str(len(rows))+' failures='+str(result['failures'])+' physical_IO=0')
for x in rows:
 if not x['pass_']:print('FAIL',x['detail'])
sys.exit(bool(result['failures']))
