import unittest
import threading
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
from pictureframe import application_lifecycle as lifecycle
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
        stop = load_functions('picture-frame.py', {'_stop_display'}, dict(
            application_lifecycle=lifecycle, picturesDB5=Mock(), push_notifications=notifications,
            START_WEBSERVER=True, writeToWebServer=Mock(), logException=report), 'Display')['_stop_display']
        self.assertTrue(stop(display, 'quit'))
        self.assertFalse(stop(display, 'quit'))
        display.root.quit.assert_called_once_with()
        display.webServerProcess.terminate.assert_called_once_with()
        report.assert_called_once()

    def test_shutdown_cleanup_order_despite_errors(self):
        display = Mock(threadQuit=False, varLock=threading.RLock())
        calls = Mock()
        calls.attach_mock(display.root.quit, 'quit')
        calls.cancel_poll.side_effect = RuntimeError('GUI unavailable')
        calls.push_message.side_effect = RuntimeError('offline')
        report = Mock()
        stop = load_functions('picture-frame.py', {'_stop_display'}, dict(
            application_lifecycle=calls, picturesDB5=calls,
            push_notifications=calls, START_WEBSERVER=True,
            writeToWebServer=calls.write, logException=report,
            subprocess=SimpleNamespace(run=calls.run)), 'Display')['_stop_display']
        self.assertTrue(stop(display, 'quit', command=('/fake',)))
        self.assertEqual([c[0] for c in calls.mock_calls], [
            'stop_workers', 'cancel_poll', 'quit', 'join_workers',
            'join_import_workers', 'write', 'terminate_server',
            'push_message', 'run'])
        self.assertEqual(report.call_count, 2)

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
