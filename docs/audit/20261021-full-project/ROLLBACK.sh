#!/usr/bin/env bash
# Restore only a marked disposable audit copy. Never target the live checkout.
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
: "${PYTHON:=python}"
"$PYTHON" -B -X utf8 - "$HERE" "${1:?Usage: ROLLBACK.sh marked-audit-copy}" <<'PY'
from pathlib import Path
import json,sys,hashlib,zipfile
bundle=Path(sys.argv[1]).resolve();root=Path(sys.argv[2]).resolve()
assert root.name=='work' and root.parent.name=='full_audit_20261021', 'Target must be the disposable audit work copy'
assert not (root/'.git').exists() and (root/'.audit-fixture').read_text()=='full_audit_20261021', 'Not a marked disposable copy'
m=json.loads((bundle/'DELTA.json').read_text('utf8'))['files'];sha=lambda b:hashlib.sha256(b).hexdigest()
with zipfile.ZipFile(bundle/'BASELINE_FILES.zip') as z:
    planned=[]
    for n,v in m.items():
        rel=Path(n);assert not rel.is_absolute() and '..' not in rel.parts
        p=root/rel;assert p.resolve().is_relative_to(root) and not p.is_symlink()
        assert all(not q.is_symlink() for q in p.parents if q!=root and root in q.parents)
        assert p.is_file() and sha(p.read_bytes())==v['after'], 'Candidate differs: '+n
        b=z.read(n) if v['before'] is not None else None
        if b is not None:assert sha(b)==v['before'], 'Baseline hash mismatch: '+n
        planned.append((p,b,v))
    for p,b,v in planned:
        if b is None:p.unlink()
        else:p.write_bytes(b)
    for p,b,v in planned:
        assert (not p.exists()) if b is None else sha(p.read_bytes())==v['before']
print('ROLLBACK_FILES_RESTORED',len(m),'HASH_MATCH=YES','PHYSICAL_IO=0')
PY
