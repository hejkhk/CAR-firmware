"""Post-CubeMX static guard for the PPS integration; no board access."""
from pathlib import Path
import re,sys,xml.etree.ElementTree as ET
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[2]
checks=[]
def read(name):return (root/name).read_text(encoding="utf-8-sig")
def check(ok,label):
    checks.append((bool(ok),label))
def required(name,tokens):
    s=read(name)
    for t in tokens:check(t in s,name+": "+t)
def ioc(name):return dict(l.split("=",1) for l in read(name).splitlines() if "=" in l)
a=ioc("F407Project/F407Project.ioc");b=ioc("103wit/103wit.ioc")
for key,value in {"PA1.Signal":"S_TIM5_CH2","TIM5.Prescaler":"83","TIM5.OCMode_2":"TIM_OCMODE_TOGGLE","RCC.APB1TimFreq_Value":"84000000"}.items():check(a.get(key)==value,"F407 "+key)
for key,value in {"PA8.Signal":"S_TIM1_CH1","TIM1.Prescaler":"71","TIM2.Prescaler":"71","TIM2.Period":"9999","RCC.APB2TimFreq_Value":"72000000","NVIC.PriorityGroup":"NVIC_PRIORITYGROUP_4"}.items():check(b.get(key)==value,"F103 "+key)
for d,key,priority in [(a,"TIM5",3),(b,"TIM1_UP",1),(b,"TIM1_CC",1)]:
    parts=d.get("NVIC."+key+"_IRQn","").replace(chr(92),"").split(":")
    check(parts[:3]==["true",str(priority),"0"],key+" IRQ priority")
required("F407Project/Core/Src/main.c",["htim5.Init.Period = 4294967295;","sConfigOC.OCMode = TIM_OCMODE_TOGGLE;","sConfigOC.Pulse = 1000000;","TIM_CHANNEL_2","HAL_TIM_ACTIVE_CHANNEL_2","PpsOutput_CompareIrq();","VehicleTime_Overflow();"])
required("103wit/Core/Src/main.c",["htim1.Init.Period = 65535;","TIM_ICSELECTION_DIRECTTI","TIM_INPUTCHANNELPOLARITY_RISING","TIM_ICPSC_DIV1","sConfigIC.ICFilter = 0;","MX_TIM1_Init();","OtaHealth_Poll();","SCB->VTOR = 0x08002000u"])
required("103wit/Core/Src/stm32f1xx_it.c",["#include \"pps_capture.h\"","if (htim1.Instance == TIM1) { PpsCapture_Irq(); return; }"])
required("103wit/Core/Src/imu_vqf.cpp",["PpsCapture_Init();","PpsCapture_NowUs();"])
required("F407Project/Core/Src/vehicle_app.c",["VehicleTime_Init();PpsOutput_Init();F103Link_Init();"])
for path,marker in [("F407Project/Core/Src/freertos.c","Includes"),("F407Project/USB_DEVICE/App/usbd_cdc_if.c","INCLUDE")]:
    region=read(path).split("/* USER CODE BEGIN "+marker+" */")[1].split("/* USER CODE END "+marker+" */")[0]
    check('#include "vehicle_app.h"' in region,path+" regenerated include protection")
for folder,port,base,size in [("F407Project","pps_output.c",0x08020000,0x20000),("103wit","pps_capture.c",0x08002000,0xdc00)]:
    xml=ET.fromstring(read(folder+"/MDK-ARM/"+folder+".uvprojx"))
    names={x.text for x in xml.findall(".//FileName")}
    check({port,"pps_core.c"}<=names,folder+" Keil PPS sources")
    if folder=="F407Project":check({"odometry_ekf.c","odometry_live.c","odometry_port.c"}<=names,"F407 live odometry sources")
    for tag in ("IROM","OCR_RVCT4"):
        el=xml.find(".//"+tag)
        region=(int(el.findtext("StartAddress"),16),int(el.findtext("Size"),16)) if el is not None else None
        allowed={(base,size)}
        if tag=="IROM":allowed.add((0x08000000,0x80000 if folder=="F407Project" else 0x10000))
        check(region in allowed,folder+" "+tag+" OTA/device memory description")
failed=[label for ok,label in checks if not ok]
if failed:raise SystemExit("PPS CONFIG FAIL: "+"; ".join(failed))
print("PPS CONFIG PASS:",len(checks),"checks; clocks/pins/IRQ/USER hooks/OTA partitions")
