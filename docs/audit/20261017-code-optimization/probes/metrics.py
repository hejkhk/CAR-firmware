from pathlib import Path
import ast,json,subprocess,hashlib,sys
R=Path.cwd();O=R/'validation_runs/code_optimization_20261017';D=O/'baseline'
sys.path.insert(0,str(R/'F407Project/Bootloader'));from release_inputs import source_inputs
snapshot=source_inputs(D);(O/'SOURCE_SNAPSHOT.json').write_text(json.dumps(snapshot,indent=2),encoding='utf8')
metrics=[]
for rel in sorted(snapshot):
 p=D/rel;b=p.read_bytes();third=('/Drivers/' in '/'+rel or '/Middlewares/' in '/'+rel or '/Third_Party/' in '/'+rel);test=('test' in p.name.lower() or '/Tests/' in rel or rel.startswith('tools/'))
 if third:kind='third_party'
 elif test:kind='tests_tools'
 else:kind='application_generated_mixed'
 row={'path':rel,'lines':len(b.splitlines()),'bytes':len(b),'sha256':snapshot[rel],'category':kind};metrics.append(row)
summary={k:{'files':sum(r['category']==k for r in metrics),'lines':sum(r['lines'] for r in metrics if r['category']==k)} for k in {r['category'] for r in metrics}}
python=[]
for p in (D/'PC').glob('*.py'):
 if p.name.startswith(('test_','smoke_')):continue
 tree=ast.parse(p.read_text(encoding='utf-8-sig'));nodes=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))];python.append({'path':p.relative_to(D).as_posix(),'lines':len(p.read_bytes().splitlines()),'functions':len(nodes),'classes':sum(isinstance(n,ast.ClassDef) for n in ast.walk(tree)),'largest_functions':sorted([{'name':n.name,'line':n.lineno,'lines':n.end_lineno-n.lineno+1} for n in nodes],key=lambda x:x['lines'],reverse=True)[:4]})
anchors={
 'F01':('tools/check_release.py',['assert set(current)','assert current ==','assert tail ==']),
 'F02':('PC/pc_vqf_module.py',['frame = bytes(self.buf[:total])','del self.buf[:total]','if recv == calc:']),
 'F03':('PC/vehicle_session.py',['self.jobs[seq] =','if (not math.isfinite(received_at)']),
 'F04':('103wit/Core/Src/module_config.c',['uint8_t ModuleConfig_SetGyroScale','if (!ImuVqf_SetGyroScale','return save ? ModuleConfig_Save()','uint8_t ModuleConfig_SetMagCalibration']),
 'F05':('F407Project/Core/Src/motor_can.c',['static void MotorCAN_TryTransmit','if (HAL_CAN_AddTxMessage','g_tx_frame_in_flight = 1u;','static void MotorCAN_TxComplete']),
 'O02':('PC/vehicle_ui.py',["file = open(path, 'x'",'daemon=False','self.render_at=now+.1']),
 'O03':('103wit/Core/Src/module_gateway.c',['HAL_Delay(200)','while (ring_pop(&b))']),
 'O04':('PC/jy_calibration.py',['self.samples.append','def _redraw','def fit_current']),
 'O05':('F407Project/Core/Src/vehicle_app.c',['if(enable_requested)','static StackType_t supervisor_stack']),
 'O06':('F407Project/Bootloader/build_release.py',['VERSION=20261017',"if '--no-rebuild' not in sys.argv",'assert p.returncode==0']),
}
a={}
for fid,(rel,terms) in anchors.items():
 lines=(D/rel).read_text(encoding='utf8').splitlines();a[fid]={'path':rel,'anchors':[{'needle':term,'lines':[i+1 for i,l in enumerate(lines) if term in l]} for term in terms]}
# Shared duplicate production adapters, not a directive to edit vendor libraries.
dup=[]
for a1,b1 in [('103wit/Core/Src/pps_capture.c','103arm/Core/Src/pps_capture.c'),('103wit/Core/Src/ota_health.c','103arm/Core/Src/ota_health.c')]:dup.append({'files':[a1,b1],'byte_identical':(D/a1).read_bytes()==(D/b1).read_bytes()})
result={'source_snapshot_count':len(snapshot),'category_counts':summary,'python_metrics':sorted(python,key=lambda x:x['lines'],reverse=True),'duplicates':dup,'anchors':a,'note':'inventory/hash/AST coverage is not a semantic line-by-line audit of third-party HAL/CMSIS/FreeRTOS/VQF'}
(O/'COVERAGE_METRICS.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');(O/'ALL_INPUTS.json').write_text(json.dumps(metrics,indent=2),encoding='utf8')
print(json.dumps({'source_count':len(snapshot),'summary':summary,'python_largest':result['python_metrics'][:3],'duplicates':dup,'anchors':a},ensure_ascii=False,indent=2))
