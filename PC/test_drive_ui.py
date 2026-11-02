"""驾驶/模式离线回归：真实Tk + 生产纯函数，不开COM、不操作车轮。"""
import math
import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from drive_ui import MIX, wheel_rpm, compact_pose, drive_status, render_compact
from pc_vqf_module import App
from vehicle_protocol import response_matches


def compact(boot=1,sample=900000):
    p=bytearray(80);p[:8]=bytes([7,1,1,0,6,1,1,1])
    struct.pack_into('<I',p,8,1000);struct.pack_into('<Q',p,16,sample)
    struct.pack_into('<8f',p,32,1,0,0,0,.1,.2,.3,.4);struct.pack_into('<Q',p,72,boot)
    return p


def status(mode=0):
    return dict(mode=mode,caps=0x7ff,epoch=7,fatal=0,motion_flags=0,token=0)


class DriveMathTests(unittest.TestCase):
    def test_eight_differential_mix(self):
        rpm=.1*60/(math.pi*.065)
        self.assertEqual(len(MIX),8)
        for key,(l,r) in MIX.items():
            with self.subTest(key=key):
                self.assertEqual(wheel_rpm(key,.1,[0]*4),(l*rpm,l*rpm,r*rpm,r*rpm))
        self.assertEqual(MIX['N'],(1,1));self.assertEqual(MIX['S'],(-1,-1))
        self.assertEqual(MIX['E'],(1,-1));self.assertEqual(MIX['W'],(-1,1))
        self.assertTrue(all(l*r>0 for k,(l,r) in MIX.items() if len(k)==2))

    def test_direction_order_and_sign_are_per_wheel(self):
        a=wheel_rpm('N',.1,[0]*4);b=wheel_rpm('N',.1,[0,1,0,1])
        self.assertEqual(b,(a[0],-a[1],a[2],-a[3]))

    def test_invalid_inputs_never_create_speed(self):
        for speed in (0,-1,.501,float('nan'),float('inf'),'oops'):
            with self.subTest(speed=speed),self.assertRaises(ValueError):wheel_rpm('N',speed,[0]*4)
        for dirs in ([0]*3,[0,0,2,1]):
            with self.assertRaises(ValueError):wheel_rpm('N',.1,dirs)
        with self.assertRaises(ValueError):wheel_rpm('strafe',.1,[0]*4)
        with self.assertRaises(ValueError):wheel_rpm('N',.1,[0]*4,ratio=8)
        with self.assertRaises(ValueError):wheel_rpm('N',.1,[0]*4,diameter=.07)

    def test_compact_schema_finite_and_norm(self):
        self.assertTrue(compact_pose(compact())['valid'])
        for offset,value in ((0,6),(1,2),(2,2),(3,3),(5,2),(6,2),(7,2)):
            p=compact();p[offset]=value
            with self.subTest(offset=offset),self.assertRaises(ValueError):compact_pose(p)
        for n in (79,81):
            with self.assertRaises(ValueError):compact_pose((compact()+bytearray(2))[:n])
        for value in (float('nan'),float('inf'),3.):
            p=compact();struct.pack_into('<f',p,32,value)
            with self.assertRaises(ValueError):compact_pose(p)

    def test_drive_status_schema_cannot_consume_bad_reply(self):
        p=bytearray(40);p[1:3]=b'\x15\1'
        self.assertTrue(response_matches(0xc0,p,b'\x15'));self.assertEqual(drive_status(p)['mode'],0)
        for off,value in ((2,2),(3,3),(4,3),(5,2),(6,16),(7,8)):
            bad=p[:];bad[off]=value
            self.assertFalse(response_matches(0xc0,bad,b'\x15'))
        self.assertFalse(response_matches(0xc0,p+b'\0',b'\x15'))

    def render_app(self):
        return SimpleNamespace(serial_open_token=1,f407_running=True,f407_pc_sync_valid=True,
            f407_minus_pc_us=100,f407_sample_pc_us=None,f407_status=Mock(),f407_link_text=Mock(),
            f407_canvas=Mock(),heading_name=lambda x:'heading',
            f407_vars={k:Mock() for k in ('roll','pitch','yaw','yaw_cont','direction')})

    def test_compact_read_clock_and_source_mapping(self):
        a=self.render_app()
        with patch('drive_ui.time.perf_counter_ns',return_value=1000000000):
            render_compact(a,999000,compact());self.assertEqual(a.f407_sample_pc_us,899900)
            render_compact(a,700000,compact());self.assertIsNone(a.f407_sample_pc_us)
            render_compact(a,1000001,compact());self.assertIsNone(a.f407_sample_pc_us)

    def test_compact_boot_retirement_and_reconnect(self):
        a=self.render_app()
        with patch('drive_ui.time.perf_counter_ns',return_value=1000000000):
            render_compact(a,999000,compact(1,900000));render_compact(a,999001,compact(2,500000))
            self.assertEqual(a.compact_pose_boot,2);self.assertIn(1,a.compact_retired)
            render_compact(a,999002,compact(1,950000));self.assertEqual(a.compact_pose_boot,2)
            render_compact(a,999003,compact(2,400000));self.assertEqual(a.compact_last_sample,500000)
            a.serial_open_token=2;render_compact(a,999004,compact(1,300000));self.assertEqual(a.compact_pose_boot,1)

    def test_compact_invalid_never_retains_mapping(self):
        a=self.render_app();p=compact();p[2]=0
        with patch('drive_ui.time.perf_counter_ns',return_value=1000000000):
            render_compact(a,999000,p);self.assertIsNone(a.f407_sample_pc_us)
            p=compact();struct.pack_into('<I',p,8,250001);render_compact(a,999001,p)
            self.assertIsNone(a.f407_sample_pc_us)


class DriveGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial=patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical IO forbidden'))
        cls.ports=patch('pc_vqf_module.list_ports.comports',return_value=[])
        cls.serial.start();cls.ports.start();cls.settings=patch('drive_ui.load_directions',return_value=None);cls.settings.start();cls.a=App();cls.a.withdraw();cls.errors=[]
        cls.a.report_callback_exception=lambda *v:cls.errors.append(v);cls.a.update()
    @classmethod
    def tearDownClass(cls):
        for ident in cls.a.tk.call('after','info'):cls.a.after_cancel(ident)
        cls.a.destroy();cls.settings.stop();cls.ports.stop();cls.serial.stop()
    def setUp(self):
        self.d=self.a.drive_ui;self.v=self.a.vehicle;s=self.v.session
        s.jobs.clear();s.lease_until=0;s.lease_source=None;s.transition=False;s.token=0
        s.status=status();s.status_at=s.clock();self.v.firmware.flow.phase='idle'
        self.a.advanced_ui.set(False);self.a.run_mode.set('NORMAL');self.a.refresh_profile(True)
        self.d.confirmed.set(False);self.v.unlocked.set(False);self.d.probing=False;self.d.active=False
        self.d.enter_pending=False;self.a.main_tabs.select(self.a.t_home)
        self.d.generation=0;self.d.policy_ready_at=time.monotonic();self.d.policy_identity=self.d.identity(s.status)
    def tearDown(self):
        self.assertEqual(self.errors,[]);self.v.session.status=None;self.d.active=False
        self.a.advanced_ui.set(False);self.a.run_mode.set('NORMAL');self.a.refresh_profile(True)
    def visible(self):return {t for t in self.a.main_tabs.tabs() if self.a.main_tabs.tab(t,'state')!='hidden'}
    def test_normal_default_four_tabs_and_advanced_only_wit(self):
        expected={str(x) for x in (self.a.t_home,self.a.t_f407,self.a.t_drive,self.a.t_route,self.a.t_firmware)}
        self.assertEqual(self.visible(),expected)
        self.a.advanced_ui.set(True);self.a.refresh_profile(True)
        self.assertEqual(self.visible(),expected|{str(self.a.t_pose)})
        self.assertNotIn(str(self.v.frame),self.visible())
    def test_debug_tabs_not_dependent_on_advanced_and_expire(self):
        self.v.session.status=status(1);self.a.refresh_profile(True)
        for t in (self.a.t_jy,self.a.t_motor,self.a.t_debug):self.assertIn(str(t),self.visible())
        self.assertNotIn(str(self.a.t_pose),self.visible())
        self.v.session.status_at-=2;self.a.refresh_profile()
        for t in (self.a.t_jy,self.a.t_motor,self.a.t_debug):self.assertNotIn(str(t),self.visible())
    def test_maintenance_hides_debug_and_locks_drive(self):
        self.v.session.status=status(2);self.a.refresh_profile(True)
        self.assertNotIn(str(self.a.t_debug),self.visible())
        with self.assertRaises(ValueError):self.d.ready()
    def test_unknown_direction_sends_nothing(self):
        self.v.unlocked.set(True)
        with patch.object(self.v.session,'request') as send:
            with self.assertRaises(ValueError):self.d.press('N')
            with self.assertRaises(ValueError):self.d.enable(1)
            send.assert_not_called()
    def test_single_batch_order_and_release_stop(self):
        self.d.confirmed.set(True);self.v.unlocked.set(True)
        with patch.object(self.v.session,'request') as send:
            self.d.press('N');p=send.call_args.args[0]
            self.assertEqual(len(p),25);self.assertEqual(p[0],0x13)
            epoch,token,*rpm=struct.unpack('<II4f',p[1:]);self.assertEqual((epoch,token),(7,1))
            self.assertGreater(rpm[0],0);self.assertEqual(rpm[0],rpm[1]);self.assertEqual(rpm[2],rpm[3]);self.assertLess(rpm[3],0)
            self.d.release();self.assertEqual(send.call_args.args[0],b'\3');self.assertFalse(self.d.active)
    def test_enable_and_drive_share_lease_domain(self):
        self.d.confirmed.set(True);self.v.unlocked.set(True)
        with patch.object(self.v.session,'request'):
            self.d.enable(1);self.assertEqual(self.v.session.lease_source,'drive')
            self.d.press('N');self.assertEqual(self.v.session.lease_source,'drive')
    def test_probe_gates_motion_and_tracks_queued_policy(self):
        self.d.confirmed.set(True);self.v.unlocked.set(True)
        with patch.object(self.v.session,'request') as send:
            self.d.ping();self.assertTrue(self.d.probing)
            with self.assertRaises(ValueError):self.d.press('N')
            with self.assertRaises(ValueError):self.d.enable(1)
            self.assertEqual(send.call_count,1)
            p=bytearray(40);p[1:3]=b'\x15\1';self.d.status_response(p,None)
            self.assertFalse(self.d.probing);self.assertIn('不是驱动器回读确认',self.d.policy.get())
    def test_leave_direction_change_and_escape_stop(self):
        with patch.object(self.v,'stop') as stop:
            self.d.active=True;self.d.tab_changed();stop.assert_called_once()
            stop.reset_mock();self.d.confirmed.set(True)
            with patch('drive_ui.SETTINGS') as settings:self.d.invalidate_direction()
            stop.assert_called_once();self.assertFalse(self.d.confirmed.get())
    def test_calibration_normal_denied_debug_allowed(self):
        self.v.session.status=None
        self.a.run_mode.set('NORMAL')
        with self.assertRaises(ValueError):self.v.legacy_guard(0x10,b'\x03\x50\x01\0\0')
        self.a.run_mode.set('DEBUG')
        self.v.legacy_guard(0x10,b'\x03\x50\x01\0\0')
    def test_entry_marks_auto_probe_without_moving(self):
        self.a.main_tabs.select(self.a.t_drive);self.d.tab_changed()
        self.assertTrue(self.d.enter_pending);self.assertFalse(self.d.active)
    def test_old_firmware_capability_refuses_drive(self):
        self.v.session.status['caps']=0xff
        with self.assertRaises(ValueError):self.d.ready()
    def test_entry_auto_ping_only_after_fresh_handshake(self):
        self.a.main_tabs.select(self.a.t_drive);self.d.tab_changed()
        with patch.object(self.a,'after'),patch.object(self.d,'ping') as ping,patch.object(self.v.session,'request'):
            self.d.tick();ping.assert_called_once();self.assertFalse(self.d.enter_pending)
        self.d.enter_pending=True;self.v.session.status_at-=2
        with patch.object(self.a,'after'),patch.object(self.d,'ping') as ping:
            self.d.tick();ping.assert_not_called();self.assertTrue(self.d.enter_pending)
    def test_background_motor_parameters_do_not_clobber_edits(self):
        m=self.a.motor_ui;m.values['speed_p'].set('123456')
        raw=bytearray(bytes([0xc5,1,0x26,1])+struct.pack('>III',11,22,33)+bytes(2))
        raw[-2]=sum(raw[:-2])&255;raw[-1]=0x5c
        m.on_protocol_frame(raw,1);self.assertEqual(m.values['speed_p'].get(),'123456')
        with patch.object(self.a,'motor_send_raw'):m.send(0x26)
        m.on_protocol_frame(raw,1);self.assertEqual(m.values['speed_p'].get(),'11')
        m.values['speed_p'].set('555');m.on_protocol_frame(raw,1);self.assertEqual(m.values['speed_p'].get(),'555')
    def test_bad_status_callback_does_not_raise(self):
        self.d.status_response(b'bad',None);self.assertIn('格式错误',self.d.feedback.get())
    def test_expired_can_telemetry_does_not_refresh_motor_cache(self):
        p=bytearray(28);p[:3]=bytes([3,1,1]);p[16]=6;p[17:23]=bytes.fromhex('C5 01 FC 01 C3 5C')
        self.v.session.status=status(1)
        with patch.object(self.a,'motor_feed_protocol_bytes') as feed:
            self.v.telemetry(time.perf_counter_ns()//1000-300000,p);feed.assert_not_called()
    def test_minimum_window_keeps_driving_stop_controls_visible(self):
        self.a.geometry('1050x760');self.a.deiconify();self.a.main_tabs.select(self.a.t_drive)
        self.a.update_idletasks()
        stop=[b for b in self.d.frame.winfo_children() if b.winfo_class()=='TFrame']
        self.assertGreater(self.d.frame.winfo_width(),900)
        self.assertLessEqual(self.d.frame.winfo_reqheight(),self.d.frame.winfo_height())
        self.assertGreater(self.a.stop_button.winfo_width(),80)
        self.a.withdraw()
    def test_no_second_serial_and_debug_view_is_read_only(self):
        self.v.session.status=status(1);self.a.refresh_profile(True);self.a.main_tabs.select(self.a.t_debug)
        with patch.object(self.v.session,'request') as send:
            self.d.debug_next=0;self.d.render_debug();send.assert_not_called()
        self.assertIn('0x32',self.d.debug_text.get('1.0','end'));self.assertEqual(self.d.debug_text['state'],'disabled')

if __name__=='__main__':unittest.main()
