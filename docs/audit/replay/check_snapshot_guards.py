"""快照失效即拒绝；所有坏样本仅写本checkout的validation_runs。"""
import argparse,hashlib,importlib.util,json,pathlib,shutil,sys,zipfile
p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();root=pathlib.Path(__file__).resolve().parents[3];out=pathlib.Path(a.out).resolve()
if not out.is_relative_to((root/'validation_runs').resolve()) or out.exists():raise ValueError('fresh output within checkout required')
out.mkdir(parents=True);spec=importlib.util.spec_from_file_location('runner',pathlib.Path(__file__).with_name('run_audit.py'));mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);src=root/'docs/audit/20261013-web-recheck';rows=[]
for name in ['valid','archive_changed','missing_entry','bad_file_hash','duplicate_entry','path_escape']:
 case=out/name;pub=case/'candidate';pub.mkdir(parents=True)
 for n in ['SOURCE_SNAPSHOT.zip','SNAPSHOT.json','SOURCE_MANIFEST.json']:shutil.copy2(src/n,pub/n)
 meta=json.loads((pub/'SNAPSHOT.json').read_text());manifest=json.loads((pub/'SOURCE_MANIFEST.json').read_text());zpath=pub/'SOURCE_SNAPSHOT.zip'
 if name=='archive_changed':zpath.write_bytes(zpath.read_bytes()+b'changed')
 elif name=='bad_file_hash':manifest['README.md']['sha256']='0'*64;(pub/'SOURCE_MANIFEST.json').write_text(json.dumps(manifest),'utf8')
 elif name in ['missing_entry','duplicate_entry','path_escape']:
  with zipfile.ZipFile(zpath) as z:entries={n:z.read(n) for n in z.namelist()}
  if name=='missing_entry':entries.pop('README.md')
  if name=='path_escape':
   entries={'../escape.txt':b'x'};manifest={'../escape.txt':{'bytes':1,'sha256':hashlib.sha256(b'x').hexdigest()}};(pub/'SOURCE_MANIFEST.json').write_text(json.dumps(manifest),'utf8')
  with zipfile.ZipFile(zpath,'w') as z:
   for n,b in entries.items():z.writestr(n,b)
   if name=='duplicate_entry':z.writestr('README.md',entries['README.md'])
  meta['sha256']=hashlib.sha256(zpath.read_bytes()).hexdigest();(pub/'SNAPSHOT.json').write_text(json.dumps(meta),'utf8')
 mod.AUDIT=case
 try:mod.unpack('candidate',case/'target');err=None
 except ValueError as e:err=str(e)
 if (name=='valid') != (err is None):raise AssertionError((name,err))
 rows.append(dict(case=name,accepted=err is None,error=err));print(name,'ACCEPTED' if err is None else 'REJECTED')
(out/'RESULTS.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8');print('SNAPSHOT_GUARDS 6 PASS')
