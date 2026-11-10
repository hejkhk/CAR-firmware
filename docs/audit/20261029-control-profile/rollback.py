"""Restore only this batch's known files; refuse unrelated edits/reparse targets."""
from pathlib import Path
import argparse,hashlib,json,os,stat,zipfile
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args()
root=a.root
if not root.is_absolute() or not root.is_dir():raise SystemExit('absolute existing --root required')
def guard(path):
 for item in (path,*path.parents):
  try:s=item.lstat()
  except FileNotFoundError:continue
  if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:raise SystemExit('reparse path rejected: '+str(item))
guard(root);root=root.resolve();here=Path(__file__).resolve().parent
rows=json.loads((here/'DELTA.json').read_text('utf8'))
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
targets=[]
for row in rows:
 relative=Path(row['path'])
 if relative.is_absolute() or '..' in relative.parts:raise SystemExit('invalid relative entry')
 target=root/relative;guard(target)
 if not target.resolve().is_relative_to(root):raise SystemExit('path outside --root')
 if digest(target) not in (row['before'],row['after']):raise SystemExit('unrelated edit: '+row['path'])
 targets.append((row,target))
with zipfile.ZipFile(here/'BASELINE_FILES.zip') as z:
 for row,target in targets:
  if row['before'] is None:
   if target.is_file():target.unlink()
  else:
   data=z.read(row['path'])
   if hashlib.sha256(data).hexdigest()!=row['before']:raise SystemExit('backup hash mismatch')
   target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
for row,target in targets:
 if digest(target)!=row['before']:raise SystemExit('restored hash mismatch: '+row['path'])
print('ROLLBACK_HASH_MATCH',len(targets))
print('RESTORED: source/config/package baseline; no device IO')
