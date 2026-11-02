from pathlib import Path
import subprocess,sys,zlib,struct,json,hashlib,re
ROOT=Path(__file__).resolve().parents[2] # sibling F407Project and 103wit projects
B=ROOT/'F407Project/Bootloader';K=Path(r'C:\Keil_v5\ARM\ARMCC\bin')
VERSION=2026110205
DIST=B/'release';DIST.mkdir(exist_ok=True)

def require(condition, message):
    # 发布校验在 -O/-OO 下也必须执行，不能使用会被移除的 assert。
    if not condition:
        raise AssertionError(message)


# 构建号统一到共享头；任何对外回报/包版本漏同步都在编译前拒绝。
version_header=(ROOT/'F407Project/Core/Inc/firmware_version.h').read_text(encoding='utf8')
require(int(re.search(r'#define CAR_FIRMWARE_BUILD_ID\s+(\d+)u',version_header)[1])==VERSION,'Shared C build ID differs from package')
require('#define F407_BUILD_ID            CAR_FIRMWARE_BUILD_ID' in (ROOT/'F407Project/Core/Src/f103_link.c').read_text(encoding='utf8'),'F407 protocol build must use shared ID')
require('VW_P32(r+4,CAR_FIRMWARE_BUILD_ID)' in (ROOT/'F407Project/Core/Src/vehicle_app.c').read_text(encoding='utf8'),'F407 status build must use shared ID')
require('#define GW_BUILD_ID             CAR_FIRMWARE_BUILD_ID' in (ROOT/'103wit/Core/Src/module_gateway.c').read_text(encoding='utf8'),'IMU protocol build must use shared ID')

# 生成前先核对 CubeMX/Keil 的正式配置，不能用旧 AXF 掩盖正式工程的缺源或分区错误。
for guard in [ROOT/'103arm/check_cubemx_ota.py',ROOT/'103wit/check_cubemx_ota.py',ROOT/'F407Project/Tests/check_pps_config.py',ROOT/'tools/check_wifi_config.py']:
 p=subprocess.run([sys.executable,'-X','utf8',str(guard)],capture_output=True,text=True,errors='replace')
 print(p.stdout+p.stderr,end='')
 if p.returncode:raise RuntimeError('Configuration guard failed: '+str(guard))

from release_inputs import source_inputs

def axf_inputs():
 return {folder:hashlib.sha256((ROOT/folder/'MDK-ARM'/folder/(folder+'.axf')).read_bytes()).hexdigest()
         for folder in ['F407Project','103wit','103arm']}

if '--no-rebuild' in sys.argv:
 previous=json.loads((DIST/'BUILD_MANIFEST.json').read_text(encoding='utf-8'))
 # 仅用于同一源快照的重复打包。源或 AXF 变化都要求全量重建，不能给旧 AXF 贴新源指纹。
 require(previous['source_sha256']==source_inputs(ROOT), 'Sources changed; perform full rebuild')
 require(previous['application_axf_sha256']==axf_inputs(), 'AXF changed; perform full rebuild')
def run(a):
 p=subprocess.run([str(x) for x in a],capture_output=True,text=True,errors='replace');print(p.stdout+p.stderr,end='')
 if p.returncode or 'warning:' in (p.stdout+p.stderr).lower():raise RuntimeError(str(a))
def record(addr,kind,data):
 raw=bytes([len(data),addr>>8,addr&255,kind])+bytes(data);return ':'+raw.hex().upper()+f'{(-sum(raw))&255:02X}'
def hexfile(parts,path):
 lines=[];upper=None;used=set()
 for base,data in sorted(parts):
  for off in range(0,len(data),16):
   a=base+off;block=data[off:off+16]
   if a>>16!=upper:upper=a>>16;lines.append(record(0,4,struct.pack('>H',upper)))
   require(not any(x in used for x in range(a,a+len(block))), 'Release invariant failed')
   used.update(range(a,a+len(block)));lines.append(record(a&65535,0,block))
 lines.append(':00000001FF');path.write_text('\n'.join(lines)+'\n',encoding='ascii')
apps={}
for node,folder in [(0,'F407Project'),(1,'103wit'),(2,'103arm')]:
 proj=ROOT/folder
 if '--no-rebuild' not in sys.argv:
  startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
  log=DIST/(folder+'_rebuild.log')
  p=subprocess.run([r'C:\Keil_v5\UV4\UV4.exe','-r',str(proj/'MDK-ARM'/(folder+'.uvprojx')),'-j0','-t',folder,'-o',str(log)],startupinfo=startup)
  require(p.returncode==0 and '0 Error(s), 0 Warning(s)' in log.read_text(errors='replace'), 'Release invariant failed')
 rawpath=proj/'MDK-ARM'/folder/'application.raw.bin'
 run([K/'fromelf.exe','--bin','--output',rawpath,proj/'MDK-ARM'/folder/(folder+'.axf')])
 raw=rawpath.read_bytes();base=0x08020000 if node==0 else 0x08002000
 if node==0:
  # Weak inert hooks keep independent legacy control tests linkable; a release MUST use the real port.
  link_map=(proj/'MDK-ARM'/folder/(folder+'.map')).read_text(errors='replace')
  for symbol,owner in [('VehicleApp_OdometryEchoReady','vehicle_app'),('Odometry_Init','odometry_port'),('Odometry_Start','odometry_port'),('Odometry_Configure','odometry_port'),('Odometry_CanRx','odometry_port'),('Odometry_CanTx','odometry_port'),('Odometry_CanCancelled','odometry_port'),('Odometry_Telemetry','odometry_port'),('OdomEKF_Wheels','odometry_ekf'),('OdomEKF_Gyro','odometry_ekf'),('WifiPort_Selected','wifi_port'),('WifiPort_Tick','wifi_port'),('WifiCore_Byte','wifi_core'),('Route_Step','route_control'),('Route_Configure','route_control'),('Route_Start','route_control'),('Route_Stop','route_control'),('Odometry_GetSnapshot','odometry_port'),('F103Link_Wireless','f103_link'),('WifiPort_Start','wifi_port'),('WifiPort_Allowed','wifi_port'),('WifiPort_Envelope','wifi_port')]:
   require(re.search(r'^\s*'+symbol+r'\s+0x[0-9a-fA-F]+\s+Thumb Code\s+\d+\s+'+owner+r'\.o',link_map,re.M), 'Live odometry not linked: '+symbol)
 image=raw+struct.pack('<4I',0x3241544F,node,base,VERSION)
 require(len(image)<=(0x20000 if node==0 else 0xDC00), 'Release invariant failed')
 sp,pc=struct.unpack_from('<II',image);require(base<pc<base+len(raw) and pc&1 and not sp&7, 'Release invariant failed')
 apps[node]=image;(proj/'MDK-ARM'/folder/'application.bin').write_bytes(image)
 (DIST/(['F407','F103_IMU','F103_ARM'][node]+'_OTA.bin')).write_bytes(image)
for node in [0,1,2]:
 name=['F407','F103_IMU','F103_ARM'][node];out=B/'build'/name;out.mkdir(parents=True,exist_ok=True)
 proj=ROOT/('F407Project' if node==0 else '103wit');fam='f4' if node==0 else 'f1';chip='STM32F407xx' if node==0 else 'STM32F103xB';cpu='Cortex-M4' if node==0 else 'Cortex-M3'
 defines=['-D'+chip,'-DBOOT_NODE='+str(node)]+(['-DBOOT_F407'] if node==0 else [])
 if node in apps:defines+=['-DFACTORY_SIZE='+str(len(apps[node])),'-DFACTORY_CRC='+hex(zlib.crc32(apps[node])),'-DFACTORY_VERSION='+str(VERSION)]
 inc=['-I'+str(B),'-I'+str(proj/'Drivers/CMSIS/Include'),'-I'+str(proj/f'Drivers/CMSIS/Device/ST/STM32{fam.upper()}xx/Include')]
 objs=[]
 for src in [B/'boot_engine.c',B/'boot_port.c',B/'boot_main.c',proj/f'Core/Src/system_stm32{fam}xx.c']:
  obj=out/(src.stem+'.o');run([K/'armcc.exe','--cpu='+cpu,'--fpu=SoftVFP','--c99','-O2','--split_sections',*defines,*inc,'-c',src,'-o',obj]);objs.append(obj)
 startup=proj/'MDK-ARM'/('startup_stm32f407xx.s' if node==0 else 'startup_stm32f103xb.s')
 obj=out/'startup.o';run([K/'armasm.exe','--cpu='+cpu,startup,'-o',obj]);objs.append(obj)
 size='0x8000' if node==0 else '0x2000';ram='0x20000' if node==0 else '0x5000'
 sct=out/'boot.sct';sct.write_text(f'LR_BOOT 0x08000000 {size} {{ ER_BOOT 0x08000000 {size} {{ startup.o (RESET, +First) *(InRoot$$Sections) .ANY (+RO) }} RW_IRAM 0x20000000 {ram} {{ .ANY (+RW +ZI) }} }}')
 axf=out/(name+'.axf');run([K/'armlink.exe',*objs,'--scatter',sct,'--entry=Reset_Handler','--map','--info=sizes','--list',out/'boot.map','-o',axf])
 binary=out/(name+'.bin');run([K/'fromelf.exe','--bin','--output',binary,axf]);boot=binary.read_bytes();require(len(boot)<=int(size,16), 'Release invariant failed')
 hexfile([(0x08000000,boot)],DIST/(name+'_BOOT.hex'))
 if node in apps:
  parts=[(0x08000000,boot),(0x08020000 if node==0 else 0x08002000,apps[node])]
  if node==0:parts.append((0x08008000,b'\xff'*0x8000)) # clear both metadata sectors on FIRST SWD install only
  hexfile(parts,DIST/(name+'_FIRST_INSTALL.hex'))
 print(name,'BOOT_BYTES',len(boot),'APP_BYTES',len(apps.get(node,b'')),'EXIT 0')
manifest={p.name:{'size':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in DIST.iterdir() if p.suffix in ('.hex','.bin')}
(DIST/'SHA256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
# 新清单保留完整源/配置指纹；Git 基线与脏工作区状态分开记，不能把旧 HEAD 当作本次源快照。
inputs=source_inputs(ROOT)
git=subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,text=True)
dirty=subprocess.run(['git','status','--porcelain'],cwd=ROOT,capture_output=True,text=True)
evidence={'package_version':VERSION,'git_base_commit':git.stdout.strip() if git.returncode==0 else None,
          'worktree_dirty':bool(dirty.stdout) if dirty.returncode==0 else None,
          'source_sha256':inputs,'application_axf_sha256':axf_inputs(),'artifacts':manifest,'hardware_validated':False,
          'source_note':'Source/config/test Python/C/C++/ASM files under three projects, root PC and tools, excluding build/release; not a claim that every recorded file is a linker dependency.'}
(DIST/'BUILD_MANIFEST.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
print('PACKAGING PASS; FIRST_INSTALL is for SWD; OTA.bin is for PC; all three application targets included; ARM motion locked pending commissioning')

# Publish a separate end-user folder only after the strict release checks pass.
sys.path.insert(0,str(ROOT/'tools'))
from publish_firmware import publish
publish(ROOT)
