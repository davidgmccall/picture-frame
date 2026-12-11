"""DB4 display/catalog contention regression checks; no live services."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from test_support import load_database, make_display


def busy():
    error = sqlite3.OperationalError('database is locked')
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    return error


class CatalogDisplayRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / 'catalog.db')

    def test_gui_does_not_wait_for_local_worker_mutex(self):
        entered, release = threading.Event(), threading.Event()
        def hold():
            with self.db._database_lock:
                entered.set()
                release.wait(3)
        worker = threading.Thread(target=hold)
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            token = self.db.display_handles_catalog_locks.set(True)
            try:
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    with self.db._catalog_access():
                        self.fail('mutex acquired while worker owns it')
                self.assertTrue(self.db.is_catalog_locked(caught.exception))
            finally:
                self.db.display_handles_catalog_locks.reset(token)
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        with self.db._catalog_access():
            pass

    def test_gui_connection_defers_implicit_imports(self):
        with patch.object(self.db, 'Connection') as connect:
            token = self.db.display_handles_catalog_locks.set(True)
            try:
                self.db._catalog_connection(self.path)
                connect.assert_called_once_with(self.path, timeout=0, copy=False, import_db=False)
            finally:
                self.db.display_handles_catalog_locks.reset(token)
            connect.reset_mock()
            self.db._catalog_connection(self.path)
            connect.assert_called_once_with(self.path)

    def test_gui_write_fails_without_retry_and_recovers(self):
        db = self.db
        with db.Connection(self.path, copy=False, import_db=False, timeout=0) as conn, closing(sqlite3.connect(self.path, timeout=0)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            token = db.display_handles_catalog_locks.set(True)
            try:
                with patch.object(db.time, 'sleep') as sleep, self.assertRaises(sqlite3.OperationalError):
                    conn.commit("INSERT INTO person(name) VALUES ('Alice')")
                sleep.assert_not_called()
                self.assertFalse(conn.conn.in_transaction)
                writer.rollback()
                conn.commit("INSERT INTO person(name) VALUES ('Alice')")
                self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')
            finally:
                db.display_handles_catalog_locks.reset(token)

    def test_navigation_busy_is_handled_and_context_restored(self):
        m, d = make_display()
        d._navigate_catalog = Mock(side_effect=[busy(), True])
        d._reportCatalogLock = Mock()
        self.assertFalse(d._navigate('next'))
        d._reportCatalogLock.assert_called_once()
        self.assertFalse(m.picturesDB5.display_handles_catalog_locks.get())
        self.assertTrue(d._navigate('next'))
        d._navigate_catalog.assert_called_with('next')

    def test_navigation_unrelated_error_propagates(self):
        m, d = make_display()
        d._navigate_catalog = Mock(side_effect=ValueError('other'))
        d._reportCatalogLock = Mock()
        with self.assertRaises(ValueError):
            d._navigate('next')
        d._reportCatalogLock.assert_not_called()
        self.assertFalse(m.picturesDB5.display_handles_catalog_locks.get())

    def test_lock_during_count_keeps_accepted_image(self):
        _, d = make_display()
        d.openImage = Mock(return_value=True)
        d.animate = False
        d.paint = Mock()
        d.writeToWebServer = Mock()
        d.isCurrentImageShown = Mock(return_value=True)
        d.getCurrentImageIndex = Mock(side_effect=busy())
        d._reportCatalogLock = Mock()
        self.assertTrue(d.showCurrentImage())
        d.paint.assert_called_once()
        d._reportCatalogLock.assert_called_once()

    def test_failed_timestamp_update_restores_current_metadata(self):
        _, d = make_display()
        old = {'id': 1}
        d.currentImageData, d.showingThisDay = old, True
        d.nextImageData, d.nextShowingThisDay = {'id': 2}, False
        d.update_last_shown_ts = Mock(side_effect=busy())
        with self.assertRaises(sqlite3.OperationalError):
            d.copyNextToCurrentData()
        self.assertIs(d.currentImageData, old)
        self.assertTrue(d.showingThisDay)

    def test_independent_display_actions_continue(self):
        _, d = make_display()
        d._reportCatalogLock = Mock()
        self.assertIsNone(d._catalogDisplayAction(Mock(side_effect=busy())))
        d._reportCatalogLock.assert_called_once()
        self.assertEqual(d._catalogDisplayAction(lambda: 'ok'), 'ok')
        with self.assertRaises(ValueError):
            d._catalogDisplayAction(Mock(side_effect=ValueError('other')))

    def test_worker_context_does_not_switch_to_gui_connection(self):
        with patch.object(self.db, 'Connection') as connect:
            def work():
                token = self.db.display_handles_catalog_locks.set(True)
                try:
                    self.db._catalog_connection(self.path)
                finally:
                    self.db.display_handles_catalog_locks.reset(token)
            thread = threading.Thread(target=work)
            thread.start()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            connect.assert_called_once_with(self.path)

    def test_poll_reports_once_and_recovers(self):
        m, d = make_display()
        d.threadQuit, d.job, d.animationDuration = False, None, 20
        d.root, d._drainGuiRequests, d.processQueue = Mock(), Mock(), Mock()
        error = busy()
        d._pollDisplayUpdates = Mock(side_effect=[error, error, None, None, None])
        with patch.object(m.picturesDB5, 'check_catalog_readable', side_effect=[error, error, None]), \
             patch.object(m.time, 'monotonic', side_effect=[0, 30, 31, 32]):
            for _ in range(5):
                d.poll()
        m.logger.warning.assert_called_once()
        m.logException.assert_called_once_with(error, additional='Photo catalog still busy after 30 seconds')
        m.logger.info.assert_called_once_with('Photo catalog is available again. Slideshow updates resumed.')
        self.assertIsNone(d._catalog_busy_since)
        self.assertFalse(d._catalog_busy_alerted)
        self.assertEqual(d.root.after.call_count, 5)
        self.assertFalse(m.picturesDB5.display_handles_catalog_locks.get())

    def test_selection_worker_retries_and_routes_lock_to_gui(self):
        m, d = make_display()
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.workerStopEvent = Mock(return_value=False)
        d.workerStopEvent.wait.return_value = False
        d._threePhotoRequest = None
        d._dispatchGui = Mock()
        d._reportCatalogLock = Mock()
        error = busy()
        row = {'id': 42}
        d._chooseNextImage = Mock(side_effect=[error, (row, False)])
        def finish(*args):
            d.threadQuit = True
        d.imageThreadEvent.clear.side_effect = finish
        d.setNextImageData = Mock()
        d.determineNextImage()
        d.workerStopEvent.wait.assert_called_once_with(0.1)
        d._dispatchGui.assert_called_once()
        d._dispatchGui.call_args.args[0]()
        d._reportCatalogLock.assert_called_once_with(error)
        d.setNextImageData.assert_called_once_with(row, False)
        m.logException.assert_not_called()
        self.assertFalse(m.picturesDB5.display_handles_catalog_locks.get())

    def test_poll_display_still_updates_weather_after_busy_redraw(self):
        m, d = make_display()
        d.animate = True
        d.redraw = Mock(side_effect=busy())
        d.imageNameFrame = d.imageNameLabel = True
        d.getCurrentImageText = Mock(side_effect=busy())
        d._setLabelText = Mock()
        d._reportCatalogLock = Mock()
        d._refreshWeather = Mock()
        d._resumeAfterInactivity = Mock()
        d.imageThreadEvent = threading.Event()
        d._pollDisplayUpdates()
        self.assertEqual(d._reportCatalogLock.call_count, 2)
        d._refreshWeather.assert_called_once()
        d._resumeAfterInactivity.assert_called_once()
        d._setLabelText.assert_not_called()

    def test_collage_busy_and_unrelated_failures(self):
        m, d = make_display()
        d.collage = m.NO_COLLAGE.copy()
        d.allowCollage = False
        d._forceCollage = False
        d._reportCatalogLock = Mock()
        error = busy()
        d.getNextImage = Mock(side_effect=[error, ValueError('unexpected')])
        self.assertFalse(d._advanceCollage())
        self.assertEqual(d.collage, m.NO_COLLAGE)
        d._reportCatalogLock.assert_called_once_with(error)
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            d._advanceCollage()
        d._reportCatalogLock.assert_called_once_with(error)

    def test_accepted_image_unrelated_count_failure_propagates(self):
        _, d = make_display()
        d.openImage = Mock(return_value=True)
        d.paint = Mock()
        d.writeToWebServer = Mock()
        d.isCurrentImageShown = Mock(return_value=True)
        d.getCurrentImageIndex = Mock(side_effect=ValueError('count failure'))
        d._reportCatalogLock = Mock()
        with self.assertRaisesRegex(ValueError, 'count failure'):
            d.showCurrentImage()
        d.paint.assert_called_once()
        d._reportCatalogLock.assert_not_called()

    def test_three_photo_timestamp_failure_preserves_plan(self):
        for error in (busy(), ValueError('unexpected')):
            with self.subTest(error=error):
                _, d = make_display()
                old, new = {'id': 1}, {'id': 2}
                d.setCurrentImageData(old, True)
                d._threePhotoRows = [new]
                d.update_last_shown_ts = Mock(side_effect=error)
                d.showCurrentImage = Mock()
                with self.assertRaises(type(error)) as caught:
                    d._loadNextThreePhotoSlot(2)
                self.assertIs(caught.exception, error)
                locked = isinstance(error, sqlite3.OperationalError)
                self.assertIs(d.getCurrentImageData(), old if locked else new)
                self.assertEqual(d.isShowingThisDay(), locked)
                self.assertEqual(d._threePhotoRows, [new])
                d.showCurrentImage.assert_not_called()

    def test_unrelated_timestamp_failure_propagates(self):
        _, d = make_display()
        d.setCurrentImageData({'id': 1}, True)
        new = {'id': 2}
        d.setNextImageData(new, False)
        d.update_last_shown_ts = Mock(side_effect=ValueError('unexpected'))
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            d.copyNextToCurrentData()
        self.assertIs(d.getCurrentImageData(), new)
        self.assertFalse(d.isShowingThisDay())
