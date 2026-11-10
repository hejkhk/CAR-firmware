"""USB recovery is limited to an acknowledged F407 installation and the same USB identity."""
import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pc_vqf_module as m

ID=(0x0483,0x5740,'board-a')
def port(name='COM8',identity=ID):
    return SimpleNamespace(device=name,vid=identity[0],pid=identity[1],serial_number=identity[2])

class FirmwareUsbReconnectTests(unittest.TestCase):
    def app(self):
        a=m.App.__new__(m.App);a.serial_open_token=7;a.serial_opening=False
        a.ser=SimpleNamespace(port='COM8',is_open=False);a.log=Mock();a.after=Mock()
        a.close_serial=Mock();a._start_serial_connection=Mock()
        flow=SimpleNamespace(activation_acknowledged=True,awaiting_install=True,
                             package={'target':0},wait_started=99.,generation=3)
        a.vehicle=SimpleNamespace(firmware=SimpleNamespace(flow=flow,progress=Mock()))
        a._connected_usb_identity=ID
        return a
    def ticket(self,a):
        t=dict(flow=a.vehicle.firmware.flow,generation=3,identity=ID,port='COM8',deadline=130.)
        a._firmware_reconnect=t;return t
    def test_acknowledged_f407_schedules_identity_bound_reconnect(self):
        a=self.app()
        with patch.object(m.time,'perf_counter',return_value=100),patch.object(m.messagebox,'showerror') as e:
            a._handle_serial_failure('RX','device reset')
        e.assert_not_called();self.assertEqual(a._firmware_reconnect['identity'],ID)
        a.close_serial.assert_called_once_with(_final=True);a.after.assert_called_once()
    def test_missing_usb_identity_does_not_guess_other_port(self):
        a=self.app();a._connected_usb_identity=None
        with patch.object(m.time,'perf_counter',return_value=100):a._handle_serial_failure('RX','reset')
        self.assertNotIn('_firmware_reconnect',a.__dict__);a.after.assert_not_called()
    def test_retry_only_opens_original_identity_without_any_commands(self):
        a=self.app();t=self.ticket(a)
        with patch.object(m.time,'perf_counter',return_value=101):a._retry_firmware_connection(t)
        a._start_serial_connection.assert_called_once_with('COM8',ID)
    def test_expired_retry_leaves_install_unknown(self):
        a=self.app();t=self.ticket(a)
        with patch.object(m.time,'perf_counter',return_value=130):a._retry_firmware_connection(t)
        a._start_serial_connection.assert_not_called();self.assertTrue(a.vehicle.firmware.flow.awaiting_install)
        self.assertNotIn('_firmware_reconnect',a.__dict__)
    def test_cancelled_timer_is_inert(self):
        a=self.app();t=self.ticket(a);a.__dict__.pop('_firmware_reconnect')
        a._retry_firmware_connection(t);a._start_serial_connection.assert_not_called()
    def test_changed_flow_is_inert(self):
        a=self.app();t=self.ticket(a);a.vehicle.firmware.flow=SimpleNamespace()
        a._retry_firmware_connection(t);a._start_serial_connection.assert_not_called()
    def test_changed_generation_is_inert(self):
        a=self.app();t=self.ticket(a);a.vehicle.firmware.flow.generation+=1
        a._retry_firmware_connection(t);a._start_serial_connection.assert_not_called()
    def test_already_connected_or_opening_does_not_spawn_another_open(self):
        for opening,connected in ((True,False),(False,True)):
            a=self.app();t=self.ticket(a);a.serial_opening=opening;a.ser.is_open=connected
            with patch.object(m.time,'perf_counter',return_value=101):a._retry_firmware_connection(t)
            a._start_serial_connection.assert_not_called()
    def test_manual_connect_cancels_old_retry(self):
        a=self.app();self.ticket(a);a.port=Mock();a.port.get.return_value='COM8'
        a.toggle();self.assertNotIn('_firmware_reconnect',a.__dict__)
        a._start_serial_connection.assert_called_once_with('COM8')
    def test_open_failure_retries_without_error_popup(self):
        a=self.app();self.ticket(a);a.serial_opening=True;a.btn_conn=Mock();a.lbl_conn=Mock()
        with patch.object(m.time,'perf_counter',return_value=100),patch.object(m.messagebox,'showerror') as e:a._finish_serial_open(7,'COM8',None,OSError('not enumerated'))
        e.assert_not_called();a.after.assert_called_once();self.assertFalse(a.serial_opening)
    def worker(self,entries,expected=ID):
        a=SimpleNamespace(serial_open_results=queue.Queue())
        reply=m.build_frame(0x81,0xfe,b'STM32-GW?')
        candidate=SimpleNamespace(reset_input_buffer=Mock(),write=Mock(side_effect=len),
                                  in_waiting=len(reply),read=Mock(return_value=reply),close=Mock())
        with patch.object(m.list_ports,'comports',return_value=entries),patch.object(m.serial,'Serial',return_value=candidate) as serial:
            m.App._serial_open_worker(a,7,'COM8',expected)
        return serial,a.serial_open_results.get_nowait(),candidate
    def test_wrong_usb_identity_never_opens_port(self):
        serial,result,_=self.worker([port(identity=(0x0483,0x5740,'other-board'))])
        serial.assert_not_called();self.assertIsNone(result[2]);self.assertIsInstance(result[3],OSError)
    def test_ambiguous_usb_identity_never_opens_port(self):
        serial,result,_=self.worker([port(),port('COM11')])
        serial.assert_not_called();self.assertIsNotNone(result[3])
    def test_same_usb_identity_can_return_with_different_com_number(self):
        serial,result,c=self.worker([port('COM11')])
        self.assertEqual(serial.call_args.args[0],'COM11');self.assertEqual(result[1],'COM11')
        self.assertIsNone(result[3]);self.assertIs(result[2],c);self.assertEqual(c._car_usb_identity,ID)
        c.write.assert_called_once() # ECHO only; no activation/upload/motion replay.

if __name__=='__main__':unittest.main()
