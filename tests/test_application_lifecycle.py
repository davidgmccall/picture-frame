import unittest
import threading
import subprocess
import sys
from tkinter import TclError
from types import MethodType, SimpleNamespace
from PIL import Image
from unittest.mock import Mock, call, patch
from pictureframe import application_lifecycle as lifecycle, image_transitions
from test_frame_navigation import load_functions


class LifecycleTests(unittest.TestCase):
    def test_worker(self):
        with patch('pictureframe.application_lifecycle.threading.Thread') as thread:
            target = Mock()
            self.assertIs(lifecycle.start_worker('worker', target), thread.return_value)
            thread.assert_called_once_with(name='worker', target=target, daemon=True)
            thread.return_value.start.assert_called_once_with()

    def test_stop_workers(self):
        display, db = Mock(), Mock()
        lifecycle.stop_workers(display, db)
        self.assertTrue(display.threadQuit)
        self.assertTrue(db.THREAD_QUIT)
        display.imageThreadEvent.set.assert_called_once_with()

    def test_stop_wakes_waiting_worker(self):
        display = SimpleNamespace(threadQuit=False, imageThreadEvent=threading.Event(), workerStopEvent=threading.Event())
        database = SimpleNamespace(THREAD_QUIT=False)
        ready = threading.Event()
        stopped = threading.Event()

        def worker():
            ready.set()
            if display.imageThreadEvent.wait(2) and display.threadQuit and database.THREAD_QUIT:
                stopped.set()

        thread = lifecycle.start_worker('shutdown-test', worker)
        try:
            self.assertTrue(ready.wait(2))
            lifecycle.stop_workers(display, database)
            self.assertTrue(stopped.wait(2))
        finally:
            lifecycle.stop_workers(display, database)
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertFalse(hasattr(database, 'threadQuit'))

    def test_cancel_poll(self):
        display = Mock(job='job1')
        lifecycle.cancel_poll(display)
        lifecycle.cancel_poll(display)
        display.root.after_cancel.assert_called_once_with('job1')
        self.assertIsNone(display.job)

    def test_terminate(self):
        process = Mock()
        process.poll.return_value = None
        lifecycle.terminate_server(process)
        process.poll.return_value = 0
        lifecycle.terminate_server(process)
        lifecycle.terminate_server(None)
        process.terminate.assert_called_once_with()

    def test_cleanup_despite_notification_failure(self):
        display = Mock(threadQuit=False, job='job1', varLock=threading.RLock())
        display.webServerProcess.poll.return_value = None
        notifications = Mock()
        notifications.push_message.side_effect = RuntimeError('offline')
        report = Mock()
        functions = load_functions('picture-frame.py', {'_stop_display', '_releaseDisplayResources'}, dict(
            application_lifecycle=lifecycle, image_transitions=image_transitions, picturesDB5=Mock(), push_notifications=notifications,
            START_WEBSERVER=True, logException=report), 'Display')
        display._releaseDisplayResources = MethodType(functions['_releaseDisplayResources'], display)
        stop = functions['_stop_display']
        with Image.new('RGBA', (20, 20), (1, 2, 3, 255)) as source:
            prepared = image_transitions._prepared_source(display, source, (100, 80))
            self.assertTrue(stop(display, 'quit'))
            self.assertNotIn('_transition_prepared', vars(display))
            with self.assertRaises(ValueError):
                prepared.getpixel((0, 0))
            self.assertEqual(source.getpixel((0, 0)), (1, 2, 3, 255))
        self.assertFalse(stop(display, 'quit'))
        display.root.quit.assert_called_once_with()
        display.webServerProcess.terminate.assert_called_once_with()
        report.assert_called_once()

    def test_shutdown_cleanup_order_despite_errors(self):
        display = Mock(threadQuit=False, varLock=threading.RLock())
        calls = Mock()
        calls.attach_mock(display.root.quit, 'quit')
        display.writeToWebServer = calls.write
        calls.cancel_poll.side_effect = RuntimeError('GUI unavailable')
        calls.push_message.side_effect = RuntimeError('offline')
        report = Mock()
        functions = load_functions('picture-frame.py', {'_stop_display', '_releaseDisplayResources'}, dict(
            application_lifecycle=calls, image_transitions=image_transitions, picturesDB5=calls,
            push_notifications=calls, START_WEBSERVER=True,
            logException=report), 'Display')
        display._releaseDisplayResources = MethodType(functions['_releaseDisplayResources'], display)
        stop = functions['_stop_display']
        self.assertTrue(stop(display, 'quit', command=('/fake',)))
        self.assertEqual([c[0] for c in calls.mock_calls], [
            'run_power_command', 'stop_workers', 'cancel_poll', 'quit', 'join_workers',
            'join_import_workers', 'write', 'terminate_server',
            'push_message', 'run_power_command'])
        self.assertEqual(report.call_count, 2)

    def test_power_command_failures_and_noninteractive_arguments(self):
        target = ('/sbin/shutdown', '--no-wall', 'now')
        report = Mock()
        with patch.object(lifecycle.subprocess, 'run') as run:
            self.assertTrue(lifecycle.run_power_command(target, report, authorize=True))
            self.assertTrue(lifecycle.run_power_command(target, report))
            options = dict(check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=10)
            self.assertEqual(run.call_args_list, [
                call(('/usr/bin/sudo', '-n', '-l', *target), **options),
                call(('/usr/bin/sudo', '-n', *target), **options)])
            report.assert_not_called()
            for error, detail in (
                    (subprocess.CalledProcessError(1, target, stderr=b'sudo: a password is required\n'),
                     'sudo: a password is required'),
                    (subprocess.TimeoutExpired(target, 10, stderr=b'partial failure'), 'partial failure'),
                    (FileNotFoundError('sudo missing'), 'sudo missing'),
                    (subprocess.CalledProcessError(1, target), 'returned non-zero exit status 1')):
                run.side_effect = error
                self.assertFalse(lifecycle.run_power_command(target, report, authorize=True))
                self.assertIn(detail, report.call_args.kwargs['additional'])
                self.assertIn('authorization check', report.call_args.kwargs['additional'])
            run.side_effect = subprocess.CalledProcessError(1, target, stderr=b'shutdown rejected')
            self.assertFalse(lifecycle.run_power_command(target, report))
            self.assertEqual(report.call_args.kwargs['additional'], 'Power command execution failed: shutdown rejected')

    def test_denied_power_authorization_preserves_display(self):
        target = ('/sbin/reboot', '--no-wall', 'now')
        display = Mock(threadQuit=False, varLock=threading.RLock())
        calls = Mock()
        report = Mock()
        functions = load_functions('picture-frame.py', {'_stop_display', '_releaseDisplayResources'}, dict(
            application_lifecycle=calls, image_transitions=image_transitions, picturesDB5=calls,
            push_notifications=calls, START_WEBSERVER=True,
            logException=report), 'Display')
        display._releaseDisplayResources = MethodType(functions['_releaseDisplayResources'], display)
        stop = functions['_stop_display']
        calls.run_power_command.return_value = False
        self.assertFalse(stop(display, 'reboot', command=target))
        self.assertEqual(calls.mock_calls, [call.run_power_command(target, report, authorize=True)])
        self.assertFalse(display.threadQuit)
        display.root.quit.assert_not_called()
        calls.reset_mock()
        display.threadQuit = True
        self.assertFalse(stop(display, 'reboot', command=target))
        self.assertEqual(calls.mock_calls, [])

    def test_power_execution_failure_after_cleanup(self):
        target = ('/sbin/shutdown', '--no-wall', 'now')
        display = Mock(threadQuit=False, varLock=threading.RLock())
        calls = Mock()
        calls.attach_mock(display.root.quit, 'quit')
        display.writeToWebServer = calls.write
        calls.run_power_command.side_effect = [True, False]
        report = Mock()
        functions = load_functions('picture-frame.py', {'_stop_display', '_releaseDisplayResources'}, dict(
            application_lifecycle=calls, image_transitions=image_transitions, picturesDB5=calls,
            push_notifications=calls, START_WEBSERVER=True,
            logException=report), 'Display')
        display._releaseDisplayResources = MethodType(functions['_releaseDisplayResources'], display)
        stop = functions['_stop_display']
        self.assertFalse(stop(display, 'shutdown', command=target))
        self.assertEqual(calls.mock_calls[0], call.run_power_command(target, report, authorize=True))
        self.assertEqual(calls.mock_calls[-1], call.run_power_command(target, report))
        display.root.quit.assert_called_once_with()

    def test_join_workers_bounded_and_cooperative(self):
        release = threading.Event()
        display = SimpleNamespace(imageThread=lifecycle.start_worker('blocked', release.wait),
                                  exportThread=threading.current_thread(), webCheckThread=None)
        try:
            self.assertFalse(lifecycle.join_workers(display, timeout=0))
            self.assertTrue(display.imageThread.is_alive())
            release.set()
            self.assertTrue(lifecycle.join_workers(display, timeout=1))
            self.assertFalse(display.imageThread.is_alive())
        finally:
            release.set()
            display.imageThread.join(1)

    def test_real_server_cleanup(self):
        process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            lifecycle.terminate_server(process)
            self.assertIsNotNone(process.returncode)
            self.assertTrue(all(s.closed for s in (process.stdin, process.stdout, process.stderr)))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    def test_terminate_escalation(self):
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired('node', .25), 0]
        process.stdin.close.side_effect = BrokenPipeError
        lifecycle.terminate_server(process)
        process.kill.assert_called_once_with()
        self.assertEqual(process.wait.call_count, 2)
        process.stderr.close.assert_called_once_with()


class FullscreenTests(unittest.TestCase):
    def setUp(self):
        self.root = Mock()
        self.root.winfo_ismapped.return_value = True
        self.root.attributes.return_value = True
        self.display = SimpleNamespace(root=self.root, threadQuit=False)
        self.logger, self.report = Mock(), Mock()

    def start(self):
        lifecycle.show_fullscreen(self.display, self.logger, self.report)
        self.assertEqual(self.root.mock_calls[:4], [
            call.attributes("-topmost", True), call.attributes("-fullscreen", True),
            call.deiconify(), call.after(250, self.root.after.call_args.args[1])])

    def verify(self):
        self.root.after.call_args.args[1]()

    def test_fullscreen_confirmed(self):
        self.start()
        self.verify()
        self.assertEqual(self.root.after.call_count, 1)
        self.logger.warning.assert_not_called()
        self.report.assert_not_called()

    def test_delayed_mapping_and_retry(self):
        self.start()
        self.root.winfo_ismapped.return_value = False
        self.verify()
        self.root.attributes.assert_called_with("-fullscreen", True)
        self.assertEqual(self.root.after.call_args.args[0], 750)
        self.root.winfo_ismapped.return_value = True
        self.root.attributes.return_value = True
        self.verify()
        self.assertEqual(self.root.after.call_count, 2)
        self.logger.warning.assert_not_called()

    def test_refusal_is_bounded(self):
        self.start()
        self.root.attributes.return_value = False
        self.verify()
        self.verify()
        self.assertEqual(self.root.after.call_args.args[0], 1500)
        self.verify()
        self.assertEqual(self.root.after.call_count, 3)
        self.logger.warning.assert_called_once_with(
            "Fullscreen not confirmed by window manager; geometry=%s",
            self.root.geometry.return_value)
        self.assertEqual(self.root.attributes.call_args_list.count(
            call("-fullscreen", True)), 3)

    def test_shutdown_before_verification(self):
        self.start()
        self.display.threadQuit = True
        self.verify()
        self.root.winfo_ismapped.assert_not_called()
        self.assertEqual(self.root.after.call_count, 1)

    def test_window_manager_error(self):
        self.start()
        error = TclError("window unavailable")
        self.root.attributes.side_effect = error
        self.verify()
        self.report.assert_called_once_with(error,
            additional="Fullscreen startup verification failed")
        self.assertEqual(self.root.after.call_count, 1)
