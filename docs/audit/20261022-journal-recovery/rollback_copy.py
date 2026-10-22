import sys,json,zipfile,hashlib
from pathlib import Path
here=Path(__file__).resolve().parent;root=Path(sys.argv[1]).resolve()
assert (root/'.audit-fixture').read_text()=='journal_recovery_20261022'
assert not (root/'.git').exists()
d=json.loads((here/'DELTA.json').read_text(encoding='utf8'))
for f in d['files']:
 p=(root/f['path']).resolve();assert root in p.parents
 assert hashlib.sha256(p.read_bytes()).hexdigest()==f['after'],f['path']
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 for f in d['files']:
  p=root/f['path']
  if f['before'] is None:p.unlink()
  else:p.write_bytes(z.read(f['path']))
for f in d['files']:
 p=root/f['path'];assert (not p.exists()) if f['before'] is None else hashlib.sha256(p.read_bytes()).hexdigest()==f['before']
print('ROLLBACK_HASH_MATCH',len(d['files']))
