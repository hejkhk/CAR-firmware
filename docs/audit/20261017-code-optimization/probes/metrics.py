"""Regenerate historical audit metrics from its exact frozen source snapshot."""
from pathlib import Path
import argparse
import ast
import hashlib
import importlib.util
import json
import zipfile

ANCHORS = {
 'F01':('tools/check_release.py',['assert set(current)','assert current ==','assert tail ==']),
 'F02':('PC/pc_vqf_module.py',['frame = bytes(self.buf[:total])','del self.buf[:total]','if recv == calc:']),
 'F03':('PC/vehicle_session.py',['self.jobs[seq] =','if (not math.isfinite(received_at)']),
 'F04':('103wit/Core/Src/module_config.c',['uint8_t ModuleConfig_SetGyroScale','if (!ImuVqf_SetGyroScale','return save ? ModuleConfig_Save()','uint8_t ModuleConfig_SetMagCalibration']),
 'F05':('F407Project/Core/Src/motor_can.c',['static void MotorCAN_TryTransmit','if (HAL_CAN_AddTxMessage','g_tx_frame_in_flight = 1u;','static void MotorCAN_TxComplete']),
 'O01':('PC/pc_vqf_module.py',['def crc16_ccitt']),
 'O02':('PC/pc_vqf_module.py',['def drain_serial_frames','def log(self, text)']),
 'O03':('PC/vehicle_ui.py',["file = open(path, 'x'",'daemon=False']),
 'O04':('103wit/Core/Src/module_gateway.c',['HAL_Delay(200)','while (ring_pop(&b))']),
 'O05':('PC/jy_calibration.py',['self.samples.append','def _redraw','def fit_current']),
 'O06':('F407Project/Core/Src/vehicle_app.c',['if(enable_requested)','static StackType_t supervisor_stack']),
 'O07':('F407Project/Bootloader/build_release.py',['VERSION=20261017',"if '--no-rebuild' not in sys.argv",'assert p.returncode==0']),
 'O08':('PC/pc_vqf_module.py',['class App','def handle_jy_response']),
 'O09':('tools/run_regressions.py',['release_semantics']),
}
RELATED = {
 'F05':[('F407Project/Core/Src/f103_link.c',['if (HAL_UART_Transmit_DMA','g_uart_tx_busy = 1u;'])],
 'O02':[('PC/vehicle_ui.py',['def tick(self)','self.render_at=now+.1'])],
 'O09':[('tools/test_release.py',['sys.executable']),('tools/test_publish_firmware.py',['check_release'])],
}


def generate(root, out):
    audit = Path(__file__).resolve().parent.parent
    # 只读取已知工具实现；目标root的Python文件是被核对的数据，不作为代码执行。
    toolroot = audit.parents[2]
    spec = importlib.util.spec_from_file_location('audit_inputs', toolroot/'F407Project/Bootloader/release_inputs.py')
    module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    snapshot = module.source_inputs(root)
    with zipfile.ZipFile(audit/'SOURCE_INVENTORY.zip') as z:
        expected = json.loads(z.read('SOURCE_SNAPSHOT.json'))
    if snapshot != expected:raise RuntimeError('metrics requires exact historical source snapshot')
    metrics = []
    for rel in sorted(snapshot):
        p=root/rel;b=p.read_bytes()
        third=('/Drivers/' in '/'+rel or '/Middlewares/' in '/'+rel or '/Third_Party/' in '/'+rel)
        test=('test' in p.name.lower() or '/Tests/' in rel or rel.startswith('tools/'))
        kind='third_party' if third else 'tests_tools' if test else 'application_generated_mixed'
        metrics.append({'path':rel,'lines':len(b.splitlines()),'bytes':len(b),'sha256':snapshot[rel],'category':kind})
    summary={k:{'files':sum(r['category']==k for r in metrics),'lines':sum(r['lines'] for r in metrics if r['category']==k)} for k in ('tests_tools','application_generated_mixed','third_party')}
    python=[]
    for p in (root/'PC').glob('*.py'):
        if p.name.startswith(('test_','smoke_')):continue
        tree=ast.parse(p.read_text(encoding='utf-8-sig'))
        nodes=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
        python.append({'path':p.relative_to(root).as_posix(),'lines':len(p.read_bytes().splitlines()),'functions':len(nodes),'classes':sum(isinstance(n,ast.ClassDef) for n in ast.walk(tree)),'largest_functions':sorted([{'name':n.name,'line':n.lineno,'lines':n.end_lineno-n.lineno+1} for n in nodes],key=lambda x:x['lines'],reverse=True)[:4]})
    def location(rel, terms):
        lines=(root/rel).read_text(encoding='utf-8').splitlines();rows=[]
        for term in terms:
            found=[i+1 for i,line in enumerate(lines) if term in line]
            if not found:raise RuntimeError('missing anchor: '+rel+' '+term)
            rows.append({'needle':term,'lines':found})
        return {'path':rel,'source_sha256':snapshot[rel],'anchors':rows}
    # 编号与报告逐条对齐；O02分派/绘制和O03文件开启/收尾不能混在一起。
    anchors={key:location(*value) for key,value in ANCHORS.items()}
    for key, locations in RELATED.items():anchors[key]['related_locations']=[location(*v) for v in locations]
    dup=[{'files':[a,b],'byte_identical':(root/a).read_bytes()==(root/b).read_bytes()} for a,b in [('103wit/Core/Src/pps_capture.c','103arm/Core/Src/pps_capture.c'),('103wit/Core/Src/ota_health.c','103arm/Core/Src/ota_health.c')]]
    result={'source_snapshot_count':len(snapshot),'category_counts':summary,'python_metrics':sorted(python,key=lambda x:x['lines'],reverse=True),'duplicates':dup,'anchors':anchors,'note':'inventory/hash/AST coverage is not a semantic line-by-line audit of third-party HAL/CMSIS/FreeRTOS/VQF','snapshot_commit':'f5c2f054ed63648f387793a93cd4cdcb14870af9','source_baseline':'3ca1663d83ac1f41bb8b1342057b0712689d8bb5','anchor_scope':'historical snapshot; not current repaired firmware line numbers'}
    out.mkdir(parents=True,exist_ok=True)
    for name,data in [('SOURCE_SNAPSHOT.json',snapshot),('ALL_INPUTS.json',metrics),('COVERAGE_METRICS.json',result)]:
        (out/name).write_bytes((json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))
    print('METRICS_PASS source_snapshot=3171 findings=5 optimizations=9 all_anchors_nonempty=1 historical_snapshot=1')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    args=p.parse_args();generate(args.root.resolve(),args.out.resolve())
