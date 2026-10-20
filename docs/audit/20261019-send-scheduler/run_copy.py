from pathlib import Path
import sys,runpy,subprocess,os,json,time
r=Path.cwd();w=r/'validation_runs/send_scheduler_20261019';runtime=r/'validation_runs/pc_relocation_20261010/test_deps'
which=sys.argv[1];kind=sys.argv[2];root=w/which
if kind=='pc':
 cmd=[sys.executable,'-X','utf8','-c',"import sys,unittest;sys.path.insert(0,r'"+str(root/'PC')+"');s=unittest.defaultTestLoader.discover(r'"+str(root/'PC')+"',pattern='test_*.py');res=unittest.TextTestRunner(verbosity=2).run(s);sys.exit(not res.wasSuccessful())"]
else:
 name='run_drive_tests.py' if kind=='drive' else 'run_optimization_tests.py'
 script=root/'tools'/name;out=w/(which+'_'+kind)
 cmd=[sys.executable,'-X','utf8','-c',"import sys,runpy;sys.path.insert(0,r'"+str(runtime)+"');sys.argv=[r'"+str(script)+"',r'"+str(root)+"',r'"+str(out)+"'];runpy.run_path(sys.argv[0],run_name='__main__')"]
start=time.time();cp=subprocess.run(cmd,cwd=root,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=180)
result=dict(command=subprocess.list2cmdline(cmd),input=str(root),output=cp.stdout+cp.stderr,exit=cp.returncode,seconds=time.time()-start)
(w/(which+'_'+kind+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');(w/(which+'_'+kind+'.log')).write_text(result['output'],encoding='utf8')
print(which,kind,'EXIT',cp.returncode,'SECONDS',round(result['seconds'],2));print(result['output'][-5000:]);sys.exit(cp.returncode)
