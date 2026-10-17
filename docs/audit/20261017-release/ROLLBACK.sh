#!/usr/bin/env bash
# Restore only a disposable PC fixture under this checkout's validation_runs.
# Usage: bash ROLLBACK.sh TARGET_ROOT PYTHON_EXECUTABLE
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
"${2:-python}" - "$here" "${1:?disposable target required}" <<'PY'
import hashlib,json,sys,zipfile
from pathlib import Path
here=Path(sys.argv[1]).resolve();target=Path(sys.argv[2]).resolve();root=here.parents[2]
if not target.is_relative_to(root/'validation_runs') or target==root/'validation_runs':
    raise SystemExit('ROLLBACK_REJECTED: target must be a disposable fixture under validation_runs')
expected=json.loads((here/'BASELINE_HASHES.json').read_text('utf8'))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
    if set(z.namelist())!=set(expected):raise SystemExit('baseline entries mismatch')
    for name,digest in expected.items():
        data=z.read(name)
        if hashlib.sha256(data).hexdigest()!=digest:raise SystemExit('baseline hash mismatch')
        path=target/name
        if not path.resolve().is_relative_to(target):raise SystemExit('rollback target escapes fixture')
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
for name,digest in expected.items():
    if hashlib.sha256((target/name).read_bytes()).hexdigest()!=digest:raise SystemExit('restore mismatch')
print('ROLLBACK_RESTORED 16 SOURCE/RELEASE FILES; BASELINE_HASHES_MATCH; ACTIVE_SOURCE_UNCHANGED')
PY
