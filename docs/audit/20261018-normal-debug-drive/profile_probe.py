"""实际创建PC窗口核对页面契约；串口构造被替换，绝不连接设备。"""
from pathlib import Path
import argparse,sys
from unittest.mock import patch
p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('expected',choices=('legacy','new'));a=p.parse_args()
sys.path.insert(0,str(a.root.resolve()/'PC'))
import pc_vqf_module as pc
with patch.object(pc.serial,'Serial',side_effect=RuntimeError('physical IO forbidden')),patch.object(pc.list_ports,'comports',return_value=[]):
 app=pc.App();app.withdraw();app.update_idletasks()
 base={t for t in app.main_tabs.tabs() if app.main_tabs.tab(t,'state')!='hidden'}
 app.advanced_ui.set(True);app.set_advanced_ui()
 expanded={t for t in app.main_tabs.tabs() if app.main_tabs.tab(t,'state')!='hidden'}
 values=(int('mode_selector' in app.__dict__),len(expanded-base),int('drive_ui' in app.__dict__),int(str(app.vehicle.frame) in expanded))
 for ident in app.tk.call('after','info'):app.after_cancel(ident)
 app.destroy()
expected=(1,1,1,0) if a.expected=='new' else (0,3,0,1)
if values!=expected:raise RuntimeError(str((values,expected)))
print(f'PROFILE_CONTRACT {a.expected} mode_selector={values[0]} advanced_extra={values[1]} drive_page={values[2]} six_axis_visible={values[3]} hardware_IO=0')
