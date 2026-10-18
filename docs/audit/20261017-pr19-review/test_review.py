"""PR19 review regressions: real NTFS hard links and actual audit CLI, no hardware."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

p=argparse.ArgumentParser();p.add_argument('--implementation',type=Path,required=True);p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--known-keil',type=Path)
args,extra=p.parse_known_args();I=args.implementation.resolve();S=args.snapshot.resolve();O=args.out.resolve();O.mkdir(parents=True,exist_ok=True)
A=Path(__file__).resolve().parent;P=sys.executable;BASH=r'C:\Program Files\Git\bin\bash.exe';records=[]
OPT=Path('docs/audit/20261017-code-optimization');FIX=Path('docs/audit/20261017-code-fixes')

def run(cmd,cwd=I):
 c=subprocess.run([str(x) for x in cmd],cwd=cwd,capture_output=True,text=True,encoding='utf-8',errors='replace')
 records.append(dict(test=case_name[0],command=subprocess.list2cmdline([str(x) for x in cmd]),input=str(cwd),exit=c.returncode,output=c.stdout+c.stderr));return c
case_name=['setup']

class ReviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.scope=O/'scope';shutil.copytree(S,cls.scope,dirs_exist_ok=True)
 def setUp(self):
  case_name[0]=self._testMethodName
  base=I/'validation_runs';base.mkdir(exist_ok=True)
  self.tmp=tempfile.TemporaryDirectory(prefix='pr19_review_',dir=base)
  self.t=Path(self.tmp.name).resolve()
  if not self.t.is_relative_to(base.resolve()):raise RuntimeError('fixture escaped')
  self.addCleanup(self.tmp.cleanup)
 def audit(self,expected=0,optimized=False):
  cp=run([P,'-B',*(['-OO'] if optimized else []),'-X','utf8',I/OPT/'check_audit.py','--root',self.scope,'--expect','modified'])
  if expected:self.assertNotEqual(cp.returncode,0,cp.stdout+cp.stderr)
  else:self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
  return cp
 def mutate(self,rel,operation):
  f=self.scope/rel;old=f.read_bytes() if f.exists() else None
  try:operation(f);self.audit(1);self.audit(1,True)
  finally:
   if old is None:f.unlink(missing_ok=True)
   else:f.write_bytes(old)
 def test_scope_control(self):self.audit();self.audit(optimized=True)
 def test_scope_changed_source(self):self.mutate('103arm/Core/Src/arm_motor.c',lambda f:f.write_bytes(f.read_bytes()+b'\n/* drift */\n'))
 def test_scope_missing_source(self):self.mutate('103arm/Core/Src/arm_motor.c',lambda f:f.unlink())
 def test_scope_added_source(self):self.mutate('103arm/Core/Src/review_new.c',lambda f:f.write_text('int review_new;\n'))
 def test_scope_unknown_keil_change(self):self.mutate('F407Project/MDK-ARM/F407Project.uvprojx',lambda f:f.write_bytes(f.read_bytes()+b'\n<!-- different -->\n'))
 def test_scope_recorded_keil_change(self):
  f=self.scope/'F407Project/MDK-ARM/F407Project.uvprojx';old=f.read_bytes()
  sample=args.known_keil
  if sample is None:self.skipTest('recorded user-only Keil sample not supplied')
  expected=json.loads((I/OPT/'SOURCE_PROTECTION.json').read_text(encoding='utf-8'))['user_keil_sha256']
  self.assertEqual(hashlib.sha256(sample.read_bytes()).hexdigest(),expected)
  try:f.write_bytes(sample.read_bytes());self.audit();self.audit(optimized=True)
  finally:f.write_bytes(old)
 def test_scope_delivered_payload_drift(self):self.mutate('固件/OTA/F407_OTA.bin',lambda f:f.write_bytes(b'broken'))
 def test_scope_internal_payload_drift(self):self.mutate('F407Project/Bootloader/release/F407_BOOT.hex',lambda f:f.write_text(':00000001FF\n'))
 def test_scope_extra_payload(self):self.mutate('固件/OTA/extra.bin',lambda f:f.write_bytes(b'extra'))
 def test_scope_manifest_drift(self):self.mutate('固件/BUILD_MANIFEST.json',lambda f:f.write_text('{}'))
 def test_scope_renamed_source(self):
  f=self.scope/'103arm/Core/Src/arm_motor.c';other=f.with_name('renamed_review.c')
  try:f.rename(other);self.audit(1);self.audit(1,True)
  finally:other.rename(f)
 def test_scope_root_junction(self):
  if os.name!='nt':self.skipTest('NTFS junction test')
  link=self.t/'root_alias'
  cp=run(['cmd','/c','mklink','/J',link,self.scope])
  self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
  try:
   for flags in [[],['-OO']]:
    cp=run([P,'-B',*flags,'-X','utf8',I/OPT/'check_audit.py','--root',link,'--expect','modified'])
    self.assertNotEqual(cp.returncode,0,'root alias was erased before validation')
  finally:os.rmdir(link)
 def test_anchor_ids(self):
  expected={'O01':'PC/pc_vqf_module.py','O02':'PC/pc_vqf_module.py','O03':'PC/vehicle_ui.py','O04':'103wit/Core/Src/module_gateway.c','O05':'PC/jy_calibration.py','O06':'F407Project/Core/Src/vehicle_app.c','O07':'F407Project/Bootloader/build_release.py','O08':'PC/pc_vqf_module.py','O09':'tools/run_regressions.py'}
  data=json.loads((I/OPT/'COVERAGE_METRICS.json').read_text(encoding='utf-8'))['anchors']
  tree=ast.parse((I/OPT/'probes/metrics.py').read_text(encoding='utf-8-sig'))
  decl=next(n.value for n in ast.walk(tree) if isinstance(n,ast.Assign) and isinstance(n.value,ast.Dict) and any(isinstance(t,ast.Name) and t.id in ('anchors','ANCHORS') for t in n.targets))
  script=ast.literal_eval(decl)
  for key,path in expected.items():
   with self.subTest(id=key):self.assertIn(key,data);self.assertEqual(data[key]['path'],path);self.assertIn(key,script);self.assertEqual(script[key][0],path)
 def test_anchor_locations_match_snapshot(self):
  data=json.loads((I/OPT/'COVERAGE_METRICS.json').read_text(encoding='utf-8'))
  for key,item in data['anchors'].items():
   for loc in [item,*item.get('related_locations',[])]:
    lines=(S/loc['path']).read_text(encoding='utf-8').splitlines()
    for a in loc['anchors']:
     self.assertTrue(a['lines'],(key,a));self.assertEqual(a['lines'],[i+1 for i,s in enumerate(lines) if a['needle'] in s])
 def rollback_case(self,kind,hardlink=False):
  repo=self.t/'tool_repo';artifact=repo/(OPT if kind=='audit' else FIX);artifact.mkdir(parents=True)
  names=['BASELINE_FILES.zip','BASELINE_HASHES.json','ROLLBACK.sh'] if kind=='audit' else ['BASELINE_FILES.zip','BASELINE_HASHES.json','MODIFIED_FILE.json','rollback.py']
  for name in names:shutil.copy2(I/(OPT if kind=='audit' else FIX)/name,artifact/name)
  target=repo/'validation_runs/case';target.mkdir(parents=True)
  with zipfile.ZipFile(A/'INPUTS_146E.zip') as z:
   for name in (['README.md','交接文档.md','修改.md'] if kind=='audit' else z.namelist()):
    q=target/name;q.parent.mkdir(parents=True,exist_ok=True);q.write_bytes(z.read(name))
  if kind=='repair':(target/'.CAR_CODE_FIXTURE').write_text('20261017-code-fixes')
  chosen='修改.md' if kind=='audit' else 'README.md';victim=self.t/'protected_victim.md';victim.write_bytes((target/chosen).read_bytes())
  if hardlink:(target/chosen).unlink();os.link(victim,target/chosen)
  files=[q for q in target.rglob('*') if q.is_file()];before={q.relative_to(target).as_posix():hashlib.sha256(q.read_bytes()).hexdigest() for q in files};vbefore=hashlib.sha256(victim.read_bytes()).hexdigest()
  cmd=[BASH,artifact/'ROLLBACK.sh',target,P] if kind=='audit' else [P,'-B','-X','utf8',artifact/'rollback.py',target]
  cp=run(cmd)
  after={q.relative_to(target).as_posix():hashlib.sha256(q.read_bytes()).hexdigest() for q in target.rglob('*') if q.is_file()}
  vafter=hashlib.sha256(victim.read_bytes()).hexdigest()
  records[-1].update(hardlink=hardlink,link_count=(target/chosen).stat().st_nlink,victim_before=vbefore,victim_after=vafter,fixture_unchanged=before==after)
  if hardlink:
   self.assertNotEqual(cp.returncode,0,'hard-linked target accepted')
   self.assertIn('hard-linked rollback target rejected',cp.stdout+cp.stderr)
   self.assertEqual(vbefore,vafter,'external fake active document changed')
   self.assertEqual(before,after,'preflight rejection must not partially restore earlier files')
  else:
   self.assertEqual(cp.returncode,0,cp.stdout+cp.stderr)
   hashes=json.loads((artifact/'BASELINE_HASHES.json').read_text(encoding='utf-8'))
   self.assertTrue(all(hashlib.sha256((target/n).read_bytes()).hexdigest()==h for n,h in hashes.items()))
   self.assertEqual(vbefore,vafter)
 def test_audit_rollback_hardlink(self):self.rollback_case('audit',True)
 def test_repair_rollback_hardlink(self):self.rollback_case('repair',True)
 def test_audit_rollback_normal(self):self.rollback_case('audit')
 def test_repair_rollback_normal(self):self.rollback_case('repair')

if __name__=='__main__':
 suite=unittest.defaultTestLoader.loadTestsFromTestCase(ReviewTests);result=unittest.TextTestRunner(verbosity=2).run(suite)
 (O/'RESULTS.json').write_bytes(json.dumps({'implementation':str(I),'snapshot':str(S),'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'commands':records},ensure_ascii=False,indent=2).encode('utf-8'))
 print('REVIEW_REGRESSION tests='+str(result.testsRun)+' failures='+str(len(result.failures))+' errors='+str(len(result.errors))+' hardware_IO=0')
 sys.exit(not result.wasSuccessful())
