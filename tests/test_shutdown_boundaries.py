"""Headless regression checks for shutdown during in-flight operations."""
import threading
import unittest
from unittest.mock import Mock, patch

from test_support import load_display


class ShutdownBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.m = load_display()
        self.d = self.m.Display.__new__(self.m.Display)
        self.d.webServerProcess = None
        self.d.threadQuit = False

    def stop(self, *args, **kwargs):
        self.d.threadQuit = True
        return False

    def test_shutdown_during_web_health_check(self):
        self.m.START_WEBSERVER = True
        self.d.webServerProcessRestartCount = 4
        self.d.reboot = Mock()
        with patch.object(self.m.web_server, 'server_healthy', side_effect=self.stop), \
             patch.object(self.m.Display, 'writeToWebServer') as write, \
             patch.object(self.m.push_notifications, 'push_message') as notify:
            self.d.checkWebServerFunc()
        write.assert_not_called()
        notify.assert_not_called()
        self.d.reboot.assert_not_called()
        self.assertEqual(self.d.webServerProcessRestartCount, 4)

    def test_shutdown_during_gui_drain(self):
        d = self.d
        d.job = None
        d.root = Mock()
        d._drainGuiRequests = Mock(side_effect=self.stop)
        d.processQueue = Mock()
        d.poll()
        d.processQueue.assert_not_called()
        d.root.after.assert_not_called()
        self.m.logException.assert_not_called()

    def test_shutdown_during_collage_wait(self):
        d = self.d
        d.imageThreadEvent = threading.Event()
        d.collage = {'count': -1, 'numImages': 4}
        d.copyNextToCurrentData = Mock()
        d._drainGuiRequests = Mock(side_effect=self.stop)
        d.showCurrentImage = Mock()
        with patch.object(self.m.time, 'sleep'):
            self.assertFalse(d.getNextImage())
        d._drainGuiRequests.assert_called_once()
        d.showCurrentImage.assert_not_called()

    def test_regular_selection_cancelled_before_retry(self):
        d = self.d
        d._dispatchGui = Mock(return_value=False)
        with patch.object(self.m.picturesDB5, 'choose_older_than', return_value=(None, 'empty')) as choose:
            self.assertEqual(d._selectRegularImage(123), (None, 'empty'))
        choose.assert_called_once()
        d._dispatchGui.assert_called_once_with(d._resetPeopleGroup, wait=True)

    def test_quit_delegates_to_shutdown(self):
        self.d._stop_display = Mock()
        self.d.quit(2, None)
        self.d._stop_display.assert_called_once_with(f'{self.m.HOSTNAME} frame display quitting: signum=2 frame=None')
