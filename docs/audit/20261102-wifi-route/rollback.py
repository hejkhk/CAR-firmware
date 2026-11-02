"""Restore only this recorded delta in an explicitly marked independent verification copy."""
from pathlib import Path
import argparse,hashlib,json,zipfile
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();root=a.root.resolve();here=Path(__file__).resolve().parent
canonical=here.parents[2]
if root==canonical or not (root/'.wifi-route-verification-copy').is_file():raise SystemExit('Select an explicitly marked independent verification copy, not the active workspace')
rows=json.loads((here/'DELTA.json').read_text('utf8'))
def digest(f):return hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
for name,row in rows.items():
 f=(root/name).resolve()
 if root not in f.parents:raise SystemExit('Invalid target path')
 if digest(f)!=row['modified']:raise SystemExit('Modified hash mismatch: '+name)
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 for name,row in rows.items():
  f=root/name
  if row['baseline'] is None:
   if f.exists():f.unlink()
  else:
   f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(z.read(name))
for name,row in rows.items():
 if digest(root/name)!=row['baseline']:raise SystemExit('Restored hash mismatch: '+name)
print('ROLLBACK_HASH_PASS files='+str(len(rows))+' physical_IO=0')
