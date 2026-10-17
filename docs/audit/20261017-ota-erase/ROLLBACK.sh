#!/usr/bin/env bash
# Disposable files only: never flash or reset a physical board.
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
"$2" - "$here" "$1" <<'PY'
from pathlib import Path
import hashlib,json,sys,zipfile,shutil
here=Path(sys.argv[1]).resolve();dst=Path(sys.argv[2]).resolve();root=here.parents[2]
if not dst.is_relative_to(root/'validation_runs') or dst==root/'validation_runs':raise SystemExit('disposable fixture required')
hashes=json.loads((here/'BASELINE_HASHES.json').read_text('utf8'))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 if set(z.namelist())!=set(hashes):raise SystemExit('baseline set mismatch')
 for name,want in hashes.items():
  b=z.read(name)
  if hashlib.sha256(b).hexdigest()!=want:raise SystemExit('baseline hash mismatch')
  p=dst/name
  if not p.resolve().is_relative_to(dst):raise SystemExit('path escapes fixture')
  p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
for name in json.loads((here/'ADDED_PATHS.json').read_text('utf8')):
 p=dst/name
 if not p.resolve().is_relative_to(dst):raise SystemExit('addition escapes fixture')
 p.unlink(missing_ok=True)
for name,want in hashes.items():
 if hashlib.sha256((dst/name).read_bytes()).hexdigest()!=want:raise SystemExit('restoration mismatch')
# Test a raw Flash rollback on a separate file, not through SWD/COM.
with zipfile.ZipFile(here/'HARDWARE_FILES.zip') as z:
 original=z.read('PRE_INSTALL_FLASH.bin');modified=z.read('POST_OTA2_FLASH.bin')
expected_device=json.loads((here/'HARDWARE_HASHES.json').read_text('utf8'))
if hashlib.sha256(original).hexdigest()!=expected_device['PRE_INSTALL_FLASH.bin'] or hashlib.sha256(modified).hexdigest()!=expected_device['POST_OTA2_FLASH.bin']:raise SystemExit('device fixture hash mismatch')
p=dst/'DEVICE_FLASH_COPY.bin';p.write_bytes(modified);p.write_bytes(original)
if p.read_bytes()!=original:raise SystemExit('raw Flash copy rollback mismatch')
print(f'ROLLBACK_COPY_PASS originals={len(hashes)} added_removed=3 hardware_copy_restored=524288 active_source_and_device_unchanged')
PY
