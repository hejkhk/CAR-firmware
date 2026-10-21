import os,re,time,types,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from odometry_recording import OdomRecording,OdomRecordingPanel
import odometry_live as live
from drive_ui import DriveUI

class ReviewLifecycleTests(unittest.TestCase):
    def panel(self):
        model=OdomRecording();model.bind_connection(1)
        drive=NS(confirmed=NS(get=lambda:True),dirs=[NS(get=lambda:0) for _ in range(4)])
        session=NS(status={'caps':0x800},status_at=time.monotonic(),request=Mock())
        app=NS(f407_protocol_received=True,f407_protocol_compatible=True,f407_capabilities=0x800,f103_capabilities=0x800,f103_protocol_compatible=True,drive_ui=drive,vehicle=NS(session=session))
        p=NS(model=model,app=app,connection=lambda:1,start_pending=False,start_generation=0,refresh=Mock())
        if hasattr(OdomRecordingPanel,'invalidate_configuration'):
            p.invalidate_configuration=types.MethodType(OdomRecordingPanel.invalidate_configuration,p)
        return p
    def test_disconnect_before_first_sample_stops(self):
        p=self.panel();p.model.start(0);p.model.bind_connection(None)
        self.assertFalse(p.model.recording);self.assertFalse(p.model.have_data)
        p.model.bind_connection(2);self.assertFalse(p.model.recording)
    def test_change_connection_before_first_sample_stops(self):
        p=self.panel();p.model.start(0);p.model.bind_connection(2)
        self.assertFalse(p.model.recording)
    def test_real_drive_direction_change_stops_recording(self):
        p=self.panel();p.model.start(0);p.model.distance_m=.25;p.model.have_data=True
        d=NS(confirmed=NS(set=Mock()),action=Mock(),stop=Mock(),feedback=NS(set=Mock()),recording_panel=p)
        with patch('drive_ui.SETTINGS') as settings:DriveUI.invalidate_direction(d)
        self.assertFalse(p.model.recording);self.assertTrue(p.model.clear_required)
        self.assertEqual(p.model.distance_m,.25);d.action.assert_called_once();settings.unlink.assert_called_once()
    def test_real_drive_direction_change_cancels_pending_start(self):
        p=self.panel();live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        d=NS(confirmed=NS(set=Mock()),action=Mock(),stop=Mock(),feedback=NS(set=Mock()),recording_panel=p)
        with patch('drive_ui.SETTINGS'):DriveUI.invalidate_direction(d)
        callback(b'\0\x60',None);self.assertFalse(p.model.recording);self.assertFalse(p.start_pending)
    def test_changed_signs_rechecked_at_ack(self):
        p=self.panel();live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        p.app.drive_ui.dirs[0].get=lambda:1;callback(b'\0\x60',None)
        self.assertFalse(p.model.recording);self.assertFalse(p.start_pending)
    def test_confirmation_rechecked_at_ack(self):
        p=self.panel();live.start(p);callback=p.app.vehicle.session.request.call_args.args[1]
        p.app.drive_ui.confirmed.get=lambda:False;callback(b'\0\x60',None)
        self.assertFalse(p.model.recording);self.assertFalse(p.start_pending)
    def test_build_id_matches_packaged_version(self):
        root=Path(os.environ.get('CAR_REVIEW_ROOT',Path(__file__).resolve().parents[1]))
        source=(root/'F407Project/Core/Src/f103_link.c').read_text(encoding='utf8')
        version=int(re.search(r'^VERSION=(\d+)',(root/'F407Project/Bootloader/build_release.py').read_text(encoding='utf8'),re.M)[1])
        header=root/'F407Project/Core/Inc/firmware_version.h'
        if header.exists():
            self.assertIn('#define F407_BUILD_ID            CAR_FIRMWARE_BUILD_ID',source)
            value=int(re.search(r'#define CAR_FIRMWARE_BUILD_ID\s+(\d+)u',header.read_text(encoding='utf8'))[1])
        else:value=int(re.search(r'#define F407_BUILD_ID\s+(\d+)u',source)[1])
        self.assertEqual(value,version)
    def test_real_tk_direction_variable_stops_without_combobox_event(self):
        from pc_vqf_module import App
        with patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical IO forbidden')), \
             patch('pc_vqf_module.list_ports.comports',return_value=[]), \
             patch('drive_ui.load_directions',return_value=[0,0,1,1]),patch('drive_ui.SETTINGS') as settings:
            app=App();app.withdraw();errors=[];app.report_callback_exception=lambda *v:errors.append(v)
            try:
                panel=app.drive_ui.recording_panel;panel.model.start(0);panel.model.have_data=True;panel.model.distance_m=.2
                app.vehicle.stop=Mock();app.drive_ui.dirs[0].set(1)
                self.assertFalse(panel.model.recording);self.assertTrue(panel.model.clear_required)
                self.assertEqual(panel.model.distance_m,.2);app.vehicle.stop.assert_called_once();settings.unlink.assert_called_once()
                self.assertFalse(errors)
            finally:
                for token in app.tk.call('after','info'):app.after_cancel(token)
                app.destroy()
    def test_stopping_then_direction_edit_preserves_cumulative(self):
        p=self.panel();p.model.distance_m=.5;p.model.have_data=True
        if not hasattr(p,'invalidate_configuration'):self.fail('missing configuration lifecycle invalidation')
        p.invalidate_configuration();self.assertEqual(p.model.distance_m,.5);self.assertTrue(p.model.clear_required)

if __name__=='__main__':unittest.main()
