from pathlib import Path
import sys,json
from unittest.mock import patch
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from pc_vqf_module import App
from test_ota import ActivationTests
old=sys.argv[2]=='old'
def walk(w):
    for c in w.winfo_children():
        yield c
        yield from walk(c)
with patch('pc_vqf_module.list_ports.comports',return_value=[]),patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('no COM')):
    a=App();a.geometry('1050x760');a.advanced_ui.set(True);a.set_advanced_ui()
    a.main_tabs.select(a.vehicle.frame)
    tabs=next(w for w in walk(a.vehicle.frame) if w.winfo_class()=='TNotebook')
    page=next(t for t in tabs.tabs() if tabs.tab(t,'text')=='Flash / 维护')
    tabs.select(page);a.update();a.update_idletasks()
    buttons=[w['text'] for w in walk(a.nametowidget(page)) if w.winfo_class()=='TButton' and w.winfo_ismapped()]
    raw=[w['text'] for w in walk(a.nametowidget(page)) if w.winfo_class()=='TButton']
    for timer in a.tk.call('after','info'):a.after_cancel(timer)
    a.destroy()
t=ActivationTests();t.setUp();t.prepare();q=t.s.activate();t.s.cancel_stage()
b=bytearray(30);b[1]=0x30;b[2]=1;b[4]=1;b[5]=1
__import__('struct').pack_into('<I',b,26,512)
t.s.receive(0xC0,q,b)
activated_after_cancel=any(x[1][0]==0x43 for x in t.sent)
result=dict(old=old,flash_visible_buttons=buttons,manual_activate_control_exists='显式激活已校验镜像' in raw,
            activation_after_cancel=activated_after_cancel,physical_com_opened=False)
print(json.dumps(result,ensure_ascii=False))
if old:
    if not result['manual_activate_control_exists'] or not activated_after_cancel:raise RuntimeError('old behavior not reproduced')
else:
    if buttons!=['读取已烧录固件','烧录固件'] or result['manual_activate_control_exists'] or activated_after_cancel:
        raise RuntimeError('two-button or rollback guard failed')
