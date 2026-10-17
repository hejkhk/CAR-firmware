#!/usr/bin/env bash
# Restore a disposable fixture only; never change active firmware.
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
"$2" - "$here" "$1" <<'PY'
from pathlib import Path
import hashlib,json,sys,zipfile
here=Path(sys.argv[1]).resolve();target=Path(sys.argv[2]).resolve();root=here.parents[2]
if not target.is_relative_to(root/'validation_runs') or target==root/'validation_runs':raise SystemExit('ROLLBACK_REJECTED: disposable fixture required')
expected=json.loads((here/'BASELINE_HASHES.json').read_text('utf8'))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
    if set(z.namelist())!=set(expected):raise SystemExit('baseline set mismatch')
    for name,digest in expected.items():
        data=z.read(name);p=target/name
        if not p.resolve().is_relative_to(target) or hashlib.sha256(data).hexdigest()!=digest:raise SystemExit('baseline/target invalid')
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
added=json.loads((here/'ADDED_PATHS.json').read_text('utf8'))
for name in added:
    p=target/name
    if Path(name).is_absolute() or '..' in Path(name).parts or not p.resolve().is_relative_to(target):raise SystemExit('addition escapes fixture')
    if p.exists() or p.is_symlink():p.unlink()
for name in ('固件/OTA','固件/STLink','固件'):
    p=target/name
    if p.exists():p.rmdir()  # 仅已知空目录；不递归删除未知内容。
for name,digest in expected.items():
    if hashlib.sha256((target/name).read_bytes()).hexdigest()!=digest:raise SystemExit('restore mismatch')
print('ROLLBACK_RESTORED',len(expected),'ORIGINALS; REMOVED',len(added),'ADDITIONS; ACTIVE_SOURCE_UNCHANGED')
PY
