"""Verify uptime menu updates without mutable module-level display strings."""
import unittest
import threading
from datetime import datetime
from unittest.mock import Mock, patch
from test_support import load_display


class UptimeTests(unittest.TestCase):
    def test_uptime_refresh(self):
        m = load_display()
        m.START_DATE = datetime(2026, 11, 25, 12)
        d = m.Display.__new__(m.Display)
        d.webServerProcess = None
        d.varLock = threading.RLock()
        d.helpMenu = Mock()
        with patch.object(m, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 25, 13)
            d.uptime()
            d.helpMenu.entryconfigure.assert_called_once_with(
                9, label='Started on Nov 25: ', accelerator='Up for 1:00:00')
            clock.now.return_value = datetime(2026, 11, 25, 14)
            d.uptime()
            d.helpMenu.entryconfigure.assert_called_with(
                9, label='Started on Nov 25: ', accelerator='Up for 2:00:00')
            d.helpMenu = None
            d.uptime()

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
