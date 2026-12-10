"""Regression checks for import/export, collage cancellation and menu delegation."""
from pictureframe.collage_state import FOUR_COLLAGE
import tempfile
import unittest
import threading
from pathlib import Path
from unittest.mock import Mock, patch
from test_support import load_display


class FinalRegressionTests(unittest.TestCase):
    def setUp(self):
        self.m = m = load_display()
        self.d = m.Display.__new__(m.Display)
        self.d.webServerProcess = None
        self.d.varLock = threading.RLock()
        m.picturesDB5 = Mock()

    def test_database_transfer(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.IMPORT_DIR = directory
            m.FRAME_DB = '/local/frame.db'
            source = str(Path(directory) / (m.HOSTNAME + 'frame.db'))
            d.importDB()
            m.picturesDB5.restore_catalog.assert_not_called()
            m.picturesDB5.copy.assert_not_called()
            Path(source).touch()
            d.importDB()
            m.picturesDB5.restore_catalog.assert_called_once_with(source, m.FRAME_DB)
            m.picturesDB5.copy.assert_not_called()
            d.exportDB()
            m.picturesDB5.copy.assert_called_with(m.FRAME_DB, source)
            error = OSError('unavailable')
            m.picturesDB5.restore_catalog.side_effect = error
            m.picturesDB5.copy.side_effect = error
            d.importDB()
            d.exportDB()
            self.assertEqual(m.logException.call_count, 2)
            m.logException.assert_called_with(error)

    def test_cancel_collage_with_canvas_failure(self):
        m, d = self.m, self.d
        d.collage = FOUR_COLLAGE.copy()
        d._forceCollage = True
        d.currentImages = [{'canvasID': 1}, {'canvasID': 2}]
        d.canvas = Mock()
        d.canvas.delete.side_effect = RuntimeError('canvas unavailable')
        d.cancelCollage()
        self.assertFalse(d._forceCollage)
        self.assertEqual(d.collage, m.NO_COLLAGE)
        self.assertEqual(d.currentImages, [{'canvasID': 2}])
        d.canvas.delete.assert_called_once_with(1)

    def test_menu_delegation(self):
        m, d = self.m, self.d
        menu = Mock()
        for name in ('getAnimationMenu', 'getRepeatsMenu', 'getImageMenu', 'getTextMenu'):
            with self.subTest(name=name), patch.object(m.gui_menus, name) as delegate:
                self.assertIs(getattr(d, name)(menu), delegate.return_value)
                self.assertEqual(delegate.call_args.args[:3], (d, menu, d.resetRestartTS))
        with patch.object(m.gui_menus, 'getPeopleMenu') as delegate:
            self.assertIs(d.getPeopleMenu(menu), delegate.return_value)
            args = delegate.call_args.args
            args[2]()
            args[3]()
            m.picturesDB5.get_groups.assert_called_once_with(m.FRAME_DB)
            m.picturesDB5.get_people.assert_called_once_with(m.FRAME_DB)

    def test_web_worker_dispatch(self):
        m, d = self.m, self.d
        d.threadQuit = False
        d.webCheckLock = threading.Lock()
        m.START_WEBSERVER = True
        with patch.object(m.application_lifecycle, 'start_worker') as start:
            d.checkWebServer()
            d.checkWebServer()
            start.assert_called_once_with('checkWebServer', d._runWebCheck)
            d.checkWebServerFunc = Mock()
            d._runWebCheck()
            d.checkWebServerFunc.assert_called_once()
            d.checkWebServer()
            self.assertEqual(start.call_count, 2)
            d.threadQuit = True
            d._runWebCheck()
            d.checkWebServer()
            self.assertEqual(start.call_count, 2)

    def test_web_worker_guard_released_on_failure(self):
        m, d = self.m, self.d
        d.threadQuit = False
        d.webCheckLock = threading.Lock()
        m.START_WEBSERVER = True
        with patch.object(m.application_lifecycle, 'start_worker', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                d.checkWebServer()
        self.assertFalse(d.webCheckLock.locked())
        d.webCheckLock.acquire()
        d.checkWebServerFunc = Mock(side_effect=RuntimeError)
        with self.assertRaises(RuntimeError):
            d._runWebCheck()
        self.assertFalse(d.webCheckLock.locked())

    def test_web_worker_concurrent_checks(self):
        m, d = self.m, self.d
        d.threadQuit = False
        d.webCheckLock = threading.Lock()
        m.START_WEBSERVER = True
        entered, release = threading.Event(), threading.Event()
        def check():
            entered.set()
            release.wait(2)
        d.checkWebServerFunc = Mock(side_effect=check)
        workers = []
        original = m.application_lifecycle.start_worker
        def start(*args):
            workers.append(original(*args))
        with patch.object(m.application_lifecycle, 'start_worker', side_effect=start):
            try:
                d.checkWebServer()
                self.assertTrue(entered.wait(1))
                d.checkWebServer()
                self.assertEqual(len(workers), 1)
            finally:
                release.set()
                for worker in workers:
                    worker.join(2)
            self.assertFalse(d.webCheckLock.locked())
            d.checkWebServer()
            workers[-1].join(2)
            self.assertEqual(d.checkWebServerFunc.call_count, 2)
