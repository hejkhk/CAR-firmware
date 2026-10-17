"""实际main输出准备阶段+真实junction；不启动后台/浏览器或物理设备。"""
from pathlib import Path
from unittest.mock import patch
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

active=Path(__file__).resolve().parents[3]
script=Path(sys.argv[1])/'docs/audit/replay/run_audit.py'
spec=importlib.util.spec_from_file_location('replay_probe',script)
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)
class StopProbe(Exception):pass
with tempfile.TemporaryDirectory(dir=active/'validation_runs',prefix='replay_probe_') as tmp:
    base=Path(tmp);root=base/'checkout';root.mkdir();external=base/'outside_checkout';external.mkdir()
    alias=root/'validation_runs'
    cp=subprocess.run(['cmd','/c','mklink','/J',str(alias),str(external)],capture_output=True)
    if cp.returncode:raise RuntimeError(repr(cp.stdout+cp.stderr))
    def stop_after_output(date,target):
        (target.parent/'PROBE_WRITE.txt').write_text('actual write through alias','utf8')
        raise StopProbe()
    rejected=False
    try:
        with patch.object(audit,'ROOT',root),patch.object(audit,'unpack',side_effect=stop_after_output),patch.object(sys,'argv',['run_audit.py','--round','20261011','--out',str(alias/'evidence'),'--skip-browser']):
            try:audit.main()
            except StopProbe:pass
            except ValueError:rejected=True
        result=dict(rejected_before_write=rejected,output_created_outside_checkout=(external/'evidence').exists(),evidence_written_outside_checkout=(external/'evidence/PROBE_WRITE.txt').exists())
    finally:os.rmdir(alias)  # 仅移除junction自身；外部目标也是本仓库内测试夹具。
expected=sys.argv[2]=='modified'
if result!=dict(rejected_before_write=expected,output_created_outside_checkout=not expected,evidence_written_outside_checkout=not expected):raise AssertionError(result)
print(json.dumps(result,sort_keys=True))
print(sys.argv[2].upper()+'_REPLAY_OUTPUT_BEHAVIOR_CONFIRMED')
