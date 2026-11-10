"""离线界面回归；禁止打开真实 COM，不把布局检查当实机验收。"""
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from simple_ui import overview
from pc_vqf_module import App
from motor_official_ui import MotorOfficialUI


class OverviewTests(unittest.TestCase):
    def app(self):
        status = dict(mode=0, fatal=0, motion_flags=0)
        return SimpleNamespace(serial_opening=False, ser=SimpleNamespace(is_open=True),
                               vehicle=SimpleNamespace(session=SimpleNamespace(
                                   status=status, status_at=100, lease_until=0)),
                               f407_pc_sync_valid=True, f407_pc_sync_last_good_at=100)

    def test_unplugged_never_shows_old_online(self):
        app = self.app(); app.ser = None
        self.assertEqual(overview(app, 100)[0:3], ('未连接', '未确认', '未同步'))

    def test_opening_is_not_handshake(self):
        app = self.app(); app.serial_opening = True
        self.assertEqual(overview(app, 100)[0], '正在连接')

    def test_handshake_is_not_device_alive(self):
        app = self.app(); app.vehicle.session.status = None
        self.assertIn('未确认', overview(app, 100)[1])

    def test_stale_and_future_status(self):
        for now in (99.9, 101.501):
            self.assertIn('过期', overview(self.app(), now)[1])

    def test_sync_does_not_claim_full_chain(self):
        text = overview(self.app(), 100)[2]
        self.assertIn('PC ↔ F407 已同步', text)
        self.assertIn('全链路状态见姿态页', text)

    def test_sync_expiry_future_and_invalid(self):
        for last, valid in ((97, True), (101, True), (0, True), (100, False)):
            app = self.app(); app.f407_pc_sync_last_good_at = last; app.f407_pc_sync_valid = valid
            self.assertIn('未同步', overview(app, 100)[2])

    def test_fault_and_running(self):
        app = self.app(); app.vehicle.session.status['fatal'] = 1
        self.assertIn('故障', overview(app, 100)[3])
        app.vehicle.session.status['fatal'] = 0; app.vehicle.session.lease_until = 101
        self.assertIn('正在运行', overview(app, 100)[3])


class SimpleGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial = patch('pc_vqf_module.serial.Serial', side_effect=AssertionError('real serial forbidden'))
        cls.ports = patch('pc_vqf_module.list_ports.comports', return_value=[])
        cls.serial.start(); cls.ports.start()
        cls.app = App()
        cls.callback_errors = []
        cls.app.report_callback_exception = lambda *args: cls.callback_errors.append(str(args))
        cls.app.withdraw(); cls.app.update()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy(); cls.ports.stop(); cls.serial.stop()

    def tearDown(self):
        self.assertEqual(self.callback_errors, [])
        self.app.ser = None
        self.app.advanced_ui.set(False); self.app.set_advanced_ui()
        self.app.show_logs.set(False); self.app.set_log_visible()
        self.app.vehicle.unlocked.set(False); self.app.motor_armed.set(False)

    def test_default_has_four_tabs_and_no_io(self):
        app = self.app
        visible = [t for t in app.main_tabs.tabs() if app.main_tabs.tab(t, 'state') != 'hidden']
        self.assertEqual(len(visible), 5)
        self.assertEqual(app.main_tabs.select(), str(app.t_home))
        self.assertFalse(app.vehicle.session.jobs)
        self.assertFalse(app.vehicle.session.lease_until)
        self.assertEqual(app.communication_log.winfo_manager(), '')
        self.assertEqual(app.motor_ui.raw_panel.winfo_manager(), '')

    def test_advanced_round_trip_no_commands_or_state_loss(self):
        app = self.app; before = dict(app.vehicle.session.jobs)
        app.motor_ui.values['move_rpm'].set('123')
        for _ in range(3):
            app.advanced_ui.set(True); app.set_advanced_ui()
            self.assertEqual(app.main_tabs.tab(app.vehicle.frame, 'state'), 'hidden')
            app.main_tabs.select(app.t_pose)
            self.assertEqual(app.main_tabs.tab(app.t_motor,'state'),'hidden')
            app.advanced_ui.set(False); app.set_advanced_ui()
            self.assertEqual(app.main_tabs.select(), str(app.t_home))
            self.assertEqual(app.motor_ui.tabs.select(), str(app.motor_ui.basic_tab))
        self.assertEqual(app.motor_ui.values['move_rpm'].get(), '123')
        self.assertEqual(app.vehicle.session.jobs, before)

    def test_log_toggle(self):
        app = self.app; app.show_logs.set(True); app.set_log_visible()
        self.assertEqual(app.communication_log.winfo_manager(), 'pack')

    def test_toolbar_stop_offline_not_claiming_hardware(self):
        app = self.app; app.motor_running = True
        app.vehicle.unlocked.set(True); app.motor_armed.set(True)
        app.stop_from_toolbar()
        self.assertFalse(app.motor_running)
        self.assertFalse(app.vehicle.unlocked.get()); self.assertFalse(app.motor_armed.get())
        self.assertIn('硬件停止未确认', app.stop_notice.get())

    def test_toolbar_connected_uses_existing_stop(self):
        app = self.app; app.ser = SimpleNamespace(is_open=True)
        with patch.object(app.vehicle.session, 'stop') as stop:
            app.stop_from_toolbar(); stop.assert_called_once_with()
        self.assertIn('请以设备反馈确认', app.stop_notice.get())

    def test_toolbar_queue_failure_is_not_success(self):
        app = self.app; app.ser = SimpleNamespace(is_open=True)
        with patch.object(app.vehicle.session, 'stop', side_effect=RuntimeError('queue full')):
            app.stop_from_toolbar()
        self.assertIn('发送失败', app.stop_notice.get())

    def test_pose_navigation_only_reads(self):
        app = self.app
        with patch.object(app, 'f407_toggle') as read:
            app.home.show_pose(); read.assert_called_once_with()
        self.assertEqual(app.main_tabs.select(), str(app.t_f407))
        self.assertFalse(app.vehicle.session.lease_until)

    def test_simple_speed_keeps_protocol_and_lock(self):
        ui = self.app.motor_ui
        ui.values['move_rpm'].set('100'); ui.values['accel'].set('100'); ui.values['direction'].set('0:正转')
        with patch.object(ui, 'send') as send:
            ui.basic_speed()
        send.assert_called_once_with(0xF1, bytes([0, 100])+struct.pack('>f', 100), motion=True, repeat=True)
        ui.armed_var.set(False)
        with self.assertRaisesRegex(ValueError, '解锁'):
            ui.basic_speed()

    def test_minimum_window_stop_and_basic_navigation_visible(self):
        app = self.app
        try:
            app.deiconify()
            app.stop_notice.set('停止发送失败；硬件停止未确认。'*12)
            for size in ('1050x760', '1180x860'):
                app.geometry(size)
                for expanded in (False, True):
                    app.advanced_ui.set(expanded); app.set_advanced_ui()
                    for page in (app.t_home, app.t_motor, app.t_f407):
                        app.main_tabs.select(page); app.update(); app.update_idletasks()
                        stop = app.stop_button
                        self.assertTrue(stop.winfo_ismapped())
                        self.assertGreaterEqual(stop.winfo_rootx(), app.winfo_rootx())
                        self.assertLessEqual(stop.winfo_rootx()+stop.winfo_width(), app.winfo_rootx()+app.winfo_width())
                        self.assertLessEqual(stop.winfo_rooty()+stop.winfo_height(), app.winfo_rooty()+app.winfo_height())
            app.main_tabs.select(app.t_home)
        finally:
            app.withdraw()
            app.stop_notice.set('软件请求不等于已确认停机')

    def test_selected_motor_only(self):
        ui = self.app.motor_ui; ui.slot_var.set('电机1')
        ui.outputs['rpm'].set('old')
        ui._slot_changed(); self.assertEqual(ui.outputs['rpm'].get(), '--')
        # 使用合法速度回包；其他地址仍记日志，但不能覆盖当前电机的显示。
        with patch.object(ui, '_decode') as decode:
            ui.on_protocol_frame(bytes.fromhex('C5 02 29 01 00 64 55 5C'), 1)
            decode.assert_not_called()
            ui.on_protocol_frame(bytes.fromhex('C5 01 29 01 00 64 54 5C'), 1)
            decode.assert_called_once_with(0x29, bytes.fromhex('01 00 64'))


class MotorLeaseBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial=patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical COM forbidden'))
        cls.ports=patch('pc_vqf_module.list_ports.comports',return_value=[])
        cls.serial.start();cls.ports.start();cls.a=App();cls.a.withdraw();cls.a.update()
        for timer in cls.a.tk.call('after','info'):cls.a.after_cancel(timer)

    @classmethod
    def tearDownClass(cls):
        cls.a.ser=None;cls.a.destroy();cls.ports.stop();cls.serial.stop()

    def setUp(self):
        import queue
        self.now=100.;self.v=self.a.vehicle;self.s=self.v.session
        self.a.ser=SimpleNamespace(is_open=True);self.a.serial_tx_queue=queue.Queue()
        self.a.pending.clear();self.a._pending_since.clear();self.s.jobs.clear()
        self.s.clock=lambda:self.now;self.s.receipt_clock=lambda:self.now;self.s.last_tick=self.now;self.s.lease_until=0;self.s.lease_source=None
        self.s.transition=False;self.s.status=None;self.s.status_at=self.now
        self.v.duration.set('1');self.v.unlocked.set(False);self.a.motor_armed.set(False)
        self.v.clear_legacy_motion();self.v.firmware.flow.phase='idle'
        self.a.motor_status_pending=False;self.a.motor_rx_pending=False
        self.scheduled=[]
        self.time_patch=patch('pc_vqf_module.time.monotonic',side_effect=lambda:self.now)
        self.timer_patch=patch.object(self.a,'after',side_effect=lambda ms,fn=None,*args:self.scheduled.append((ms,fn)))
        self.time_patch.start();self.timer_patch.start()

    def tearDown(self):
        self.timer_patch.stop();self.time_patch.stop();self.a.ser=None
        self.v.clear_legacy_motion();self.s.lease_until=0;self.s.lease_source=None;self.s.jobs.clear()

    def ready(self,mode=1):
        from test_vehicle import status
        from vehicle_protocol import decode_status
        self.s.status=decode_status(status(mode=mode));self.s.status_at=self.now
        self.s.transition=False;self.v.unlocked.set(True);self.a.motor_armed.set(True)

    def drain(self):
        from pc_vqf_module import FrameParser
        result=[];parser=FrameParser()
        while not self.a.serial_tx_queue.empty():result.extend(parser.feed(self.a.serial_tx_queue.get_nowait()))
        return result

    def moving(self,frames):
        return [p for cmd,seq,p in frames if cmd==0x30 and p and
                ((p[0]==2) or (p[0] in (4,6) and len(p)>(4 if p[0]==4 else 8) and
                              0xE0<=p[4 if p[0]==4 else 8]<=0xF7))]

    def start(self):
        self.ready();self.a.motor_ui.basic_speed();self.assertTrue(self.s.lease_until)
        self.assertEqual(self.s.lease_source,'legacy');self.assertTrue(self.a.motor_running)
        self.assertTrue(self.moving(self.drain()));return self.a.motor_tick_generation

    def test_debug_ack_window_cannot_start_with_one_unlock(self):
        self.ready(mode=0);self.v.mode.set('DEBUG');self.v.change_mode()
        seq=next(k for k,j in self.s.jobs.items() if j[0][0]==2)
        self.assertTrue(self.s.receive(0xC0,seq,b'\0\2',self.now))
        self.assertIsNone(self.s.status);self.a.motor_armed.set(True)
        with self.assertRaises(ValueError):self.a.motor_ui.basic_speed()
        self.assertFalse(self.moving(self.drain()));self.assertFalse(self.a.motor_running)
        self.assertFalse(self.s.lease_until)

    def test_each_single_unlock_is_insufficient(self):
        for armed,unlocked in ((False,False),(False,True),(True,False)):
            self.ready();self.a.motor_armed.set(armed);self.v.unlocked.set(unlocked)
            with self.assertRaises(ValueError):self.a.motor_ui.basic_speed()
            self.assertFalse(self.moving(self.drain()));self.assertFalse(self.s.lease_until)

    def test_missing_stale_future_wrong_mode_and_transition_reject(self):
        for change in ('none','stale','future','normal','maintenance','transition'):
            self.ready()
            if change=='none':self.s.status=None
            elif change=='stale':self.s.status_at=self.now-1.51
            elif change=='future':self.s.status_at=self.now+.01
            elif change=='normal':self.s.status['mode']=0
            elif change=='maintenance':self.s.status['mode']=2
            else:self.s.transition=True
            with self.assertRaises(ValueError):self.a.motor_ui.basic_speed()
            self.assertFalse(self.moving(self.drain()),change)

    def test_fault_lock_and_firmware_busy_reject(self):
        for change in ('fatal','motion_flags','firmware'):
            self.ready();self.v.firmware.flow.phase='idle'
            if change=='firmware':self.v.firmware.flow.phase='submitted'
            else:self.s.status[change]=1 if change=='fatal' else 2
            with self.assertRaises(ValueError):self.a.motor_ui.basic_speed()
            self.assertFalse(self.moving(self.drain()))
        self.v.firmware.flow.phase='idle'

    def test_duration_requires_finite_one_to_120_seconds(self):
        for seconds in ('0','.5','121','nan','inf','bad'):
            self.ready();self.v.duration.set(seconds)
            with self.assertRaises(ValueError):self.a.motor_ui.basic_speed()
            self.assertFalse(self.moving(self.drain()));self.assertFalse(self.s.lease_until)
        self.v.duration.set('1');self.start();self.assertEqual(self.s.lease_until,101.)

    def test_repeat_never_extends_deadline_and_stops_before_refresh(self):
        generation=self.start();deadline=self.s.lease_until
        for i in range(1,10):
            self.now=100.+i/10;self.s.status_at=self.now;self.s.tick()
            for seq,job in list(self.s.jobs.items()):
                if job[0][0]==5:self.s.receive(0xC0,seq,b'\0\5',self.now)
            self.a.motor_tick(generation);self.assertEqual(self.s.lease_until,deadline)
            self.assertTrue(self.moving(self.drain()))
        self.now=101.;self.s.status_at=self.now
        self.a.motor_tick(generation)  # 故意先于VehicleUI.tick到达，不得再续350ms网关租约。
        frames=self.drain();self.assertFalse(self.moving(frames))
        self.assertTrue(any(cmd==0x40 and p==b'\3' for cmd,seq,p in frames))
        self.assertFalse(self.a.motor_running);self.assertFalse(self.s.lease_until)
        self.a.motor_tick(generation);self.assertFalse(self.moving(self.drain()))

    def test_repeated_click_does_not_extend_existing_lease(self):
        self.start();deadline=self.s.lease_until;self.now+=.1;self.s.status_at=self.now
        self.a.motor_ui.basic_speed();self.assertEqual(self.s.lease_until,deadline)

    def test_either_unlock_revocation_stops_before_next_frame(self):
        for which in ('armed','unlocked'):
            self.s.jobs.clear();self.s.lease_until=0;self.s.lease_source=None;generation=self.start()
            if which=='armed':self.a.motor_armed.set(False)
            else:self.v.unlocked.set(False)
            self.a.motor_tick(generation);frames=self.drain()
            self.assertFalse(self.moving(frames));self.assertFalse(self.a.motor_running)
            self.assertTrue(any(cmd==0x40 and p==b'\3' for cmd,seq,p in frames))

    def test_repeat_without_original_lease_never_creates_one(self):
        generation=self.start();self.s.lease_until=0;self.s.lease_source=None
        self.a.motor_tick(generation);self.assertFalse(self.moving(self.drain()))
        self.assertFalse(self.s.lease_until);self.assertFalse(self.a.motor_running)

    def test_ui_stall_stops_before_refresh(self):
        generation=self.start();self.now+=.251;self.s.status_at=self.now
        self.a.motor_tick(generation);self.assertFalse(self.moving(self.drain()))
        self.assertFalse(self.a.motor_running);self.assertFalse(self.s.lease_until)

    def test_unacknowledged_heartbeat_stops_before_refresh(self):
        generation=self.start();self.s.tick();self.drain();self.now+=.221;self.s.status_at=self.now
        self.a.motor_tick(generation);self.assertFalse(self.moving(self.drain()))
        self.assertFalse(self.a.motor_running);self.assertFalse(self.s.lease_until)

    def test_raw_motion_uses_same_gate_when_status_missing(self):
        self.a.motor_armed.set(True)
        raw=self.a.motor_build_command(1,0xF1,b'\0\x64'+struct.pack('>f',100.))
        with self.assertRaises(ValueError):self.a.motor_send_raw(raw,repeat_continuous=True)
        self.assertFalse(self.moving(self.drain()));self.assertFalse(self.a.motor_running)

    def test_failed_initial_enqueue_never_schedules_repeat(self):
        self.ready()
        with patch.object(self.a,'motor_send_payload',return_value=None):self.a.motor_ui.basic_speed()
        self.assertFalse(self.a.motor_running);self.assertFalse(self.s.lease_until)
        self.assertFalse(any(ms==100 for ms,fn in self.scheduled))

    def test_real_full_tx_queue_never_schedules_motion_retry(self):
        from tx_scheduler import TxQueue
        from pc_vqf_module import build_frame
        self.ready();self.a.serial_tx_queue=TxQueue(maxsize=1)
        # 填满真实控制通道；不能靠STOP误删配置写或无效帧来通过测试。
        self.a.serial_tx_queue.put_nowait(build_frame(0x40,0x77,b'\x13'+bytes(24)))
        self.a.motor_ui.basic_speed();frames=self.drain()
        self.assertFalse(self.moving(frames));self.assertFalse(self.a.motor_running)
        self.assertFalse(self.s.lease_until)
        self.assertTrue(any(cmd==0x40 and p==b'\3' for cmd,seq,p in frames))
        self.assertFalse(any(ms==100 for ms,fn in self.scheduled))

    def test_failed_repeat_enqueue_stops_without_retry_timer(self):
        generation=self.start();self.scheduled.clear()
        with patch.object(self.a,'motor_send_payload',return_value=None):self.a.motor_tick(generation)
        self.assertFalse(self.a.motor_running);self.assertFalse(self.s.lease_until)
        self.assertFalse(any(ms==100 for ms,fn in self.scheduled))

    def test_read_and_stop_stay_available_without_debug_or_unlock(self):
        self.s.status=None
        self.a.motor_ui.send(0x20);self.assertFalse(self.s.lease_until)
        self.a.motor_ui.send(0xFC)
        self.assertFalse(self.moving(self.drain()))

    def test_imu_direct_queries_keep_legacy_compatibility(self):
        self.s.status=None
        self.assertIsNotNone(self.a.send_frame(0x10,b'\5\x50',('jy_ping',)))
        self.assertFalse(self.s.lease_until)



if __name__ == '__main__':
    unittest.main()
