#!/usr/bin/env bash
# Only restore isolated document files; never touch firmware, COM/SWD or main.
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
"$2" - "$here" "$1" <<'PY'
from pathlib import Path
import hashlib,json,sys,zipfile
here=Path(sys.argv[1]).resolve();raw=Path(sys.argv[2]).absolute();root=here.parents[2]
for p in [raw,*raw.parents]:
 if p.exists() and (p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400):raise SystemExit('reparse fixture rejected')
dst=raw.resolve();allowed=(root/'validation_runs').resolve()
if dst==allowed or not dst.is_relative_to(allowed):raise SystemExit('validation_runs child fixture required')
hashes=json.loads((here/'BASELINE_HASHES.json').read_text('utf8'))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 if set(z.namelist())!=set(hashes):raise SystemExit('baseline file set')
 for n,h in hashes.items():
  b=z.read(n);p=dst/n
  if hashlib.sha256(b).hexdigest()!=h or p.is_symlink() or not p.resolve().is_relative_to(dst):raise SystemExit('baseline hash/path')
  p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
for n,h in hashes.items():
 if hashlib.sha256((dst/n).read_bytes()).hexdigest()!=h:raise SystemExit('restore mismatch')
print('ROLLBACK_AUDIT_PASS documents=3 restored=pre_audit source_and_hardware_untouched')
PY
