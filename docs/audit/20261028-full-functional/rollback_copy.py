from pathlib import Path
import sys,json,zipfile,hashlib
here=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
def require(ok,msg):
 if not ok:raise RuntimeError(msg)
require((root/'.audit-fixture').read_text().strip()=='full_acceptance_20261028','wrong fixture')
require(not (root/'.git').exists(),'independent copy required')
require(root != here.parents[2], 'active project rejected')
files=json.loads((here/'DELTA.json').read_text(encoding='utf8'))['files']
for row in files:
 p=(root/row['path']).resolve();require(root in p.parents,'path escaped fixture')
 require(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==row['after'],row['path']+' differs')
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 for row in files:
  if row['before'] is not None:require(hashlib.sha256(z.read(row['path'])).hexdigest()==row['before'],'baseline mismatch')
 for row in files:
  p=root/row['path']
  if row['before'] is None:p.unlink()
  else:p.write_bytes(z.read(row['path']))
for row in files:
 p=root/row['path'];require(not p.exists() if row['before'] is None else hashlib.sha256(p.read_bytes()).hexdigest()==row['before'],'restore mismatch')
print('ROLLBACK_HASH_MATCH',len(files))
