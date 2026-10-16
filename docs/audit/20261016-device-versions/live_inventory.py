from pathlib import Path
import sys, time, json
from unittest.mock import patch
R = Path.cwd(); sys.path.insert(0, str(R/'PC'))
from pc_vqf_module import App

tx, rx, snapshots, errors = [], [], [], []
send = App.send_frame
handle = App.handle

def sending(self, cmd, payload, context=None):
    tx.append(dict(cmd=cmd, payload=bytes(payload).hex(), context=context, pc_us=time.perf_counter_ns()//1000))
    # This live inventory test must never write motion/configuration/OTA/reset commands.
    if (cmd, bytes(payload)) not in ((0x40,b'\1'), (0x40,b'\x24'), (0x40,b'\x27'),
                                     (0x21,b'\1')) and not (cmd == 0x20 and payload[:1] == b'\4'):
        raise AssertionError(('unexpected command',cmd,bytes(payload).hex()))
    return send(self, cmd, payload, context)

def handling(self, cmd, seq, p, rx_pc_us=None):
    if cmd in (0xA1,0xC0):
        rx.append(dict(cmd=cmd, seq=seq, p=bytes(p).hex(), rx_pc_us=rx_pc_us))
    return handle(self,cmd,seq,p,rx_pc_us)

with patch.object(App,'send_frame',sending), patch.object(App,'handle',handling), \
     patch('pc_vqf_module.messagebox.showerror', side_effect=lambda *x: errors.append(repr(x))), \
     patch('pc_vqf_module.messagebox.showwarning', side_effect=lambda *x: errors.append(repr(x))):
    print('CREATING',flush=True); a = App(); a.withdraw(); print('CREATED',flush=True)
    a.report_callback_exception = lambda *args: errors.append(repr(args))
    a.port.set('COM8'); a.toggle(); print('CONNECTING',flush=True)
    start = time.perf_counter()
    def sample():
        snapshots.append(dict(elapsed=time.perf_counter()-start,text=a.vehicle.version_text.get(),
                              pose_running=a.f407_running, status=a.vehicle.session.status))
        if time.perf_counter()-start < 12:
            a.after(250,sample)
        else:
            v=a.vehicle.versions
            out=dict(port='COM8',seconds=time.perf_counter()-start,tx=tx,rx=rx,snapshots=snapshots,
                     errors=errors,info=v.info,arm=v.arm,diag=v.diag,
                     installed_or_erased=False,meaning='actual automatic connect/read-only inventory; no manual version request')
            Path('validation_runs/device_versions_20261016/LIVE.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=lambda x: x.hex() if isinstance(x,bytes) else repr(x)),encoding='utf8')
            a.close_serial(_final=True)
            for timer in a.tk.call('after','info'): a.after_cancel(timer)
            a.destroy()
    a.after(250,sample); print('MAINLOOP',flush=True); a.mainloop()
assert not errors,errors
assert any('F407：0.10.5' in s['text'] and '103-1：1.1.8' in s['text'] for s in snapshots),snapshots[-1]
assert all(not s['pose_running'] for s in snapshots)
assert all('103-2：1.0.2' not in s['text'] for s in snapshots)
print('LIVE PASS: COM8 automatic F407 0.10.5 / IMU 1.1.8 / ARM offline; read-only; no pose stream or OTA')
