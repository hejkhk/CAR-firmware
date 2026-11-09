"""Offline counts of actual production UI operations; no serial or motion."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from firmware_update import FirmwarePanel
from drive_ui import DriveUI

class Widget:
    def __init__(self,state='normal'): self.state=state;self.calls=0
    def cget(self,key): return self.state
    def configure(self,**kw): self.calls+=1;self.state=kw['state']

class Text:
    def __init__(self): self.text='';self.deletes=0;self.inserts=0;self.state='normal'
    def configure(self,**kw): self.state=kw['state']
    def cget(self,key): return self.state
    def get(self,*args):return self.text
    def yview(self):return (0.25,0.75)
    def yview_moveto(self,x):pass
    def offset(self,index):
        if index in ('end','end-1c'):return len(self.text)
        line,col=map(int,index.split('.'))
        return sum(len(x) for x in self.text.splitlines(True)[:line-1])+col
    def delete(self,start,end):
        self.deletes+=1;a,b=self.offset(start),self.offset(end);self.text=self.text[:a]+self.text[b:]
    def insert(self,start,text):
        self.inserts+=1;a=self.offset(start);self.text=self.text[:a]+text+self.text[a:]

class RefreshTests(unittest.TestCase):
    def panel(self):
        return NS(controller=NS(flow=NS(transferring=False),vehicle=NS(app=NS(ser=None))),read_button=Widget(),burn_button=Widget())
    def test_unchanged_firmware_controls_do_not_reconfigure(self):
        p=self.panel()
        for _ in range(500):FirmwarePanel.set_busy(p,False)
        self.assertEqual(p.read_button.calls+p.burn_button.calls,0)
    def test_busy_transfer_wifi_and_external_state_changes(self):
        p=self.panel();FirmwarePanel.set_busy(p,True)
        self.assertEqual((p.read_button.state,p.burn_button.state),('normal','disabled'))
        p.controller.flow.transferring=True;FirmwarePanel.set_busy(p,True)
        self.assertEqual(p.read_button.state,'disabled')
        p.controller.flow.transferring=False;p.controller.vehicle.app.ser=NS(_car_wifi=True)
        FirmwarePanel.set_busy(p,False);self.assertEqual((p.read_button.state,p.burn_button.state),('normal','disabled'))
        p.controller.vehicle.app.ser=None;FirmwarePanel.set_busy(p,False)
        p.burn_button.state='disabled';FirmwarePanel.set_busy(p,False)
        self.assertEqual(p.burn_button.state,'normal')
    def test_debug_no_full_replacement_for_unchanged_content(self):
        text=Text();app=NS(main_tabs=NS(select=lambda:'debug'),t_debug='debug',motor_ui=NS(debug_cache={}))
        d=NS(app=app,debug_next=0,debug_text=text,vehicle=NS(session=NS(ready=lambda n:None),snapshots={},inbox=NS(can_drops=0)))
        with patch('drive_ui.time.monotonic',return_value=100):DriveUI.render_debug(d)
        a=(text.deletes,text.inserts);old=text.text
        with patch('drive_ui.time.monotonic',return_value=101):DriveUI.render_debug(d)
        self.assertEqual(text.text,old);self.assertEqual((text.deletes,text.inserts),a)

class TextUpdateTests(unittest.TestCase):
    def test_real_tk_edits_match_complete_replacement(self):
        import tkinter as tk
        import random
        from ui_updates import update_text_lines
        root=tk.Tk();root.withdraw()
        w=tk.Text(root)
        rng=random.Random(19)
        try:
            samples=['', 'alpha', 'alpha\n', 'alpha\nbeta', 'beta', '', '\n', '重复\n重复\n尾']
            samples += ['\n'.join(rng.choice(['a','b','重复','',str(i)]) for _ in range(rng.randrange(25))) for i in range(200)]
            for value in samples:
                update_text_lines(w,value)
                self.assertEqual(w.get('1.0','end-1c'),value)
                self.assertEqual(str(w.cget('state')),'disabled')
        finally:root.destroy()

if __name__=='__main__':unittest.main()
