"""Reproduce baseline/modified/restored behavior; never writes active source or a board."""
from pathlib import Path
import subprocess,sys,json,os,hashlib,zipfile
root=Path(__file__).resolve().parents[3];audit=Path(__file__).parent;mode=sys.argv[1];assert mode in ('BASELINE','MODIFIED','ROLLBACK')
records=[]
# Bootstrap only independent source/rollback fixtures from the verified local artifacts.
if mode=='BASELINE':
 with zipfile.ZipFile(audit/'BASELINE_FILES.zip') as z:
  for member,dest in [('F407Project/Core/Src/f103_link.c','baseline_source/F407Project/Core/Src/f103_link.c'),('F407Project/Core/Src/wifi_core.c','baseline_wifi_core/wifi_core.c')]:
   target=audit/dest;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(member))
if mode=='ROLLBACK' and not (audit/'rollback_workspace').exists():
 target=audit/'rollback_workspace';target.mkdir();(target/'.rollback-fixture').write_text('independent copy','utf8')
 with zipfile.ZipFile(audit/'MODIFIED_FILE.zip') as z:
  for member in z.namelist():assert (target/member).resolve().is_relative_to(target.resolve())
  z.extractall(target)
def run(args,env=None):
 c=subprocess.run(args,cwd=root,env=env,capture_output=True,text=True,encoding='utf8',errors='replace');records.append({'command':subprocess.list2cmdline(args),'output':c.stdout+c.stderr,'exit':c.returncode});return c
if mode=='ROLLBACK':
 env=os.environ.copy();env['PYTHON_EXE']=str(root/'.venv-test/Scripts/python.exe');cp=run(['C:/Program Files/Git/bin/bash.exe',str(audit/'ROLLBACK.sh'),str(audit/'rollback_workspace')],env);assert cp.returncode==0
pairs={'BASELINE':('docs/audit/20261104-wifi-field/run_baseline_probe.py','docs/audit/20261104-wifi-field/run_reinit_baseline.py'),'MODIFIED':('tools/run_wifi_link_tests.py','tools/run_wifi_route_tests.py'),'ROLLBACK':('docs/audit/20261104-wifi-field/run_rollback_probe.py','docs/audit/20261104-wifi-field/run_reinit_rollback.py')}
results=[]
for i,script in enumerate(pairs[mode]):
 cp=run([str(root/'.venv-test/Scripts/python.exe'),'-X','utf8',script,'--root',str(root),'--out',str(root/'validation_runs/wifi_field_20261104/stages'/mode/str(i))]);results.append(cp.returncode)
cp=run([str(root/'.venv-test/Scripts/python.exe'),'-X','utf8',str(audit/'verify_pc_stage.py'),mode]);results.append(cp.returncode)
expect=[0,0,0] if mode=='MODIFIED' else [1,1,1];assert results==expect,(mode,results)
rows=json.loads((audit/'DELTA.json').read_text('utf8'));assert all(hashlib.sha256((root/r['path']).read_bytes()).hexdigest()==r['modified_sha256'] for r in rows)
if mode=='ROLLBACK':assert all(hashlib.sha256((audit/'rollback_workspace'/r['path']).read_bytes()).hexdigest()==r['baseline_sha256'] for r in rows)
text=f'{mode} batch_exit={results[0]} reinit_exit={results[1]} pc_exit={results[2]} active_modified=True';print(text)
(audit/(mode+'_RESULT.json')).write_text(json.dumps({'stage':mode,'input':'same batching and server-state regressions; baseline/modified/independently restored C','literal_output':text,'exit':0 if mode=='MODIFIED' else 1,'commands':records},ensure_ascii=False,indent=2),'utf8')
sys.exit(0 if mode=='MODIFIED' else 1)
