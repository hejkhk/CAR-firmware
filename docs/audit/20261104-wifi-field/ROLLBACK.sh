#!/usr/bin/env bash
set -euo pipefail
: "${1:?Usage: ROLLBACK.sh independent-rollback-directory}"
script_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
target="$1"
if command -v cygpath >/dev/null 2>&1; then
 script_dir="$(cygpath -m "$script_dir")"
 target="$(cygpath -m "$target")"
fi
"${PYTHON_EXE:-python}" - "$target" "$script_dir" <<'PY'
from pathlib import Path
import sys,json,zipfile,hashlib
root=Path(sys.argv[1]).resolve();audit=Path(sys.argv[2]).resolve()
assert (root/'.rollback-fixture').is_file(),'Independent fixture marker required; live workspace is not a rollback target'
assert root!=Path('C:/Users/Administrator/Desktop/407').resolve(),'Refusing active workspace'
rows=json.loads((audit/'DELTA.json').read_text('utf8'))
with zipfile.ZipFile(audit/'BASELINE_FILES.zip') as z:
 for row in rows:
  dst=(root/row['path']).resolve();assert dst.is_relative_to(root)
  b=z.read(row['path']);assert hashlib.sha256(b).hexdigest()==row['baseline_sha256']
  dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(b)
assert all(hashlib.sha256((root/r['path']).read_bytes()).hexdigest()==r['baseline_sha256'] for r in rows)
print('ROLLBACK_HASH_MATCH files='+str(len(rows))+' active_workspace_untouched=True')
PY
