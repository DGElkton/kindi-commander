import unittest
from unittest.mock import patch
import setup_host as s


class SetupTests(unittest.TestCase):
    def setUp(self):
        for name in ('run','probe','ask'):
            mock = patch.object(s,name)
            mock.start()
            self.addCleanup(mock.stop)
        s.ask.return_value=True
        self.cards={'GPU-abc','GPU-def'}

    def test_working_host_untouched(self):
        s.probe.side_effect=['image','GPU-def\nGPU-abc']
        self.assertTrue(s.verify_gpu(self.cards,True,True))
        s.run.assert_not_called()
        s.ask.assert_not_called()

    def test_partial_no_reconfigure(self):
        s.probe.side_effect=['image','GPU-abc']
        self.assertFalse(s.verify_gpu(self.cards,True,True))
        s.run.assert_not_called()

    def test_busy_or_unknown(self):
        for active in ['abc',None]:
            s.probe.side_effect=['image',None,active]
            self.assertFalse(s.verify_gpu(self.cards,True,True))
        s.run.assert_not_called()

    def test_read_only(self):
        for answers in [[None],['image',None]]:
            s.probe.side_effect=answers
            self.assertFalse(s.verify_gpu(self.cards,False,True))
        s.ask.assert_not_called()
        s.run.assert_not_called()

    def test_nonstandard_daemon(self):
        s.probe.side_effect=['image',None]
        self.assertFalse(s.verify_gpu(self.cards,True,False))
        s.run.assert_not_called()

    def test_new_workload(self):
        s.probe.side_effect=['image',None,'','busy']
        with patch.object(s.shutil,'which',return_value='nvidia-ctk'):
            self.assertFalse(s.verify_gpu(self.cards,True,True))
        s.run.assert_not_called()

    def test_restart_then_test(self):
        s.probe.side_effect=['image',None,'','','GPU-abc\nGPU-def']
        with patch.object(s.shutil,'which',return_value='nvidia-ctk'):
            self.assertTrue(s.verify_gpu(self.cards,True,True))
        s.run.assert_called_with('sudo','systemctl','restart','docker')

    def test_remote(self):
        with patch.dict(s.os.environ,{'DOCKER_HOST':'ssh://test'}):
            self.assertIsNone(s.docker_ready(True))
        s.run.assert_not_called()
        s.probe.assert_not_called()

    def test_corruption(self):
        with patch.object(s,'PAYLOAD','YQ=='):
            with self.assertRaises(RuntimeError):s.install_program()
        s.run.assert_not_called()

    def test_mixed_cards(self):
        with patch.object(s.sys,'platform','linux'), patch.object(s.os,'getuid',return_value=1000,create=True), \
             patch.object(s.platform,'freedesktop_os_release',return_value=dict(ID='ubuntu',VERSION_ID='24.04')), \
             patch.object(s.platform,'machine',return_value='x86_64'), patch.object(s.sys,'argv',['setup']), \
             patch.object(s,'docker_ready',return_value=True), patch.dict(s.os.environ):
            s.probe.side_effect=lambda *cmd: {'nvidia-smi':'GPU-abc','lspci':'0000:01:00.0 0300: 10de:abcd\n0000:04:00.0 0302: 10de:abcd'}.get(cmd[0])
            self.assertEqual(s.main(),1)
            s.ask.assert_not_called()
            s.run.assert_called_once_with('sudo','apt-get','check')
