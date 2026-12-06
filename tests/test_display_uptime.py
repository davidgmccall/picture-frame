"""Verify uptime in the About dialog and display-owned callbacks."""
import unittest
import threading
from datetime import datetime
from unittest.mock import Mock, patch
from test_support import load_display


class UptimeTests(unittest.TestCase):
    def test_about_dialog_shows_version_start_time_and_current_uptime(self):
        m = load_display()
        m.START_DATE = datetime(2026, 11, 25, 12)
        m.APP_VERSION = 'v2.2.0'
        d = m.Display.__new__(m.Display)
        d.root = Mock()
        d.resetRestartTS = Mock()
        with patch.object(m, 'datetime') as clock, patch.object(m, 'AboutDialog') as dialog:
            clock.now.return_value = datetime(2026, 11, 25, 13, microsecond=123)
            d.showAbout()
            dialog.assert_called_once_with(
                d.root, 'Version: v2.2.0\n\nStarted on Nov 25, 2026 at 12:00:00 PM\nUp for 1:00:00',
                font=m.gui_menus.HELP_MENU_FONT)
            dialog.return_value.winfo_exists.return_value = True
            d.showAbout()
            dialog.return_value.lift.assert_called_once()
            dialog.assert_called_once()
            dialog.return_value.winfo_exists.return_value = False
            clock.now.return_value = datetime(2026, 11, 25, 14)
            d.showAbout()
            dialog.assert_called_with(
                d.root, 'Version: v2.2.0\n\nStarted on Nov 25, 2026 at 12:00:00 PM\nUp for 2:00:00',
                font=m.gui_menus.HELP_MENU_FONT)

    def test_inactivity_closes_about_before_resuming(self):
        m = load_display()
        m.WAIT_SECS = 10
        d = m.Display.__new__(m.Display)
        dialog = d._about_dialog = Mock()
        d.restartTS = 0
        d.animate = False
        d.openImage = Mock(return_value=True)
        d.paint = Mock()
        d.setMenu = Mock()
        d.setAnimation = Mock(side_effect=lambda _: dialog.destroy.assert_called_once())
        with patch.object(m.picturesDB5, 'is_in_review', return_value=False):
            d._resumeAfterInactivity(10)
            dialog.destroy.assert_not_called()
            d._resumeAfterInactivity(11)
            d.setAnimation.assert_called_once_with(True)
            self.assertIsNone(d._about_dialog)
            d._about_dialog = Mock(winfo_exists=Mock(return_value=False))
            d._resumeAfterInactivity(12)
            dialog.destroy.assert_called_once()

    def test_callbacks_target_owning_display(self):
        m = load_display()
        first = m.Display.__new__(m.Display)
        first.webServerProcess = None
        first.varLock = threading.RLock()
        second = m.Display.__new__(m.Display)
        second.webServerProcess = None
        second.varLock = threading.RLock()
        for d in (first, second):
            d.setAnimation = Mock()
            d.cancelCollage = Mock()
            d.restartTS = 0
        @m.stopAnimation
        @m.resetTS
        def action(self, value):
            return value
        with patch.object(m.Display, 'writeToWebServer') as send, patch.object(m.time, 'time', return_value=123):
            self.assertEqual(action(second, 42), 42)
            send.assert_called_once_with('i:start=123\n')
        second.setAnimation.assert_called_once_with(False)
        second.cancelCollage.assert_called_once_with()
        first.setAnimation.assert_not_called()
        first.cancelCollage.assert_not_called()
        self.assertEqual(first.restartTS, 0)
        self.assertEqual(second.restartTS, 123)
