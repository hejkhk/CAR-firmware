"""Window destruction must wait for the requested journal drain without joining Tk."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from pc_vqf_module import App

class ShutdownDrainTests(unittest.TestCase):
    def app(self):
        return SimpleNamespace(after=Mock(),destroy=Mock(),lbl_conn=Mock())
    def test_pending_writer_keeps_window_alive_and_schedules_check(self):
        a=self.app();j=SimpleNamespace(worker=Mock(),error='');j.worker.is_alive.return_value=True
        App._finish_close_app(a,j)
        a.destroy.assert_not_called();j.worker.join.assert_not_called()
        self.assertEqual(a.after.call_args.args[0],50)
    def test_drained_writer_allows_final_destroy(self):
        a=self.app();j=SimpleNamespace(worker=Mock(),error='');j.worker.is_alive.return_value=False
        App._finish_close_app(a,j)
        self.assertEqual(a.after.call_args.args,(150,a.destroy));j.worker.join.assert_not_called()
    def test_empty_journal_allows_final_destroy(self):
        a=self.app();App._finish_close_app(a,None)
        self.assertEqual(a.after.call_args.args,(150,a.destroy))

if __name__=='__main__':unittest.main()
