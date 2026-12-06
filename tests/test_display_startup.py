"""Headless startup tests; no workers, signals or hardware are started."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack
from unittest.mock import Mock, MagicMock, patch
from test_support import load_display
from pictureframe.configuration import ConfigurationError
from pictureframe import configuration, diagnostics, optional_hardware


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

    def test_invalid_recipients_precede_log_path_creation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings = {'LOG_FILE': str(root / 'missing' / 'frame.log'),
                        'TEXT_RECIPIENTS': 'invalid recipient JSON'}
            with patch.dict('os.environ', {'XDG_STATE_HOME': str(root)}):
                with self.assertRaises(SystemExit) as caught:
                    load_display(settings=settings)
            self.assertEqual(caught.exception.code,
                             'Invalid TEXT_RECIPIENTS or TEXT_DEFAULT_RECIPIENT')
            self.assertFalse((root / 'picture-frame').exists())

    def test_unsafe_fallback_log_failure_is_not_configuration_exit(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'picture-frame').write_text('unmanaged file')
            settings = {'LOG_FILE': str(root / 'missing' / 'frame.log')}
            with patch.dict('os.environ', {'XDG_STATE_HOME': str(root)}):
                with self.assertRaises(FileExistsError):
                    load_display(settings=settings)
            self.assertEqual((root / 'picture-frame').read_text(), 'unmanaged file')

    def test_hardware_discovery_precedes_configuration_and_sensor_follows(self):
        events = []
        sensor = Mock(valid=True)
        factory = Mock(side_effect=lambda filename: events.append(('sensor', filename)) or sensor)
        expected_path = str(Path(self.m.__file__).resolve().parent.parent / 'pi')
        original_load = configuration.load_frame_settings

        def discover(name, *attrs):
            self.assertEqual(sys.path[-1], expected_path)
            events.append(name)
            return (factory,) if name == 'lux_temp' else (None,) * len(attrs)

        def load(*args):
            events.append('configuration')
            return original_load(*args)

        with patch.object(optional_hardware, 'load_optional', side_effect=discover), \
                patch.object(configuration, 'load_frame_settings', side_effect=load):
            m = load_display()
            self.assertEqual(events, ['enviro_display', 'lux_temp', 'configuration', ('sensor', None)])
            self.assertIs(m.add_lux, optional_hardware.noop)
            self.assertIs(m.add_temp, optional_hardware.noop)
            self.assertIs(m.update_enviro_display, optional_hardware.noop)
            self.assertIs(m.LuxTemp, factory)
            self.assertIs(m.lux_temp, sensor)
            factory.reset_mock()
            events.clear()
            with self.assertRaises(SystemExit):
                load_display(config_error=ConfigurationError('invalid configuration'))
            self.assertEqual(events, ['enviro_display', 'lux_temp', 'configuration'])
            factory.assert_not_called()

    def test_constructor(self):
        m = self.m
        for name in ('PanedWindow', 'Frame', 'Canvas', 'Label'):
            self.mock(m, name, side_effect=lambda *a, **k: MagicMock(
                winfo_reqwidth=Mock(return_value=280)))
        self.mock(m.Image, 'open')
        self.mock(m.ImageTk, 'PhotoImage')
        self.mock(m.tkFont, 'nametofont')
        worker = self.mock(m.application_lifecycle, 'start_worker')
        self.mock(m.signal, 'signal')
        self.mock(m.Display, 'writeToWebServer')
        self.mock(m, 'picturesDB5')
        self.mock(m.Display, 'get_num_displayed', return_value=0)
        m.ICON_DIR = '/unused/'
        m.PAD_Y = 4
        m.INSIDE_TEMP_SIZE = 24
        locks = []
        for show, valid, width in [(True, True, 300), (True, False, None), (False, False, None)]:
            with self.subTest(show=show, valid=valid, width=width):
                m.SHOW_TIME, m.INFO_PANE_WIDTH = show, width
                m.ALLOW_COLLAGE = show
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
                self.assertIs(d.allowCollage, show)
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
                self.assertEqual(d.dateTimeFrameWidth, max(width or 200, 280))
                self.assertEqual(hasattr(d, 'insideTempLabel'), valid)
                root.title.assert_called_once_with('Picture Frame')
                self.assertEqual(d.screen.add.call_count, 2)
                d.screen.add.assert_any_call(d.editFrame, stretch="always")
                d.screen.add.assert_called_with(d.dateTimeFrame, stretch="never",
                    width=d.dateTimeFrameWidth, minsize=d.dateTimeFrameWidth, hide=not show)

    def prepare_main(self):
        m = self.m
        self.mock(m.push_notifications, 'configure')
        self.mock(m.push_notifications, 'push_message')
        self.mock(m.os, 'nice', return_value=0)
        self.mock(m.application_lifecycle.subprocess, 'run')
        self.stack.enter_context(patch.dict(m.os.environ))
        self.mock(m.signal, 'signal')
        self.mock(m, 'UnbufferedLogger')
        self.mock(m, 'picturesDB5')
        self.mock(m, 'Menu')
        self.mock(m, 'SourceWatch', new_callable=MagicMock)
        self.mock(m.gui_menus, 'populate_and_bind')
        self.mock(m.application_lifecycle, 'show_fullscreen')
        root = self.root()
        self.mock(m, 'Tk', return_value=root)
        display = self.mock(m, 'Display')
        return root, display

    def test_help(self):
        _, display = self.prepare_main()
        with self.assertRaises(SystemExit) as exc:
            self.m.frameMain(['picture-frame.py', '--help'])
        self.assertIsNone(exc.exception.code)
        display.assert_not_called()
        self.m.Tk.assert_not_called()
        self.m.UnbufferedLogger.assert_not_called()
        self.m.push_notifications.configure.assert_not_called()
        self.m.push_notifications.push_message.assert_not_called()
        self.m.os.nice.assert_not_called()

    def test_help_after_other_argument(self):
        _, display = self.prepare_main()
        with self.assertRaises(SystemExit) as exc:
            self.m.frameMain(['picture-frame.py', '--nopushover', 'help'])
        self.assertIsNone(exc.exception.code)
        display.assert_not_called()
        self.m.Tk.assert_not_called()
        self.m.UnbufferedLogger.assert_not_called()
        self.m.push_notifications.configure.assert_not_called()
        self.m.push_notifications.push_message.assert_not_called()
        self.m.os.nice.assert_not_called()

    def test_startup(self):
        root, display = self.prepare_main()
        server = Mock(pid=123)
        order = Mock()
        order.attach_mock(root.withdraw, 'withdraw')
        order.attach_mock(display, 'display')
        order.attach_mock(self.m.gui_menus.populate_and_bind, 'menus')
        order.attach_mock(self.m.application_lifecycle.show_fullscreen, 'fullscreen')
        order.attach_mock(root.mainloop, 'mainloop')
        self.m.frameMain(['picture-frame.py', '--nopushover'], server)
        display.assert_called_once_with(root, 805, 1600 / 3, 1188, 788,
                                        animate=True, webServerProcess=server)
        root.winfo_screenheight.assert_called_once_with()
        root.winfo_screenwidth.assert_called_once_with()
        self.assertIs(display.call_args.kwargs['webServerProcess'], server)
        self.m.application_lifecycle.subprocess.run.assert_called_once_with(
            ('/usr/bin/sudo', '-n', '/usr/bin/renice', '-n', '-10', '123'),
            stdin=self.m.application_lifecycle.subprocess.DEVNULL, stderr=self.m.application_lifecycle.subprocess.DEVNULL, check=False)
        self.m.push_notifications.configure.assert_called_once_with(['--nopushover'])
        self.assertEqual([c[0] for c in order.mock_calls if c[0] in (
            'withdraw', 'display', 'menus', 'fullscreen', 'mainloop')],
            ['withdraw', 'display', 'menus', 'fullscreen', 'mainloop'])
        root.withdraw.assert_called_once_with()
        root.attributes.assert_not_called()
        self.m.application_lifecycle.show_fullscreen.assert_called_once_with(
            display.return_value, self.m.logger, self.m.logException)
        root.after.assert_called_once_with(1500, display.return_value.poll)
        root.mainloop.assert_called_once()
        self.m.SourceWatch.assert_called_once_with(
            root, str(Path(self.m.__file__).resolve().parent), self.m.logger,
            web_dir=None, on_change=display.return_value.restart)
        self.m.SourceWatch.return_value.__enter__.assert_called_once_with()
        self.m.SourceWatch.return_value.__exit__.assert_called_once_with(None, None, None)
        display.return_value.startWorkers.assert_called_once_with()

    def test_startup_environment_and_priority_order(self):
        root, display = self.prepare_main()
        m = self.m
        m.settings = {'z_test': 23, 'a_test': 'first'}
        config_log = self.mock(diagnostics, 'log_config_value')
        order = Mock()
        order.attach_mock(m.push_notifications.configure, 'configure')
        order.attach_mock(m.UnbufferedLogger, 'logger')
        order.attach_mock(m.push_notifications.push_message, 'notify')
        order.attach_mock(config_log, 'config')
        order.attach_mock(m.os.nice, 'nice')
        order.attach_mock(m.application_lifecycle.subprocess.run, 'renice')
        order.attach_mock(m.Tk, 'tk')
        order.attach_mock(display.return_value.startWorkers, 'workers')
        order.attach_mock(root.after, 'after')
        order.attach_mock(m.SourceWatch, 'watch')
        m.frameMain(['frame'], Mock(pid=321))
        self.assertEqual([c[0] for c in order.mock_calls], [
            'configure', 'logger', 'logger().info', 'notify', 'config', 'config',
            'logger().info', 'nice', 'nice', 'logger().info', 'logger().info',
            'renice', 'tk', 'workers', 'after',
            'watch', 'watch().__enter__', 'watch().__exit__'])
        self.assertEqual([c.args[2:] for c in config_log.call_args_list],
                         [('a_test', 'first'), ('z_test', 23)])
        self.assertEqual(m.os.environ['A_TEST'], 'first')
        self.assertEqual(m.os.environ['Z_TEST'], '23')
        self.assertEqual([c.args for c in m.os.nice.call_args_list], [(10,), (0,)])

    def test_startup_publication_failure_stops_before_priority_and_gui(self):
        root, display = self.prepare_main()
        m = self.m
        m.settings = {'z_test': 'last', 'b_test': 'second', 'a_test': 'first'}
        error = RuntimeError('configuration diagnostic failure')
        config_log = self.mock(diagnostics, 'log_config_value', side_effect=[None, error])
        report = self.mock(m, 'logException')
        with patch.dict(m.os.environ, {}, clear=True), patch('builtins.print'):
            with self.assertRaises(SystemExit) as caught:
                m.frameMain(['frame'])
            self.assertEqual(caught.exception.code, 1)
            self.assertEqual(m.os.environ['A_TEST'], 'first')
            self.assertNotIn('B_TEST', m.os.environ)
            self.assertNotIn('Z_TEST', m.os.environ)
        self.assertEqual([c.args[2:] for c in config_log.call_args_list],
                         [('a_test', 'first'), ('b_test', 'second')])
        report.assert_called_once_with(error)
        m.os.nice.assert_not_called()
        m.Tk.assert_not_called()
        display.assert_not_called()
        root.mainloop.assert_not_called()

    def test_startup_priority_failure_stops_before_gui(self):
        root, display = self.prepare_main()
        m = self.m
        m.settings = {'a_test': 'first'}
        error = OSError('nice unavailable')
        m.os.nice.side_effect = error
        report = self.mock(m, 'logException')
        with patch('builtins.print'):
            with self.assertRaises(SystemExit) as caught:
                m.frameMain(['frame'], Mock(pid=321))
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(m.os.environ['A_TEST'], 'first')
        report.assert_called_once_with(error)
        m.os.nice.assert_called_once_with(10)
        m.application_lifecycle.subprocess.run.assert_not_called()
        m.Tk.assert_not_called()
        display.assert_not_called()
        root.mainloop.assert_not_called()

    def test_monitor_initialization_failure_preserves_loop_error_boundary(self):
        root, display = self.prepare_main()
        error = RuntimeError('monitor unavailable')
        self.m.SourceWatch.side_effect = error
        report = self.mock(self.m, 'logException')
        self.assertIsNone(self.m.frameMain(['frame']))
        report.assert_called_once_with(error)
        display.return_value.startWorkers.assert_called_once_with()
        root.after.assert_called_once_with(1500, display.return_value.poll)
        root.mainloop.assert_not_called()
        display.return_value.quit.assert_not_called()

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
        _, display = self.prepare_main()
        with patch.object(self.m.sys, 'argv', ['picture-frame.py', '--nopushover']):
            self.m.frameMain()
        self.m.push_notifications.configure.assert_called_once_with(['--nopushover'])
        display.assert_called_once()
        self.m.Tk.assert_called_once()

    def test_startup_failure(self):
        root, display = self.prepare_main()
        display.side_effect = RuntimeError('startup failure')
        with self.assertRaises(SystemExit) as exc:
            self.m.frameMain(['picture-frame.py'])
        self.assertEqual(exc.exception.code, 1)
        root.mainloop.assert_not_called()

    def test_pre_display_failures_release_unclaimed_resources(self):
        root, display = self.prepare_main()
        m = self.m
        server = Mock(pid=123)
        terminate = self.mock(m.application_lifecycle, 'terminate_server')
        report = self.mock(m, 'logException')
        error = RuntimeError('startup failure')
        for target in (m.push_notifications.configure, m.UnbufferedLogger):
            with self.subTest(target=target):
                target.side_effect = error
                with self.assertRaises(RuntimeError) as caught:
                    m.frameMain(['frame'], server)
                self.assertIs(caught.exception, error)
                terminate.assert_called_once_with(server)
                root.destroy.assert_not_called()
                target.side_effect = None
                terminate.reset_mock()
        m.settings = {'a_test': 'first'}
        config_log = self.mock(diagnostics, 'log_config_value')
        for target, has_root in ((m.push_notifications.push_message, False),
                                 (config_log, False), (m.os.nice, False),
                                 (m.Tk, False), (root.withdraw, True), (display, True)):
            with self.subTest(target=target):
                target.side_effect = error
                with patch('builtins.print'), self.assertRaises(SystemExit) as caught:
                    m.frameMain(['frame'], server)
                self.assertEqual(caught.exception.code, 1)
                terminate.assert_called_once_with(server)
                report.assert_called_once_with(error)
                self.assertEqual(root.destroy.call_count, int(has_root))
                target.side_effect = None
                terminate.reset_mock()
                report.reset_mock()
                root.destroy.reset_mock()
        root.mainloop.assert_not_called()
        display.return_value.quit.assert_not_called()

    def test_startup_cleanup_preserves_error_when_cleanup_and_reporting_fail(self):
        root, display = self.prepare_main()
        m = self.m
        server = Mock(pid=123)
        failure = KeyboardInterrupt('constructor interrupted')
        display.side_effect = failure
        root.destroy.side_effect = RuntimeError('Tk cleanup failed')
        terminate = self.mock(m.application_lifecycle, 'terminate_server',
                              side_effect=OSError('process cleanup failed'))
        report = self.mock(m, 'logException', side_effect=RuntimeError('logger failed'))
        with self.assertRaises(KeyboardInterrupt) as caught:
            m.frameMain(['frame'], server)
        self.assertIs(caught.exception, failure)
        root.destroy.assert_called_once_with()
        terminate.assert_called_once_with(server)
        self.assertEqual([str(call.args[0]) for call in report.call_args_list],
                         ['Tk cleanup failed', 'process cleanup failed'])
        for call in report.call_args_list:
            self.assertEqual(call.kwargs, dict(additional='Startup resource cleanup failed',
                                               pushOver=False))

    def test_successful_handoff_does_not_duplicate_display_cleanup(self):
        root, display = self.prepare_main()
        m = self.m
        server = Mock(pid=123)
        terminate = self.mock(m.application_lifecycle, 'terminate_server')
        m.frameMain(['frame'], server)
        terminate.assert_not_called()
        root.destroy.assert_not_called()
        m.Menu.side_effect = RuntimeError('menu failure')
        with patch('builtins.print'), self.assertRaises(SystemExit):
            m.frameMain(['frame'], server)
        display.return_value.quit.assert_called_once_with()
        terminate.assert_not_called()
        root.destroy.assert_not_called()

    def test_real_node_cleanup_before_display_handoff(self):
        root, display = self.prepare_main()
        m = self.m
        m.START_WEBSERVER = True
        self.mock(m.web_server, 'prepare_deployment')
        self.mock(m.web_server, 'configure_access')
        with TemporaryDirectory() as directory:
            Path(directory, 'frameweb.js').write_text('setInterval(() => {}, 1000);')
            m.WEB_DIR = directory
            for target in (m.UnbufferedLogger, display):
                with self.subTest(target=target), patch.dict(m.os.environ, {
                        key: '' for key in m.web_server.ACCESS_OPTIONS}):
                    process = m.web_server.start_server(directory)
                    try:
                        self.assertIsNone(process.poll())
                        target.side_effect = RuntimeError('startup failure')
                        with (patch.object(m.web_server, 'start_server', return_value=process),
                              patch('builtins.print'),
                              self.assertRaises(RuntimeError if target is m.UnbufferedLogger else SystemExit)):
                            m.main(['frame'])
                        self.assertIsNotNone(process.returncode)
                        self.assertTrue(all(s.closed for s in (process.stdin, process.stdout, process.stderr)))
                    finally:
                        target.side_effect = None
                        m.application_lifecycle.terminate_server(process)
        root.mainloop.assert_not_called()
        root.destroy.assert_called_once_with()

    def test_main_dispatch(self):
        m = self.m
        dispatch = self.mock(m, 'frameMain')
        start = self.mock(m.web_server, 'start_server')
        server = start.return_value
        deploy = self.mock(m.web_server, 'prepare_deployment')
        order = Mock()
        order.attach_mock(deploy, 'deploy')
        order.attach_mock(start, 'start')
        order.attach_mock(dispatch, 'frame')
        m.START_WEBSERVER = False
        m.main(['frame'])
        dispatch.assert_called_once_with(['frame'])
        dispatch.reset_mock()
        m.START_WEBSERVER = True
        m.main(['frame'])
        dispatch.assert_called_once_with(['frame'], server)
        self.assertNotIn("frameSendToWebServer", vars(m))
        self.assertEqual([call[0] for call in order.mock_calls],
                         ['deploy', 'frame', 'deploy', 'start', 'frame'])
        deploy.assert_called_with(m.WEB_DIR, [])

    def test_main_deployment_failure_prevents_startup_even_if_directory_missing(self):
        m = self.m
        m.START_WEBSERVER = False
        dispatch = self.mock(m, 'frameMain')
        start = self.mock(m.web_server, 'start_server')
        deploy = self.mock(m.web_server, 'prepare_deployment', side_effect=SystemExit('failure'))
        with self.assertRaisesRegex(SystemExit, 'failure'):
            m.main(['frame', '--nopushover'])
        deploy.assert_called_once_with(m.WEB_DIR, ['--nopushover'])
        start.assert_not_called()
        dispatch.assert_not_called()

    def test_main_help_skips_deployment_and_node(self):
        m = self.m
        m.START_WEBSERVER = True
        deploy = self.mock(m.web_server, 'prepare_deployment')
        start = self.mock(m.web_server, 'start_server')
        dispatch = self.mock(m, 'frameMain')
        with patch.object(m.sys, 'argv', ['frame', '--help']):
            m.main()
        deploy.assert_not_called()
        start.assert_not_called()
        dispatch.assert_called_once_with(['frame', '--help'])

    def test_main_forwards_bypass(self):
        m = self.m
        deploy = self.mock(m.web_server, 'prepare_deployment')
        self.mock(m, 'frameMain')
        m.main(['frame', '--no-deploy', '--nopushover'])
        deploy.assert_called_once_with(m.WEB_DIR, ['--no-deploy', '--nopushover'])
        m.frameMain.assert_called_once_with(['frame', '--no-deploy', '--nopushover'])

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
