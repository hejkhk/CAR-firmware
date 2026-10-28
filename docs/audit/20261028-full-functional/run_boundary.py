from pathlib import Path
import sys,subprocess,json
root=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve();out.mkdir(parents=True,exist_ok=True);here=Path(__file__).resolve().parent;rows=[]
for name in ('odom','health'):
 cmd=[sys.executable,'-B','-X','utf8',str(here/('run_'+name+'_boundary.py')),'--root',str(root),'--out',str(out/name)]
 cp=subprocess.run(cmd,capture_output=True,text=True,encoding='utf8',errors='replace');rows.append(dict(command=subprocess.list2cmdline(cmd),input=str(root),exit=cp.returncode,output=cp.stdout+cp.stderr));print(cp.stdout+cp.stderr,end='')
(out/'RESULTS.json').write_text(json.dumps(rows,indent=2),encoding='utf8');failed=sum(bool(x['exit']) for x in rows);print('BOUNDARY_FAILURES',failed);sys.exit(bool(failed))
