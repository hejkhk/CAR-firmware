from pathlib import Path
import hashlib,json,sys,zipfile

here=Path(__file__).resolve().parent
root=Path(sys.argv[1]).resolve()
if (root/'.git').exists() or not (root/'.audit-fixture').is_file() or (root/'.audit-fixture').read_text()!='odometry_segments_20261022':
    raise SystemExit('Expected a marked test copy, never the live repository')
rows=json.loads((here/'DELTA.json').read_text(encoding='utf8'))['files']
for row in rows:
    p=(root/row['path']).resolve()
    if not p.is_relative_to(root) or hashlib.sha256(p.read_bytes()).hexdigest()!=row['after']:
        raise SystemExit('Copy changed: '+row['path'])
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
    for row in rows:
        p=(root/row['path']).resolve()
        if row['before'] is None:p.unlink()
        else:p.write_bytes(z.read(row['path']))
for row in rows:
    p=root/row['path']
    actual=hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    if actual!=row['before']:raise SystemExit('Restore mismatch: '+row['path'])
print('ROLLBACK_HASH_MATCH',len(rows))
