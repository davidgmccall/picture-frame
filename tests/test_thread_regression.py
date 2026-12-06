"""Headless regression tests using real threads and explicit event handshakes."""
import threading
import unittest
from queue import Queue, SimpleQueue
from unittest.mock import Mock, patch

from pictureframe import application_lifecycle as lifecycle
from test_support import load_display


class ThreadRegressionTests(unittest.TestCase):
    def setUp(self):
        self.m = load_display()
        self.d = self.m.Display.__new__(self.m.Display)
        self.d.webServerProcess = None
        self.d.threadQuit = False
        self.d.varLock = threading.RLock()
        self.d.imageThreadEvent = threading.Event()
        self.d.workerStopEvent = threading.Event()
        self.d.guiRequests = SimpleQueue()
        self.db = Mock()

    def start(self, target):
        errors = Queue()
        def run():
            try:
                target()
            except BaseException as exc:
                errors.put(exc)
        thread = lifecycle.start_worker('regression', run)
        def cleanup():
            lifecycle.stop_workers(self.d, self.db)
            thread.join(2)
            self.assertFalse(thread.is_alive())
            if not errors.empty():
                raise errors.get_nowait()
        self.addCleanup(cleanup)
        return thread

    def test_shutdown_during_real_selection(self):
        entered, release = threading.Event(), threading.Event()
        d = self.d
        d._anniversaryCollageActive = lambda: False
        d.setNextImageData = Mock()
        def select(_):
            entered.set()
            if not release.wait(2):
                raise TimeoutError('selection release')
            return {'id': 1}, 'regular'
        d._selectRegularImage = select
        with patch.object(self.m.secrets, 'randbelow', return_value=99):
            thread = self.start(d.determineNextImage)
            try:
                d.imageThreadEvent.set()
                self.assertTrue(entered.wait(2))
                with d.varLock:
                    lifecycle.stop_workers(d, self.db)
            finally:
                release.set()
            thread.join(2)
            self.assertFalse(thread.is_alive())
        d.setNextImageData.assert_not_called()
        self.assertTrue(d.imageThreadEvent.is_set())

    def test_shutdown_after_gui_request_is_queued(self):
        d = self.d
        queued = threading.Event()
        original = d.guiRequests
        d.guiRequests = Mock(wraps=original)
        def put(callback):
            original.put(callback)
            queued.set()
        d.guiRequests.put.side_effect = put
        callback = Mock()
        results = Queue()
        thread = self.start(lambda: results.put(d._dispatchGui(callback, wait=True)))
        self.assertTrue(queued.wait(2))
        lifecycle.stop_workers(d, self.db)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertIs(results.get_nowait(), False)
        d._drainGuiRequests()
        callback.assert_not_called()

    def test_synchronous_gui_error_returns_to_worker(self):
        d = self.d
        queued = threading.Event()
        original = d.guiRequests
        d.guiRequests = Mock(wraps=original)
        def put(callback):
            original.put(callback)
            queued.set()
        d.guiRequests.put.side_effect = put
        error = ValueError('callback failed')
        results = Queue()
        def worker():
            try:
                d._dispatchGui(Mock(side_effect=error), wait=True)
            except ValueError as exc:
                results.put(exc)
        thread = self.start(worker)
        self.assertTrue(queued.wait(2))
        d._drainGuiRequests()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertIs(results.get_nowait(), error)

    def test_concurrent_gui_producers_preserve_order_after_failure(self):
        d = self.d
        ready = threading.Barrier(3, timeout=5)
        seen = []
        def record(producer, index):
            seen.append((producer, index, threading.current_thread()))
        def produce(producer):
            ready.wait()
            for index in range(20):
                d._dispatchGui(lambda i=index: record(producer, i))
        error = RuntimeError('queued callback failed')
        failure = self.start(lambda: d._dispatchGui(Mock(side_effect=error)))
        failure.join(5)
        self.assertFalse(failure.is_alive())
        threads = [self.start(lambda p=p: produce(p)) for p in range(2)]
        ready.wait()
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())
        d._drainGuiRequests()
        self.assertEqual(len(seen), 31)
        d._drainGuiRequests()
        self.assertEqual(len(seen), 40)
        for producer in range(2):
            self.assertEqual([i for p, i, _ in seen if p == producer], list(range(20)))
        self.assertTrue(all(t is threading.main_thread() for _, _, t in seen))
        self.assertTrue(d.guiRequests.empty())
        self.m.logException.assert_called_once_with(error)
