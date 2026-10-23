"""Restore this batch only in an explicitly marked, non-Git copy after verifying every input hash."""
from pathlib import Path
import sys,json,zipfile,hashlib


def require(ok, message):
    if not ok: raise RuntimeError(message)


here=Path(__file__).resolve().parent; root=Path(sys.argv[1]).resolve()
require((root/'.audit-fixture').read_text().strip()=='command_admission_20261023','wrong fixture')
require(not (root/'.git').exists(),'must be independent copy')
files=json.loads((here/'DELTA.json').read_text(encoding='utf8'))['files']
for item in files:
    p=(root/item['path']).resolve();require(root in p.parents,'path escaped copy')
    require(hashlib.sha256(p.read_bytes()).hexdigest()==item['after'],item['path'])
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
    for item in files:
        if item['before'] is not None:
            require(hashlib.sha256(z.read(item['path'])).hexdigest()==item['before'],'bad baseline')
    for item in files:
        p=root/item['path']
        if item['before'] is None:p.unlink()
        else:p.write_bytes(z.read(item['path']))
for item in files:
    p=root/item['path']
    require(not p.exists() if item['before'] is None else hashlib.sha256(p.read_bytes()).hexdigest()==item['before'],'restored mismatch')
print('ROLLBACK_HASH_MATCH',len(files))
