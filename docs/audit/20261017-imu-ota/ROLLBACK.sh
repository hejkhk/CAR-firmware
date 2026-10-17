#!/usr/bin/env bash
# File fixtures only. Never open COM/SWD, disconnect a wire, or program a board.
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
"$2" - "$here" "$1" <<'PY'
from pathlib import Path
import hashlib,json,os,struct,sys,zipfile
here=Path(sys.argv[1]).resolve();raw=Path(sys.argv[2]).absolute();root=here.parents[2]
for p in [raw,*raw.parents]:
 if p.exists() and (p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400):raise SystemExit('reparse fixture rejected')
dst=raw.resolve();allowed=(root/'validation_runs').resolve()
if dst==allowed or not dst.is_relative_to(allowed):raise SystemExit('disposable validation_runs child required')
hashes=json.loads((here/'BASELINE_HASHES.json').read_text('utf8'))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 if set(z.namelist())!=set(hashes):raise SystemExit('baseline set mismatch')
 for name,digest in hashes.items():
  b=z.read(name)
  if hashlib.sha256(b).hexdigest()!=digest:raise SystemExit('baseline hash mismatch')
  p=dst/name
  if not p.resolve().is_relative_to(dst) or p.is_symlink():raise SystemExit('fixture escape')
  p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
with zipfile.ZipFile(here/'HARDWARE_FILES.zip') as z:b=z.read('F103_PRE_FLASH_64K.bin')
h=json.loads((here/'HARDWARE_HASHES.json').read_text('utf8'))
if hashlib.sha256(b).hexdigest()!=h['F103_PRE_FLASH_64K.bin']:raise SystemExit('hardware fixture hash mismatch')
p=dst/'DEVICE_FLASH_COPY.bin'
if p.is_symlink() or not p.resolve().is_relative_to(dst):raise SystemExit('device fixture escape')
p.write_bytes(b)
for name,digest in hashes.items():
 if hashlib.sha256((dst/name).read_bytes()).hexdigest()!=digest:raise SystemExit('restoration hash mismatch')
if p.read_bytes()!=b or struct.unpack_from('<I',b,0x2000+50364-4)[0]!=20261009:raise SystemExit('device fixture restoration mismatch')
print('ROLLBACK_COPY_PASS docs=3 device_bytes=65536 build=20261009 physical_device_untouched')
PY
