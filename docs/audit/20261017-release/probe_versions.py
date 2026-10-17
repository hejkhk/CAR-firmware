"""只读检查源构建字段、实际OTA尾标和生产PC包解析；不操作设备。"""
from pathlib import Path
import importlib.util
import json
import re
import struct
import sys

root=Path(sys.argv[1]).resolve();expected=int(sys.argv[2]);sys.path.insert(0,str(root/'PC'))
from firmware_update import read_image
dist=root/'F407Project/Bootloader/release'
fields={}
for label,filename,pattern in (
    ('builder','F407Project/Bootloader/build_release.py',r'^VERSION=(\d+)$'),
    ('f407_protocol','F407Project/Core/Src/f103_link.c',r'^#define F407_BUILD_ID\s+(\d+)u'),
    ('f407_vehicle','F407Project/Core/Src/vehicle_app.c',r'VW_P32\(r\+4,(\d+)\)'),
    ('imu','103wit/Core/Src/module_gateway.c',r'^#define GW_BUILD_ID\s+(\d+)u'),
):
    match=re.search(pattern,(root/filename).read_text('utf8'),re.M)
    if not match or int(match[1])!=expected:raise SystemExit('SOURCE_BUILD_MISMATCH: '+label)
    fields[label]=int(match[1])
if json.loads((dist/'BUILD_MANIFEST.json').read_text('utf8'))['package_version']!=expected:
    raise SystemExit('MANIFEST_VERSION_MISMATCH')
packages=[]
for target,name in enumerate(('F407','F103_IMU','F103_ARM')):
    path=dist/(name+'_OTA.bin');data=path.read_bytes()
    tail=struct.unpack_from('<4I',data,len(data)-16)
    base=0x08020000 if target==0 else 0x08002000
    if tail!=(0x3241544F,target,base,expected):raise SystemExit('OTA_TAIL_MISMATCH')
    parsed=read_image(path,target,True)
    if parsed['version']!=expected:raise SystemExit('PC_PACKAGE_PARSE_MISMATCH')
    packages.append(dict(name=path.name,target=target,version=parsed['version'],bytes=len(data)))
print(json.dumps(dict(source_build_fields=fields,packages=packages),sort_keys=True))
print('VERSION_PROBE_PASS',expected)
