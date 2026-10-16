"""实际版本解析→Tk控制器安装核验探针；物理COM禁止打开。"""
import sys,json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(sys.argv[1]).resolve()/'PC'))
from pc_vqf_module import App
from test_device_versions import protocol
rows=[]
with patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical COM prohibited')),patch('pc_vqf_module.list_ports.comports',return_value=[]):
 a=App();a.withdraw();a.update()
 try:
  a.ser=SimpleNamespace(is_open=True)
  c=a.vehicle.firmware;v=a.vehicle.versions
  v.clock=lambda:101.
  for compatible in (0,1,2,255):
   c.flow.phase='submitted';c.flow.package=dict(target=1,version=20261009)
   c.flow.install_baseline=dict(imu_boot=13);c.flow.wait_started=100.
   with patch.object(v,'send',return_value=199):v.reset(True);v.tick(True)
   p=bytearray(protocol(imu_boot=14,valid=1));p[61]=compatible
   accepted=v.receive(0xA1,199,bytes(p),('device_versions',v.generation),101.)
   with patch('firmware_update.time.perf_counter',return_value=101.):c.verify_install()
   rows.append(dict(compatibility_byte=compatible,protocol_received=accepted,imu_valid=v.info['imu_valid'],
                    imu_version_displayed='103-1：1.1.8' in v.text(True),install_complete=c.flow.phase=='complete'))
 finally:
  a.ser=None
  for timer in a.tk.call('after','info'):a.after_cancel(timer)
  a.destroy()
print(json.dumps(rows,ensure_ascii=False,sort_keys=True))
for row in rows:
 expected=(True if sys.argv[2]=='baseline' else row['compatibility_byte']==1)
 if not row['protocol_received'] or any(row[k]!=expected for k in ('imu_valid','imu_version_displayed','install_complete')):
  raise SystemExit('COMPATIBILITY_PROBE_MISMATCH')
print(sys.argv[2].upper()+'_COMPATIBILITY_BEHAVIOR_CONFIRMED')
