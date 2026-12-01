"""Headless startup tests; no workers, signals or hardware are started."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack
from unittest.mock import Mock, MagicMock, patch
from test_support import load_display
from pictureframe.configuration import ConfigurationError


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.m = load_display()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

    def mock(self, obj, name, **kwargs):
        return self.stack.enter_context(patch.object(obj, name, **kwargs))

    def root(self):
        root = Mock()
        root.winfo_screenwidth.return_value = 1200
        root.winfo_screenheight.return_value = 800
        root.winfo_rootx.return_value = 0
        root.winfo_rooty.return_value = 0
        return root

    def test_configuration_failure_exits_before_startup(self):
        error = ConfigurationError("invalid frame configuration")
        with self.assertRaises(SystemExit) as caught:
            load_display(config_error=error)
        self.assertEqual(caught.exception.code, str(error))

    def test_configuration_file_fallbacks(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / 'missing' / 'frame.log'
            temp = root / 'temperature'
            settings = {'LOG_FILE': str(log), 'TEMPERATURE_FILE': str(temp)}
            with patch.dict('os.environ', {'XDG_STATE_HOME': str(root)}):
                m = load_display(settings=settings)
            self.assertEqual(m.LOG_FILE, str(root / 'picture-frame' / 'picture-frame.log'))
            self.assertIsNone(m.TEMP_FILE)
            m.LuxTemp.assert_called_once_with(None)
            log.parent.mkdir()
            temp.touch()
            with patch.dict('os.environ', {'XDG_STATE_HOME': str(root)}):
                m = load_display(settings=settings)
            self.assertEqual(m.LOG_FILE, str(log))
            self.assertEqual(m.TEMP_FILE, str(temp))
            m.LuxTemp.assert_called_once_with(str(temp))

    def test_constructor(self):
        m = self.m
        for name in ('PanedWindow', 'Frame', 'Canvas', 'Label'):
            self.mock(m, name, side_effect=lambda *a, **k: MagicMock())
        self.mock(m.Image, 'open')
        self.mock(m.ImageTk, 'PhotoImage')
        font = self.mock(m.tkFont, 'nametofont')
        font.return_value.measure.return_value = 250
        worker = self.mock(m.application_lifecycle, 'start_worker')
        self.mock(m.signal, 'signal')
        self.mock(m, 'writeToWebServer')
        self.mock(m, 'picturesDB5')
        self.mock(m.Display, 'get_num_displayed', return_value=0)
        m.ICON_DIR = '/unused/'
        m.PAD_Y = 4
        m.INSIDE_TEMP_SIZE = 24
        locks = []
        for show, valid, width in [(True, True, 300), (True, False, None), (False, False, None)]:
            with self.subTest(show=show, valid=valid, width=width):
                m.SHOW_TIME, m.INFO_PANE_WIDTH = show, width
                m.lux_temp = Mock(valid=valid)
                root = self.root()
                worker.reset_mock()
                d = m.Display(root, animate=False)
                self.assertNotIn(d.varLock, locks)
                locks.append(d.varLock)
                with d.varLock:
                    self.assertTrue(d.varLock.acquire(blocking=False))
                    d.varLock.release()
                self.assertFalse(d.animate)
                self.assertEqual(d.showTime, show)
                self.assertEqual(d.configuredAnimationDuration, m.ANIMATION_DURATION)
                self.assertEqual(d.animationDuration, m.ANIMATION_DURATION)
                self.assertTrue(d.imageThreadEvent.is_set())
                worker.assert_not_called()
                self.assertIsNone(d.imageThread)
                self.assertIsNone(d.exportThread)
                d.startWorkers()
                d.startWorkers()
                self.assertEqual(worker.call_count, 2)
                d.threadQuit = True
                d.startWorkers()
                self.assertEqual(worker.call_count, 2)
                self.assertEqual(d.editFrameWidth, 930)
                self.assertEqual(hasattr(d, 'insideTempLabel'), valid)
                root.title.assert_called_once_with('Picture Frame')
                self.assertEqual(d.screen.add.call_count, 2)
                self.assertEqual(d.screen.add.call_args.kwargs['minsize'], (width or 200) if show else 0)

    def prepare_main(self):
        m = self.m
        self.mock(m.push_notifications, 'configure')
        self.mock(m.push_notifications, 'push_message')
        self.mock(m.os, 'nice', return_value=0)
        self.mock(m.subprocess, 'run')
        self.stack.enter_context(patch.dict(m.os.environ))
        self.mock(m.signal, 'signal')
        self.mock(m, 'UnbufferedLogger')
        self.mock(m, 'picturesDB5')
        self.mock(m, 'Menu')
        self.mock(m, 'SourceWatch', new_callable=MagicMock)
        self.mock(m.gui_menus, 'populate_and_bind')
        root = self.root()
        self.mock(m, 'Tk', return_value=root)
        display = self.mock(m, 'Display')
        return root, display

    def test_help(self):
        root, display = self.prepare_main()
        with self.assertRaises(SystemExit) as exc:
            self.m.frameMain(['picture-frame.py', '--help'])
        self.assertIsNone(exc.exception.code)
        display.assert_not_called()
        self.m.Tk.assert_not_called()

    def test_help_after_other_argument(self):
        root, display = self.prepare_main()
        with self.assertRaises(SystemExit) as exc:
            self.m.frameMain(['picture-frame.py', '--nopushover', 'help'])
        self.assertIsNone(exc.exception.code)
        display.assert_not_called()
        self.m.Tk.assert_not_called()

    def test_startup(self):
        root, display = self.prepare_main()
        server = Mock(pid=123)
        self.m.frameMain(['picture-frame.py', '--nopushover'], server)
        display.assert_called_once_with(root, 805, 1600 / 3, 1188, 788,
                                        animate=True, webServerProcess=server)
        root.winfo_screenheight.assert_called_once_with()
        root.winfo_screenwidth.assert_called_once_with()
        self.assertIs(display.call_args.kwargs['webServerProcess'], server)
        self.m.subprocess.run.assert_called_once_with(
            ('/usr/bin/sudo', '/usr/bin/renice', '-n', '-10', '123'),
            stderr=self.m.subprocess.DEVNULL, check=False)
        self.m.push_notifications.configure.assert_called_once_with(['--nopushover'])
        root.after.assert_called_once_with(1500, display.return_value.poll)
        root.mainloop.assert_called_once()
        self.m.SourceWatch.assert_called_once_with(
            root, str(Path(self.m.__file__).resolve().parent), self.m.logger,
            web_dir=None, on_change=display.return_value.restart)
        self.m.SourceWatch.return_value.__enter__.assert_called_once_with()
        self.m.SourceWatch.return_value.__exit__.assert_called_once_with(None, None, None)
        display.return_value.startWorkers.assert_called_once_with()

    def test_no_auto_restart_and_default_reset(self):
        root, display = self.prepare_main()
        self.m.frameMain(['picture-frame.py', '--no-auto-restart', '--nopushover'])
        self.m.SourceWatch.assert_not_called()
        root.mainloop.assert_called_once_with()
        self.m.push_notifications.configure.assert_called_once_with(
            ['--no-auto-restart', '--nopushover'])
        # Manual restart remains available and a later invocation is enabled.
        self.m.frameMain(['picture-frame.py'])
        self.m.SourceWatch.assert_called_once()
        self.assertIs(self.m.SourceWatch.call_args.kwargs['on_change'],
                      display.return_value.restart)

    def test_default_argv(self):
        root, display = self.prepare_main()
        with patch.object(self.m.sys, 'argv', ['picture-frame.py', '--help']):
            with self.assertRaises(SystemExit):
                self.m.frameMain()
        self.m.push_notifications.configure.assert_called_once_with(['--help'])
        display.assert_not_called()
        self.m.Tk.assert_not_called()

    def test_startup_failure(self):
        root, display = self.prepare_main()
        display.side_effect = RuntimeError('startup failure')
        with self.assertRaises(SystemExit) as exc:
            self.m.frameMain(['picture-frame.py'])
        self.assertEqual(exc.exception.code, 1)
        root.mainloop.assert_not_called()

    def test_main_dispatch(self):
        m = self.m
        dispatch = self.mock(m, 'frameMain')
        server = self.mock(m.web_server, 'start_server').return_value
        m.START_WEBSERVER = False
        m.main(['frame'])
        dispatch.assert_called_once_with(['frame'])
        dispatch.reset_mock()
        m.START_WEBSERVER = True
        m.main(['frame'])
        dispatch.assert_called_once_with(['frame'], server)
        self.assertIs(m.frameSendToWebServer, server.stdin)

    def test_mainloop_failure_is_reported(self):
        root, display = self.prepare_main()
        error = RuntimeError('mainloop failure')
        root.mainloop.side_effect = error
        report = self.mock(self.m, 'logException')
        self.m.frameMain(['picture-frame.py'])
        report.assert_called_once_with(error)
        self.assertIs(self.m.SourceWatch.return_value.__exit__.call_args.args[1], error)

    def test_active_web_directory_passed_to_monitor(self):
        root, display = self.prepare_main()
        self.m.START_WEBSERVER = True
        self.m.WEB_DIR = '/deployment/web/'
        self.m.frameMain(['picture-frame.py'])
        self.assertEqual(self.m.SourceWatch.call_args.kwargs['web_dir'], self.m.WEB_DIR)

    def test_failure_after_display_creation_quits(self):
        root, display = self.prepare_main()
        error = RuntimeError('menu failure')
        self.m.Menu.side_effect = error
        report = self.mock(self.m, 'logException')
        with patch('builtins.print'):
            with self.assertRaises(SystemExit) as caught:
                self.m.frameMain(['picture-frame.py'])
        self.assertEqual(caught.exception.code, 1)
        report.assert_called_once_with(error)
        display.return_value.quit.assert_called_once_with()
        display.return_value.startWorkers.assert_not_called()
        root.mainloop.assert_not_called()

    def test_startup_failure_when_console_unavailable(self):
        root, display = self.prepare_main()
        startup_error = RuntimeError('menu failure')
        console_error = OSError('console unavailable')
        self.m.Menu.side_effect = startup_error
        report = self.mock(self.m, 'logException')
        with patch('builtins.print', side_effect=console_error):
            with self.assertRaises(SystemExit) as caught:
                self.m.frameMain(['picture-frame.py'])
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual([c.args for c in report.call_args_list],
                         [(startup_error,), (console_error,)])
        display.return_value.quit.assert_called_once_with()
        root.mainloop.assert_not_called()
