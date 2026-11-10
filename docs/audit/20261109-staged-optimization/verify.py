"""Reproduce old/new UI operation counts and actual ARM task scheduling."""
from pathlib import Path
import subprocess,json,hashlib,zipfile,sys,os
here=Path(__file__).resolve().parent;root=here.parents[2];mode=sys.argv[1]
assert mode in ('BASELINE','MODIFIED','ROLLBACK')
work=root/'validation_runs/staged_optimization_20261109'/mode.lower();work.mkdir(parents=True,exist_ok=True)
rows=json.loads((here/'DELTA.json').read_text('utf8'))['files'];runs=[]
def extract(archive):
 with zipfile.ZipFile(here/archive) as z:
  for name in z.namelist():
   p=work/name
   assert p.resolve().is_relative_to(work.resolve())
   p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(name))
def run(cmd,**kw):
 p=subprocess.run([str(x) for x in cmd],cwd=root,capture_output=True,text=True,encoding='utf8',errors='replace',**kw)
 runs.append(dict(command=subprocess.list2cmdline([str(x) for x in cmd]),input=mode,exit=p.returncode,output=p.stdout+p.stderr));return p
if mode!='MODIFIED':
 extract('BASELINE_PC.zip');extract('BASELINE_FILES.zip')
 if mode=='ROLLBACK':
  extract('MODIFIED_FILE.zip');(work/'.rollback-fixture').write_text('independent verification copy',encoding='utf8')
  bash=Path(r'C:\Program Files\Git\bin\bash.exe')
  rp=run([bash,here/'ROLLBACK.sh',work,sys.executable]);assert rp.returncode==0,rp.stdout+rp.stderr
 pc=work/'PC';source=work/'F407Project/Core/Src/vehicle_app.c'
else:pc=root/'PC';source=root/'F407Project/Core/Src/vehicle_app.c'
code="import sys,unittest;sys.path[:0]=[sys.argv[1],sys.argv[2]];s=unittest.defaultTestLoader.loadTestsFromName('test_staged_ui.RefreshTests');r=unittest.TextTestRunner().run(s);sys.exit(not r.wasSuccessful())"
p=run([sys.executable,'-B','-X','utf8','-c',code,pc,here/'testcases'])
a=run([sys.executable,'-X','utf8',root/'tools/run_arm_idle_tests.py','--source',source,'--out',work/'arm_probe'])
active=all((hashlib.sha256((root/x['path']).read_bytes()).hexdigest() if (root/x['path']).exists() else None)==x['after'] for x in rows)
summary=f'{mode} ui_exit={p.returncode} arm_exit={a.returncode} active_modified={active}'
(here/(mode+'_RESULT.json')).write_text(json.dumps(dict(mode=mode,summary=summary,runs=runs,active_modified=active),ensure_ascii=False,indent=2),encoding='utf8')
print(summary)
if not active:sys.exit(2)
sys.exit(1 if p.returncode or a.returncode else 0)
