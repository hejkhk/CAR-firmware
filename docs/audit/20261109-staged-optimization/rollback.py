"""Restore only a marked independent fixture, never the live repository."""
from pathlib import Path
import json,hashlib,sys,zipfile
here=Path(__file__).resolve().parent;root=here.parents[2]
target=Path(sys.argv[1]).resolve();allowed=(root/'validation_runs/staged_optimization_20261109').resolve()
if target==root.resolve() or not target.is_relative_to(allowed) or not (target/'.rollback-fixture').is_file():
 raise SystemExit('Expected a marked independent fixture beneath validation_runs/staged_optimization_20261109')
rows=json.loads((here/'DELTA.json').read_text('utf8'))['files']
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 for row in rows:
  p=target/row['path']
  if not p.resolve().is_relative_to(target):raise SystemExit('Path escapes fixture')
  if row['before'] is None:
   if p.exists():p.unlink()
  else:
   data=z.read(row['path'])
   if hashlib.sha256(data).hexdigest()!=row['before']:raise SystemExit('Baseline archive hash mismatch')
   p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
for row in rows:
 p=target/row['path'];actual=hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
 if actual!=row['before']:raise SystemExit('Rollback verification failed: '+row['path'])
print('ROLLBACK_HASH_MATCH files='+str(len(rows))+' active_workspace_untouched=True')
