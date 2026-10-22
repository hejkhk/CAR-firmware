#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
: "${PYTHON:?Set PYTHON to the test interpreter}"
"$PYTHON" - "$HERE" "${1:?Pass the marked audit copy, never the live repository}" <<'PY'
from pathlib import Path,PurePosixPath
import sys,hashlib,json,zipfile
here=Path(sys.argv[1]).resolve();root=Path(sys.argv[2]).resolve()
if (root/'.git').exists() or not (root/'.audit-fixture').is_file() or (root/'.audit-fixture').read_text().strip()!='review_hardening_20261022':raise SystemExit('Not a marked audit copy')
meta=json.loads((here/'DELTA.json').read_text(encoding='utf8'))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 for f in meta['files']:
  rel=PurePosixPath(f['path']);p=root/str(rel)
  if rel.is_absolute() or '..' in rel.parts or not p.resolve().is_relative_to(root):raise SystemExit('Invalid path')
  if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=f['after']:raise SystemExit('Changed fixture: '+str(rel))
 for f in meta['files']:
  p=root/f['path']
  if f['before'] is None:p.unlink()
  else:p.write_bytes(z.read(f['path']))
 for f in meta['files']:
  p=root/f['path'];got=hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
  if got!=f['before']:raise SystemExit('Restore hash mismatch')
print('ROLLBACK_HASH_MATCH',len(meta['files']))
PY
