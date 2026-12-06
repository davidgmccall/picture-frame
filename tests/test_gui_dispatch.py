"""Exercise worker-to-GUI dispatch without a Tk window."""
import threading
import unittest
from queue import SimpleQueue
from unittest.mock import Mock, patch
from test_support import load_display


class GuiDispatchTests(unittest.TestCase):
    def setUp(self):
        self.m = load_display()
        self.d = self.m.Display.__new__(self.m.Display)
        self.d.webServerProcess = None
        self.d.guiRequests = SimpleQueue()
        self.d.threadQuit = False

    def worker(self, callback):
        thread = threading.Thread(target=callback, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        return thread

    def test_drain_limits_batch_and_preserves_fifo(self):
        d = self.d
        seen = []
        for i in range(40):
            d.guiRequests.put(lambda i=i: seen.append(i))
        d._drainGuiRequests()
        self.assertEqual(seen, list(range(32)))
        d._drainGuiRequests()
        self.assertEqual(seen, list(range(40)))
        self.assertTrue(d.guiRequests.empty())

    def test_drain_stops_when_callback_requests_shutdown(self):
        d = self.d
        pending = Mock()
        d.guiRequests.put(lambda: setattr(d, 'threadQuit', True))
        d.guiRequests.put(pending)
        d._drainGuiRequests()
        pending.assert_not_called()
        self.assertFalse(d.guiRequests.empty())

    def test_web_reboot_runs_on_main_thread(self):
        d, m = self.d, self.m
        d.webServerProcessRestartCount = 4
        m.START_WEBSERVER = True
        callers = []
        d.reboot = lambda: callers.append(threading.current_thread())
        with patch.object(m.web_server, 'server_healthy', return_value=False), patch.object(m.push_notifications, 'push_message'):
            thread = self.worker(d.checkWebServerFunc)
            thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(callers, [])
        d._drainGuiRequests()
        self.assertEqual(callers, [threading.main_thread()])

    def test_group_reset_before_worker_retries(self):
        d, m = self.d, self.m
        callers, results = [], []
        d._resetPeopleGroup = lambda: callers.append(threading.current_thread())
        m.picturesDB5 = Mock()
        m.picturesDB5.choose_older_than.side_effect = [(None, ''), ('row', 'section')]
        queued = threading.Event()
        original = d.guiRequests
        d.guiRequests = Mock(wraps=original)
        def put(callback):
            original.put(callback)
            queued.set()
        d.guiRequests.put.side_effect = put
        thread = self.worker(lambda: results.append(d._selectRegularImage('cutoff')))
        self.assertTrue(queued.wait(1))
        self.assertEqual(m.picturesDB5.choose_older_than.call_count, 1)
        d._drainGuiRequests()
        thread.join(1)
        self.assertEqual(callers, [threading.main_thread()])
        self.assertEqual(results, [('row', 'section')])

    def test_shutdown_releases_waiting_worker(self):
        d = self.d
        results = []
        callback = Mock()
        d.threadQuit = True
        thread = self.worker(lambda: results.append(d._dispatchGui(callback, wait=True)))
        thread.join(1)
        d._drainGuiRequests()
        self.assertEqual(results, [False])
        callback.assert_not_called()
        self.assertTrue(d.guiRequests.empty())

    def test_shutdown_rejects_main_thread_and_async_dispatch(self):
        d = self.d
        d.threadQuit = True
        callback = Mock()
        self.assertFalse(d._dispatchGui(callback))
        results = []
        thread = self.worker(lambda: results.append(d._dispatchGui(callback)))
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [False])
        self.assertTrue(d.guiRequests.empty())
        callback.assert_not_called()

    def test_callback_errors(self):
        d, m = self.d, self.m
        error = ValueError('GUI error')
        callback = Mock(side_effect=error)
        thread = self.worker(lambda: d._dispatchGui(callback))
        thread.join(1)
        d._drainGuiRequests()
        m.logException.assert_called_once_with(error)

    def test_waiting_worker_survives_timeout_before_gui_dispatch(self):
        d = self.d
        results = []
        callback = Mock()
        # Observe a real timeout without relying on a scheduling sleep.
        event = threading.Event()
        timed_out = threading.Event()
        original_wait = event.wait
        def wait(timeout):
            result = original_wait(timeout)
            if not result:
                timed_out.set()
            return result
        event.wait = wait
        # Construct the thread before patching Event (Thread uses it internally).
        thread = threading.Thread(target=lambda: results.append(d._dispatchGui(callback, wait=True)), daemon=True)
        with patch.object(threading, 'Event', return_value=event):
            thread.start()
            try:
                self.assertTrue(timed_out.wait(2))
                self.assertTrue(thread.is_alive())
                callback.assert_not_called()
                d._drainGuiRequests()
                thread.join(2)
            finally:
                d.threadQuit = True
                thread.join(2)
        self.assertEqual(results, [True])
        callback.assert_called_once_with()

    def test_shutdown_after_request_is_queued(self):
        d = self.d
        callback = Mock()
        results = []
        queued = threading.Event()
        original = d.guiRequests
        d.guiRequests = Mock(wraps=original)
        def put(request):
            original.put(request)
            queued.set()
        d.guiRequests.put.side_effect = put
        thread = self.worker(lambda: results.append(d._dispatchGui(callback, wait=True)))
        try:
            self.assertTrue(queued.wait(1))
        finally:
            d.threadQuit = True
            thread.join(2)
        self.assertFalse(thread.is_alive())
        d._drainGuiRequests()
        self.assertEqual(results, [False])
        callback.assert_not_called()
