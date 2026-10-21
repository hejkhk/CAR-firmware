from pathlib import Path
import hashlib,json,os,stat,sys,tempfile,zipfile
A=Path(__file__).resolve().parent;ROOT=A.parents[2]
def checked(p,root):
 if not p.resolve().is_relative_to(root):raise RuntimeError('outside fixture')
 for n in (p,*p.parents):
  if n.exists() or n.is_symlink():
   s=n.lstat()
   if n.is_symlink() or getattr(s,'st_file_attributes',0)&0x400:raise RuntimeError('reparse path rejected')
   if n==p and (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1):raise RuntimeError('nonordinary/hard-linked target')
  if n==root:break
 return p
def main(arg):
 raw=Path(arg).absolute();dst=raw.resolve();allowed=(ROOT/'validation_runs').resolve()
 if not dst.is_relative_to(allowed) or dst==allowed or raw!=dst:raise RuntimeError('marked validation_runs child required')
 checked(dst/'.ODOMETRY_CAPABILITIES_FIXTURE',dst)
 if (dst/'.ODOMETRY_CAPABILITIES_FIXTURE').read_text()!='odometry-capabilities-b80a9f4':raise RuntimeError('fixture marker differs')
 m=json.loads((A/'MODIFIED_FILE.json').read_text(encoding='utf-8'));items=[]
 for row in m['files']:
  p=checked(dst/row['path'],dst)
  if hashlib.sha256(p.read_bytes()).hexdigest()!=row['after_sha256']:raise RuntimeError('modified fixture drift')
 with zipfile.ZipFile(A/'BASELINE_FILES.zip') as z:
  if set(z.namelist())!=set(m['original_hashes']):raise RuntimeError('baseline archive set differs')
  for n,h in m['original_hashes'].items():
   b=z.read(n)
   if hashlib.sha256(b).hexdigest()!=h:raise RuntimeError('baseline archive hash differs')
   items.append((checked(dst/n,dst),b))
 for p,b in items:
  with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
   tmp=Path(f.name);f.write(b);f.flush();os.fsync(f.fileno())
  try:checked(p,dst);os.replace(tmp,p)
  finally:
   if tmp.exists():tmp.unlink()
 for n in m['added']:checked(dst/n,dst).unlink()
 for n,h in m['original_hashes'].items():
  if hashlib.sha256((dst/n).read_bytes()).hexdigest()!=h:raise RuntimeError('restoration mismatch')
 print('ODOMETRY_CAPABILITIES_ROLLBACK_PASS restored='+str(len(items))+' removed='+str(len(m['added']))+' active_tree_untouched=1')
if __name__=='__main__':main(sys.argv[1])
