"""WiFi loopback, policy, epoch queue cancellation and route UI. No physical IO."""
import math,socket,struct,threading,time,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import wifi_transport as wt
import route_protocol as rp
from tx_scheduler import TxQueue,priority
from pc_vqf_module import App,build_frame,FrameParser
from vehicle_protocol import response_matches
from vehicle_session import VehicleSession
from odometry_recording import OdomSample

class ImmediateAckTests(unittest.TestCase):
    def test_other_platform_leaves_socket_unchanged(self):
        sock=Mock()
        with patch.object(wt.sys,'platform','linux'):
            self.assertFalse(wt._set_immediate_ack(sock))
        sock.assert_not_called();sock.fileno.assert_not_called()
    def test_windows_socket_only_exact_sdk_control(self):
        import ctypes
        dll=Mock();dll.WSAIoctl.return_value=0;sock=Mock();sock.fileno.return_value=42
        with patch.object(wt.sys,'platform','win32'),patch.object(ctypes,'WinDLL',return_value=dll,create=True):
            self.assertTrue(wt._set_immediate_ack(sock))
        args=dll.WSAIoctl.call_args.args
        self.assertEqual((args[0],args[1],args[3],args[4],args[5]),(42,0x98000017,4,None,0))
        self.assertEqual(ctypes.cast(args[2],ctypes.POINTER(ctypes.c_uint32)).contents.value,1)
    def test_unsupported_ioctl_is_false(self):
        import ctypes
        dll=Mock();dll.WSAIoctl.return_value=-1
        with patch.object(wt.sys,'platform','win32'),patch.object(ctypes,'WinDLL',return_value=dll,create=True):
            self.assertFalse(wt._set_immediate_ack(Mock()))
    def test_missing_library_is_false(self):
        import ctypes
        with patch.object(wt.sys,'platform','win32'),patch.object(ctypes,'WinDLL',side_effect=OSError('not supported'),create=True):
            self.assertFalse(wt._set_immediate_ack(Mock()))
    def test_connection_applies_option_and_keeps_nodelay(self):
        fake=Mock()
        with patch.object(wt.socket,'create_connection',return_value=fake),patch.object(wt,'_set_immediate_ack',return_value=True) as ack:
            port=wt.SocketPort('127.0.0.1:3333')
        self.assertTrue(port.low_latency_ack);ack.assert_called_once_with(fake)
        fake.setsockopt.assert_called_once_with(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        fake.setblocking.assert_called_once_with(False)
        port.close()

class WirelessReadyTests(unittest.TestCase):
    @staticmethod
    def panel(valid,rtt):
        from drive_ui import DriveUI
        x=DriveUI.__new__(DriveUI);x.app=SimpleNamespace(ser=SimpleNamespace(_car_wifi=True),f407_check_sync_freshness=Mock(),f407_pc_sync_valid=valid,f407_pc_sync_rtt_us=rtt)
        x.vehicle=SimpleNamespace(session=SimpleNamespace(ready=Mock(return_value={'caps':0x500,'mode':0})),firmware=SimpleNamespace(flow=SimpleNamespace(busy=False)))
        return x
    def test_no_sync_not_ready_even_with_fresh_status(self):
        with self.assertRaisesRegex(ValueError,'尚未就绪'):self.panel(False,10000).ready()
    def test_slow_or_negative_rtt_not_ready(self):
        for rtt in (80001,-1):
            with self.subTest(rtt=rtt),self.assertRaisesRegex(ValueError,'尚未就绪'):self.panel(True,rtt).ready()
    def test_valid_sync_keeps_normal_drive_entry(self):
        x=self.panel(True,30000);self.assertEqual(x.ready()['mode'],0);x.app.f407_check_sync_freshness.assert_called_once()

class CodecTests(unittest.TestCase):
    def test_endpoints(self):
        self.assertEqual(wt.endpoint('192.168.4.1'),('192.168.4.1',3333))
        for s in ('host:3333','192.168.4.1:0','::1:3333','192.168.4.999'):
            with self.subTest(s=s),self.assertRaises(ValueError):wt.endpoint(s)
    def test_wireless_denies_ota_debug_raw_and_calibration(self):
        for sub in range(0x40,0x47):self.assertFalse(wt.allowed(0x40,bytes([sub])+bytes(50)))
        for cmd in (0x10,0x30,0x41,0x22):self.assertFalse(wt.allowed(cmd,b'\1'))
        self.assertFalse(wt.allowed(0x40,b'\2\1'));self.assertTrue(wt.allowed(0x40,b'\2\0'))
    def test_speed_finite_and_50rpm(self):
        for speed,ok in ((50,True),(-50,True),(50.01,False),(math.nan,False),(math.inf,False)):
            p=b'\x13'+struct.pack('<II4f',7,1,speed,0,0,0)
            self.assertEqual(wt.allowed(0x40,p),ok)
    def test_expiry_and_no_control_without_sync(self):
        app=SimpleNamespace(f407_check_sync_freshness=Mock(),f407_pc_sync_valid=True,f407_pc_sync_rtt_us=40000,f407_minus_pc_us=500)
        with patch.object(wt.time,'perf_counter_ns',return_value=1000000000):
            c,p=wt.prepare(app,0x40,b'\5'+struct.pack('<I',7))
        self.assertEqual((c,p[0],struct.unpack_from('<Q',p,1)[0],p[9]),(0x41,0x40,1150500,5))
        app.f407_pc_sync_valid=False
        with self.assertRaises(ValueError):wt.prepare(app,0x40,b'\5'+struct.pack('<I',7))
        self.assertEqual(wt.prepare(app,0x40,b'\3'),(0x40,b'\3'))
    def test_queue_stop_removes_enveloped_route_and_control(self):
        q=TxQueue();keep=build_frame(0x40,3,b'\x40'+bytes(10));q.put_nowait(keep)
        for seq,sub in ((1,0x70),(2,0x71),(4,5)):
            p=b'\x40'+struct.pack('<Q',123)+bytes([sub])+bytes(32)
            self.assertEqual(priority(0x41,p),1);q.put_nowait(build_frame(0x41,seq,p))
        self.assertEqual(len(q.discard_for_stop()),3);self.assertEqual(q.get_nowait(),keep)
    def test_route_points_and_configuration(self):
        points=rp.points_for('正方形','.5');self.assertEqual(points,[(.5,0),(.5,.5),(0,.5),(0,0)])
        p=rp.configuration(7,points,.1,120,[0,0,1,1]);self.assertEqual(len(p),52);self.assertEqual(p[:8],struct.pack('<BIBBB',0x70,7,1,4,0))
        for text in ('nan,0','6,0','0,0','1,2,3'):
            with self.assertRaises(ValueError):rp.points_for('航点列表',text)
        with self.assertRaises(ValueError):rp.configuration(7,points,.2,120,[0,0,1,1])
    def test_route_status_strict_schema_and_origin(self):
        p=bytearray(44);p[:7]=bytes([0,0x73,1,1,0,0,4]);struct.pack_into('<IQ5fI',p,8,7,8,1,2,math.pi/2,.1,.2,100)
        self.assertTrue(response_matches(0xc0,p,b'\x73'));self.assertEqual(rp.status(p)['epoch'],8)
        p[2]=2;self.assertFalse(response_matches(0xc0,p,b'\x73'))
        s=OdomSample(1,2,3,1,1,1,1,3,math.pi,0)
        x,y,yaw=rp.local_pose(s,(1,2,math.pi/2));self.assertAlmostEqual(x,1);self.assertAlmostEqual(y,0);self.assertAlmostEqual(yaw,math.pi/2)

class SocketTests(unittest.TestCase):
    def setUp(self):
        self.server=socket.socket();self.server.bind(('127.0.0.1',0));self.server.listen(1)
        self.port=wt.SocketPort('127.0.0.1:'+str(self.server.getsockname()[1]),timeout=.02)
        self.peer,_=self.server.accept();self.peer.settimeout(1)
    def tearDown(self):self.port.close();self.peer.close();self.server.close()
    def test_binary_read_write_fragmentation(self):
        p=bytes(range(256))+b'+++\r\nSEND OK\r\n'
        self.peer.sendall(p[:1]);self.assertEqual(self.port.read(50),p[:1]);self.peer.sendall(p[1:]);self.assertEqual(self.port.read(1000),p[1:])
        n=self.port.write(p);self.assertEqual(self.peer.recv(n),p[:n])
    def test_idle_timeout_bounded(self):
        at=time.perf_counter();self.assertEqual(self.port.read(1),b'');self.assertLess(time.perf_counter()-at,.2)
    def test_eof_is_not_idle(self):
        self.peer.shutdown(socket.SHUT_RDWR)
        with self.assertRaises(ConnectionError):self.port.read(1)
    def test_cancel_read_unblocks(self):
        self.port.timeout=2;result=[]
        t=threading.Thread(target=lambda:self.capture(result));t.start();time.sleep(.02);self.port.cancel_read();t.join(.3)
        self.assertFalse(t.is_alive());self.assertTrue(result)
    def capture(self,result):
        try:self.port.read(1)
        except OSError:result.append('closed')
    def test_normal_identity_handshake(self):
        from wifi_handshake import verify_normal
        reply=bytearray(80);reply[:4]=b'\0\1\1\0';struct.pack_into('<I',reply,76,0x7fff)
        def respond():
            self.peer.recv(512);frame=build_frame(0xc0,0xfd,reply);self.peer.sendall(frame[:7]);time.sleep(.01);self.peer.sendall(frame[7:])
        t=threading.Thread(target=respond);t.start()
        s=verify_normal(self.port,FrameParser,build_frame,1,None,lambda:True);t.join();self.assertEqual(s['caps'],0x7fff)

class LeaseDiagnosticTests(unittest.TestCase):
    def test_lease_guards_keep_stop_and_report_distinct_causes(self):
        for last,until,status_at,reason in ((9.74,11,10,'调度停顿'),
                (10,10,10,'运行时限'),(10,11,8.49,'整车状态')):
            send=Mock(return_value=9);event=Mock()
            s=VehicleSession(send,Mock(),event,clock=lambda:10.)
            s.last_tick=last;s.lease_until=until;s.status_at=status_at
            self.assertTrue(s._check_lease(10.))
            self.assertEqual(s.lease_until,0)
            self.assertIn(reason,event.call_args.args[1])
            send.assert_called_once_with(0x40,b'\3',('vehicle',b'\3'))

    def test_missing_heartbeat_ack_stops_and_notifies(self):
        clock=Mock(return_value=10.);send=Mock(side_effect=(9,10));event=Mock()
        s=VehicleSession(send,Mock(),event,clock=clock)
        s.lease_until=12.;s.status_at=10.;s.heartbeat_at=11.
        s.request(b'\5'+struct.pack('<I',7),timeout=.22)
        clock.return_value=10.23;s.tick()
        event.assert_any_call('halt','心跳应答超时')
        self.assertEqual([call.args[1][0] for call in send.call_args_list],[5,3])

class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ports=patch('pc_vqf_module.list_ports.comports',return_value=[]);cls.serial=patch('pc_vqf_module.serial.Serial',side_effect=AssertionError('physical IO forbidden'))
        from drive_ui import SETTINGS
        cls.settings=SETTINGS.read_bytes() if SETTINGS.exists() else None
        cls.dialogs=patch('pc_vqf_module.messagebox.showwarning');cls.dialogs.start()
        cls.ports.start();cls.serial.start();cls.app=App();cls.app.withdraw();cls.app.update()
    @classmethod
    def tearDownClass(cls):
        from drive_ui import SETTINGS
        cls.app.ser=None;cls.app.destroy();cls.ports.stop();cls.serial.stop();cls.dialogs.stop()
        if cls.settings is not None:SETTINGS.write_bytes(cls.settings)
        else:SETTINGS.unlink(missing_ok=True)
    def setUp(self):
        a=self.app;a.ser=SimpleNamespace(is_open=True,_car_wifi=True);s=a.vehicle.session
        s.status=dict(mode=0,caps=0x7fff,epoch=7,fatal=0,motion_flags=0);s.status_at=s.clock();s.transition=False;s.lease_until=0
        r=a.route_ui;r.stop_cause=None;r.run_connection=a.serial_open_token;r.run_transport='WiFi'
        r.last_odom_reject=None;r.outcome_key=None;a.traffic_log.clear()
    def tearDown(self):
        a=self.app;a.route_ui.pending=a.route_ui.active=False;a.vehicle.session.jobs.clear();a.vehicle.session.lease_until=0;a.ser=None
    def test_app_send_wraps_only_wire_frame_and_denies_ota(self):
        a=self.app;a.serial_tx_queue=TxQueue();a.f407_pc_sync_valid=True;a.f407_pc_sync_rtt_us=10000;a.f407_minus_pc_us=0
        p=b'\x13'+struct.pack('<II4f',7,1,10,10,-10,-10)
        with patch.object(a,'f407_check_sync_freshness'):
            seq=a.send_frame(0x40,p,('vehicle',p))
        frame=a.serial_tx_queue.get_nowait()
        self.assertEqual(frame[2],0x41);self.assertEqual(frame[3],seq);self.assertEqual(frame[6],0x40);self.assertEqual(frame[15:-2],p)
        with self.assertRaises(ValueError):a.send_frame(0x40,b'\x43')
        self.assertTrue(a.serial_tx_queue.empty());a.cancel_pending(seq);a._seq_tx_pending.discard(seq);a.serial_tx_queue=None
    def test_wifi_debug_and_burn_disabled(self):
        a=self.app;a.run_mode.set('DEBUG');a.select_run_mode();a.refresh_profile(True)
        self.assertEqual(a.run_mode.get(),'NORMAL');self.assertEqual(str(a.mode_selector['state']),'disabled')
        self.assertEqual(str(a.firmware_panel.burn_button['state']),'disabled')
        for tab in (a.t_jy,a.t_motor,a.t_pose):self.assertEqual(a.main_tabs.tab(tab,'state'),'hidden')
        with patch('firmware_update.filedialog.askopenfilename') as picker:a.vehicle.firmware.burn();picker.assert_not_called()
    def test_wireless_version_read_uses_only_basic_status(self):
        with patch.object(self.app.vehicle.session,'request') as request:
            self.app.vehicle.firmware.read()
        self.assertEqual([c.args[0] for c in request.call_args_list],[b'\1'])
    def test_route_observe_has_no_motion_and_bounded_plot(self):
        a=self.app;r=a.route_ui;a.main_tabs.select(r.frame);r.trace.clear();r.sample=None;r.identity=None
        s=OdomSample(a.serial_open_token,2,3,100,100,100,0,0,0,0)
        with patch.object(a.vehicle.session,'request') as request:r.observe(s);request.assert_not_called()
        self.assertIs(r.sample,s);r.observe(s);self.assertEqual(r.last_source,100)
        for i in range(7000):r.trace.append((0,0,0))
        self.assertEqual(len(r.trace),6000);r.draw()
    def test_pending_start_revoked_and_late_ack_never_restarts(self):
        a=self.app;r=a.route_ui;a.main_tabs.select(r.frame);r.identity=(a.serial_open_token,2,3)
        a.drive_ui.confirmed.set(True)
        with patch.object(a.drive_ui,'invalidate_direction'):
            for v,d in zip(a.drive_ui.dirs,(0,0,1,1)):v.set(d)
        a.drive_ui.confirmed.set(True)
        s=a.vehicle.session;s.status_at=s.clock();r.sample=OdomSample(a.serial_open_token,2,3,1,time.perf_counter_ns()//1000,time.perf_counter_ns()//1000,0,0,0,0)
        r.drive_data=dict(ping=False,mask=15,probe_result=0,echo=0,wheels=[(0,1,1)]*4);r.drive_at=time.monotonic()
        callbacks=[]
        with patch.object(s,'request',side_effect=lambda p,cb=None,**kw:callbacks.append((p,cb))):
            r.start();self.assertEqual(callbacks[0][0][0],0x70);r.revoked('STOP');callbacks[0][1](b'\0\x70',None)
        self.assertEqual(len(callbacks),1);self.assertFalse(r.active);self.assertEqual(s.lease_until,0)
    def test_explicit_route_config_ack_start_and_final_stop(self):
        a=self.app;r=a.route_ui;a.main_tabs.select(r.frame);r.identity=(a.serial_open_token,2,3)
        r.active=r.pending=False;a.drive_ui.confirmed.set(True)
        s=a.vehicle.session;s.status_at=s.clock();now=time.perf_counter_ns()//1000
        r.sample=OdomSample(a.serial_open_token,2,3,100,now,now,1,2,0,0)
        r.drive_data=dict(ping=False,mask=15,probe_result=0,echo=0,wheels=[(0,1,1)]*4);r.drive_at=time.monotonic()
        callbacks=[]
        with patch.object(s,'request',side_effect=lambda p,cb=None,**kw:callbacks.append((p,cb))):
            r.start();callbacks[0][1](b'\0\x70',None)
            self.assertEqual(callbacks[1][0],b'\x71'+struct.pack('<I',7))
            callbacks[1][1](b'\0\x71',None);self.assertTrue(r.active);self.assertEqual(s.lease_source,'route')
            response=bytearray(44);response[:7]=bytes([0,0x73,1,1,0,0,4]);struct.pack_into('<IQ5fI',response,8,7,3,1,2,0,.5,0,1)
            r.route_response(response,None,r.generation,a.serial_open_token)
            r.observe(OdomSample(a.serial_open_token,2,3,200,now,now,1.1,2,0,.1));self.assertAlmostEqual(r.trace[-1][0],.1)
            response[3]=2;r.route_response(response,None,r.generation,a.serial_open_token)
        self.assertFalse(r.active);self.assertEqual(s.lease_until,0)
    def test_route_departure_stops(self):
        r=self.app.route_ui;r.active=True;r.pending=False;self.app.main_tabs.select(self.app.t_home)
        with patch.object(self.app.vehicle,'stop') as stop:r.tab_changed();stop.assert_called_once()
        self.assertFalse(r.active)
    def test_probe_completion_shared_even_on_route_page(self):
        a=self.app;r=a.route_ui;a.drive_ui.probing=True
        reply=bytearray(40);reply[:3]=b'\0\x15\1';reply[6]=15
        r.drive_response(bytes(reply),None)
        self.assertFalse(a.drive_ui.probing)
        self.assertEqual(r.drive_data['mask'],15)
    def test_route_terminal_reason_survives_already_stopped_ui(self):
        a=self.app;r=a.route_ui;r.active=False;r.pending=False
        r.outcome_key=(a.serial_open_token,3,7)
        response=bytearray(44);response[:7]=bytes([0,0x73,1,3,2,0,4])
        struct.pack_into('<IQ5fI',response,8,7,3,1,2,0,.5,0,1)
        r.route_response(response,None,r.generation,a.serial_open_token)
        self.assertIn('融合里程来源失效',r.outcome.get())
        r.message.set('等待四轮新鲜探测')
        self.assertIn('融合里程来源失效',r.outcome.get())
    def test_wifi_stale_pose_sends_stop_and_preserves_first_cause(self):
        a=self.app;r=a.route_ui;c=a.serial_open_token;s=a.vehicle.session
        now=time.perf_counter_ns()//1000
        r.active=True;r.identity=(c,2,3);r.outcome_key=(c,3,7)
        r.sample=OdomSample(c,2,3,100,now-251000,now-70000,0,0,0,0)
        r.note_odom_reject(c,now-30000,'发布时刻无效')
        s.lease_until=s.clock()+5
        a.traffic_log.record('RX',c,b'pre')
        def stop_sent():
            a.traffic_log.written(c,b'stop',4)
            r.revoked('停止请求')
        with patch.object(a.vehicle,'stop',side_effect=stop_sent) as stop,patch.object(r,'visible',return_value=False),patch.object(a,'after'):
            r.tick();stop.assert_called_once_with()
        self.assertFalse(r.active)
        response=bytearray(44);response[:7]=bytes([0,0x73,1,3,1,1,4])
        struct.pack_into('<IQ5fI',response,8,7,3,0,0,0,.011,0,1)
        r.route_response(response,None,r.generation,c)
        self.assertIn('PC：融合里程来源超过 250ms 未更新；F407：停止/撤权',r.outcome.get())
        snap=a.traffic_log.snapshot();incident=snap['route_stop']
        self.assertEqual((incident['pre_rows'],incident['post_rows']),(1,1))
        self.assertGreater(incident['context']['pose_source_age_us'],250000)
        self.assertEqual(incident['context']['odom_last_reject'],'发布时刻无效')
    def test_recorder_failure_does_not_prevent_stop(self):
        a=self.app;r=a.route_ui;r.active=True
        with patch.object(a.traffic_log,'mark_route_stop',side_effect=OSError('diagnostics failed')) as log,patch.object(a.vehicle,'stop') as stop:
            r.stop('指定原因');stop.assert_called_once_with();log.assert_called_once()
        self.assertFalse(r.active);self.assertIn('指定原因',r.outcome.get())

if __name__=='__main__':unittest.main()
