"""生产协议解析→真实Tk安装核验；禁止物理串口。"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import struct
import sys

sys.path.insert(0, str(Path(sys.argv[1]) / 'PC'))
from pc_vqf_module import App
from test_device_versions import protocol

rows=[]
with patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('no physical COM')), patch('pc_vqf_module.list_ports.comports', return_value=[]):
    a=App();a.withdraw();a.update()
    try:
        a.ser=SimpleNamespace(is_open=True);c=a.vehicle.firmware;v=a.vehicle.versions;v.clock=lambda:101.
        for case in ('major','minor','p3_schema','p3_length','diag_schema','capabilities','compatible'):
            p=bytearray(protocol(boot=14))
            struct.pack_into('<I',p,8,0x3ff);struct.pack_into('<H',p,46,256);p[60]=2
            if case=='major':p[2]=2
            elif case=='minor':p[3]=1
            elif case=='p3_schema':p[7]=3
            elif case=='p3_length':struct.pack_into('<H',p,46,255)
            elif case=='diag_schema':p[60]=3
            elif case=='capabilities':struct.pack_into('<I',p,8,0)
            c.flow.phase='submitted';c.flow.package=dict(target=0,version=20261009)
            c.flow.install_baseline=dict(boot=12);c.flow.wait_started=100.
            c.boot_status=dict(at=101.,state=0,current=20261009,pending=0)
            with patch.object(v,'send',return_value=199):v.reset(True);v.tick(True)
            received=v.receive(0xA1,199,bytes(p),('device_versions',v.generation),101.)
            with patch('firmware_update.time.perf_counter',return_value=101.):c.verify_install()
            rows.append(dict(case=case,received=received,complete=c.flow.phase=='complete',burn_lock=c.flow.busy))
    finally:
        a.ser=None
        for timer in a.tk.call('after','info'):a.after_cancel(timer)
        a.destroy()
print(json.dumps(rows,sort_keys=True))
for row in rows:
    expected=sys.argv[2]=='baseline' or row['case']=='compatible'
    if not row['received'] or row['complete']!=expected or row['burn_lock']==expected:
        raise SystemExit('GATEWAY_PROBE_MISMATCH')
print(sys.argv[2].upper()+'_GATEWAY_COMPATIBILITY_CONFIRMED')
