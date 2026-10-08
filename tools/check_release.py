"""Verify release hashes, source snapshot, HEX checksums/addresses and image vectors."""
from pathlib import Path
import hashlib,json,struct

root=Path(__file__).resolve().parents[1];dist=root/'F407Project/Bootloader/release'
manifest=json.loads((dist/'SHA256.json').read_text())
assert len(manifest)==9
for name,row in manifest.items():
 data=(dist/name).read_bytes()
 assert len(data)==row['size'] and hashlib.sha256(data).hexdigest()==row['sha256'],name

def hex_bytes(path):
 data={};upper=0;ended=False
 for line in path.read_text().splitlines():
  assert not ended and line.startswith(':')
  rec=bytes.fromhex(line[1:]);assert len(rec)==rec[0]+5 and sum(rec)%256==0
  n=rec[0];addr=int.from_bytes(rec[1:3],'big');kind=rec[3];payload=rec[4:-1]
  if kind==4:assert n==2;upper=int.from_bytes(payload,'big')<<16
  elif kind==0:
   for off,b in enumerate(payload):
    absolute=upper+addr+off;assert absolute not in data;data[absolute]=b
  elif kind==1:assert n==0;ended=True
  else:raise AssertionError('Unexpected HEX record')
 assert ended
 return data

for node,name in enumerate(['F407','F103_IMU','F103_ARM']):
 image=(dist/(name+'_OTA.bin')).read_bytes();base=0x08020000 if node==0 else 0x08002000
 limit=0x20000 if node==0 else 0xdc00;ram_end=0x20020000 if node==0 else 0x20005000
 sp,pc=struct.unpack_from('<II',image)
 assert 0x20000000<sp<=ram_end and not sp&7 and pc&1 and base<pc<base+len(image)-16
 assert len(image)<=limit
 magic,target,start,version=struct.unpack_from('<4I',image,len(image)-16)
 assert (magic,target,start)==(0x3241544f,node,base)
 boot=hex_bytes(dist/(name+'_BOOT.hex'));first=hex_bytes(dist/(name+'_FIRST_INSTALL.hex'))
 assert min(boot)==0x08000000 and max(boot)<(0x08008000 if node==0 else 0x08002000)
 assert all(first[a]==b for a,b in boot.items())
 assert bytes(first[a] for a in range(base,base+len(image)))==image
 print(name,'VERSION',version,'APP_BYTES',len(image),'VECTOR',hex(sp),hex(pc),'HEX PASS')
build=json.loads((dist/'BUILD_MANIFEST.json').read_text())
assert build['artifacts']==manifest and build['hardware_validated'] is False
for path,sha in build['source_sha256'].items():
 assert hashlib.sha256((root/path).read_bytes()).hexdigest()==sha,path
print('RELEASE CHECK PASS: 9 artifacts, source snapshot, HEX checksums/non-overlap, boot/app vectors, target/version tails')
