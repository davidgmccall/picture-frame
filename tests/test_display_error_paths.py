"""Headless tests for module-level callbacks and error reporting."""
import unittest
from unittest.mock import Mock, patch
from test_support import load_display, make_display


class DisplayErrorPathsTests(unittest.TestCase):
    def test_remaining_seconds(self):
        m = load_display()
        m.WAIT_SECS = 60
        with patch.object(m, 'logException') as report:
            self.assertEqual(m.remainingSecs(100, 115), '45')
            self.assertEqual(m.remainingSecs(None, 115), '0')
            report.assert_not_called()
            self.assertEqual(m.remainingSecs('invalid', 115), '0')
            self.assertIsInstance(report.call_args.args[0], TypeError)

    def test_web_write_failure(self):
        m, d = make_display()
        error = OSError('pipe closed')
        with patch.object(m.web_server, 'write_message', side_effect=error), patch.object(m, 'logException') as report:
            self.assertFalse(d.writeToWebServer('message'))
            report.assert_called_once_with(error)

    def test_event_and_exception_forwarding(self):
        m = load_display(mock_exceptions=False)
        m.logger = Mock()
        m.printEvent(Mock(keysym='a', keycode=38, char='a'))
        m.logger.debug.assert_called_once_with('keysym=%s, keycode=%s, e.keycode=%s', 'a', '38', 'a')
        error = ValueError('example')
        with patch.object(m._exception_reporter, 'report') as report:
            m.logException(error, 'context', False)
            report.assert_called_once_with(error, logger=m.logger, hostname=m.HOSTNAME, filename=m.__file__, additional='context', notify=False)
