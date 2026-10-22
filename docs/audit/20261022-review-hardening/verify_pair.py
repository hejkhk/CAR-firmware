from pathlib import Path
import argparse, json, subprocess, sys, os
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
root=a.root.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
fixture=Path(__file__).resolve().parents[3]
code="import sys,importlib.util,unittest;sys.path.insert(0,"+repr(str(root/'PC'))+");s=importlib.util.spec_from_file_location('review_hardening',"+repr(str(fixture/'PC/test_review_hardening.py'))+");m=importlib.util.module_from_spec(s);s.loader.exec_module(m);r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(m));sys.exit(not r.wasSuccessful())"
commands=[[sys.executable,'-B','-X','utf8',str(fixture/'tools/run_review_hardening_tests.py'),'--root',str(root),'--out',str(out/'arm')],[sys.executable,'-B','-X','utf8','-c',code]]
rows=[];env=dict(os.environ);env.pop('PYTHONPATH',None);env['PYTHONDONTWRITEBYTECODE']='1'
for name,cmd in zip(['ARM','PC'],commands):
 c=subprocess.run(cmd,cwd=root,env=env,capture_output=True,text=True,encoding='utf8',errors='replace')
 row=dict(test=name,command=subprocess.list2cmdline(cmd),input=str(root),exit=c.returncode,output=c.stdout+c.stderr);rows.append(row)
 print(name,'EXIT',c.returncode);print(row['output'],end='')
(out/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
sys.exit(any(x['exit'] for x in rows))
