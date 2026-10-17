"""实际PC默认目录和包解析；不创建GUI或打开串口。"""
from pathlib import Path
import json
import sys
root=Path(sys.argv[1]).resolve();mode=sys.argv[2];sys.path.insert(0,str(root/'PC'))
from firmware_update import RELEASE, PACKAGES, read_image
relative='固件/OTA' if mode=='modified' else 'F407Project/Bootloader/release'
if RELEASE != root/relative:raise SystemExit('PC_DEFAULT_MISMATCH')
versions=[]
for target,name in enumerate(PACKAGES):
    value=read_image(RELEASE/name,target,True)
    if value['version']!=20261017:raise SystemExit('VERSION_CHANGED')
    if value['image']!=(root/'F407Project/Bootloader/release'/name).read_bytes():raise SystemExit('PAYLOAD_CHANGED')
    versions.append(value['version'])
print(json.dumps(dict(pc_default=relative,package_versions=versions),ensure_ascii=False,sort_keys=True))
print(mode.upper()+'_PC_FIRMWARE_PATH_PASS')
