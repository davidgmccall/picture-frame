"""Deterministic worker and callback tests without real threads or GUI."""
import unittest
import threading
import io
import os
import sqlite3
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from test_support import make_display


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        self.d.workerStopEvent = threading.Event()
        self.d.threadQuit = False
        database = self.m.picturesDB5
        self.m.picturesDB5 = Mock(
            is_in_review=Mock(return_value=False),
            is_in_text_review=Mock(return_value=False),
            is_catalog_locked=database.is_catalog_locked,
            display_handles_catalog_locks=database.display_handles_catalog_locks,
        )

    def test_independent_display_pipe_ownership(self):
        m, first = self.m, self.d
        second = m.Display.__new__(m.Display)
        second.threadQuit = False
        with ExitStack() as stack:
            def pipe():
                read_fd, write_fd = os.pipe()
                reader = stack.enter_context(os.fdopen(read_fd, 'rb', buffering=0))
                writer = stack.enter_context(io.TextIOWrapper(
                    os.fdopen(write_fd, 'wb', buffering=0), encoding='utf-8', write_through=True))
                os.set_blocking(read_fd, False)
                return reader, writer

            def attach(display):
                outgoing, stdin = pipe()
                stdout, commands = pipe()
                stderr, errors = pipe()
                display.webServerProcess = SimpleNamespace(stdin=stdin, stdout=stdout, stderr=stderr)
                display.webServerProcessRestartCount = 3
                display._dispatchWebCommand = Mock()
                return outgoing, commands, errors

            out_a, cmd_a, err_a = attach(first)
            out_b, cmd_b, err_b = attach(second)
            self.assertTrue(first.writeToWebServer('first\n'))
            self.assertTrue(second.writeToWebServer('second\n'))
            self.assertEqual(m.web_server.read_message(out_a), 'first')
            self.assertEqual(m.web_server.read_message(out_b), 'second')
            self.assertIsNone(m.web_server.read_message(out_a))
            self.assertIsNone(m.web_server.read_message(out_b))
            cmd_a.write('a\t/ne')
            cmd_b.write('b\t/previous\n')
            err_a.write('first error\n')
            err_b.write('second error\n')
            first.processQueue()
            first._dispatchWebCommand.assert_not_called()
            self.assertEqual(first.webServerProcessRestartCount, 3)
            second._dispatchWebCommand.assert_not_called()
            m.logger.error.assert_called_once_with('first error')
            second.processQueue()
            second._dispatchWebCommand.assert_called_once_with('/previous')
            self.assertEqual(second.webServerProcessRestartCount, 0)
            cmd_a.write('xt\n')
            first.processQueue()
            first._dispatchWebCommand.assert_called_once_with('/next')
            self.assertEqual(first.webServerProcessRestartCount, 0)
            m.logger.error.assert_any_call('second error')
            out_a.close()
            self.assertFalse(first.writeToWebServer('broken\n'))
            self.assertTrue(second.writeToWebServer('still live\n'))
            self.assertEqual(m.web_server.read_message(out_b), 'still live')
            first.webServerProcess = None
            self.assertFalse(first.writeToWebServer('detached\n'))
            first.processQueue()
            first._dispatchWebCommand.assert_called_once_with('/next')
            m.logException.assert_not_called()

    def test_queue_dispatch(self):
        d, m = self.d, self.m
        commands = {'/stop': ('setAnimation', (False,)), '/noop': ('setAnimation', (False,)), '/start': ('setAnimation', (True,)), '/show': ('toggleShow', ()), '/doNotShow': ('toggleShow', ()), '/first': ('home', ()), '/previous': ('prior', ()), '/next': ('next', ()), '/last': ('end', ()), '/r90': ('rotateM90', ()), '/rm90': ('rotate90', ()), '/r180': ('rotate180', ()), '/importDB': ('importDB', ()), '/exportDB': ('exportDB', ()), '/review': ('reviewDoNotShowImages', ()), '/restart': ('restart', ()), '/reboot': ('reboot', ()), '/shutdown': ('shutdown', ())}
        with patch.object(m.push_notifications, 'push_message'), patch.object(m.web_server, 'read_message') as read:
            for command, (method, args) in commands.items():
                with self.subTest(command=command):
                    callback = Mock()
                    setattr(d, method, callback)
                    read.side_effect = [command, None, None]
                    d.processQueue()
                    callback.assert_called_once_with(*args)
            d.people = {'Any': {'var': Mock()}, 'Alice & Bob': {'var': Mock()}}
            d.assignGroup, d.assign_people = Mock(), Mock()
            for command in ('/selectGroup?group=Family%20%26%20Friends', '/selectPerson?person=Alice%20%26%20Bob'):
                read.side_effect = [command, None, 'error']
                d.processQueue()
            d.people['Any']['var'].set.assert_called_once_with('Family & Friends')
            d.people['Alice & Bob']['var'].set.assert_called_once_with(True)
            d.assignGroup.assert_called_once()
            d.assign_people.assert_called_once()
            read.side_effect = [ValueError('read'), ValueError('error')]
            d.processQueue()
            self.assertEqual(m.logException.call_count, 2)

    def test_web_queue_batch_order_and_limit(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d._dispatchWebCommand = Mock()
        commands = ['/next', '/r90', '/previous', '/rm90'] * 2
        with patch.object(m.web_server, 'read_message', side_effect=commands + [None]):
            d.processQueue()
        self.assertEqual([c.args[0] for c in d._dispatchWebCommand.call_args_list], commands)

    def test_web_command_tracking(self):
        d, m = self.d, self.m
        d._dispatchWebCommand = Mock(side_effect=[None, RuntimeError('dispatch')])
        with patch.object(m.web_server, 'read_message', side_effect=['id1\t/next', 'id2\t/r90', None]):
            d.processQueue()
        self.assertEqual([c.args[0] for c in d._dispatchWebCommand.call_args_list], ['/next', '/r90'])
        m.logger.info.assert_any_call('Web command %s executing %s', 'id1', '/next')
        m.logger.info.assert_any_call('Web command %s dispatch returned', 'id1')
        m.logger.error.assert_any_call('Web command %s dispatch failed', 'id2')
        m.logException.assert_called_once()

    def test_web_queue_stops_on_shutdown(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d._dispatchWebCommand = Mock(side_effect=lambda _: setattr(d, 'threadQuit', True))
        with patch.object(m.web_server, 'read_message', side_effect=['/shutdown', None]):
            d.processQueue()
        d._dispatchWebCommand.assert_called_once_with('/shutdown')

    def test_empty_web_queue(self):
        d, m = self.d, self.m
        d.webServerProcessRestartCount = 3
        d._dispatchWebCommand = Mock()
        with patch.object(m.web_server, 'read_message', side_effect=[None, None]):
            d.processQueue()
        d._dispatchWebCommand.assert_not_called()
        self.assertEqual(d.webServerProcessRestartCount, 3)
        m.logger.error.assert_not_called()

    def test_restart_stops_workers_without_quitting_gui(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = threading.Event()
        d.root, d.webServerProcess, d.job = Mock(), None, 'job'
        with patch.object(m.push_notifications, 'push_message'), patch.object(m.os, 'execvp') as execute:
            d.restart()
        execute.assert_called_once()
        d.root.quit.assert_not_called()
        d.root.after_cancel.assert_not_called()
        self.assertTrue(d.threadQuit)
        self.assertTrue(d.workerStopEvent.is_set())
        self.assertTrue(d.imageThreadEvent.is_set())
        m.picturesDB5.join_import_workers.assert_called_once()

    def test_restart_preserves_arguments_and_absolute_entry_point(self):
        d, m = self.d, self.m
        d._stop_display = Mock(return_value=True)
        args = ['picture-frame.py', '--nopushover', '--no-auto-restart', '--no-deploy']
        with patch.object(m.sys, 'argv', args), patch.object(m.os, 'execvp') as execute:
            d.restart()
        execute.assert_called_once_with(m.sys.executable, [m.sys.executable,
            m.os.path.abspath(m.__file__), '--nopushover', '--no-auto-restart', '--no-deploy'])
        d._stop_display.assert_called_once_with(
            f'{m.HOSTNAME} frame display restarting', quit_gui=False)
        d._stop_display.return_value = False
        with patch.object(m.os, 'execvp') as execute:
            d.restart()
        execute.assert_not_called()

    def test_failed_restart_quits_gui(self):
        d, m = self.d, self.m
        d._stop_display = Mock(return_value=True)
        d.root, d.job = Mock(), 'job'
        error = OSError('exec failed')
        with patch.object(m.os, 'execvp', side_effect=error):
            d.restart()
        m.logException.assert_called_once_with(error)
        d.root.after_cancel.assert_called_once_with('job')
        d.root.quit.assert_called_once()
        self.assertIsNone(d.job)

    def test_restart_aborts_if_cleanup_is_incomplete(self):
        d, m = self.d, self.m
        d.imageThreadEvent = threading.Event()
        d.root, d.webServerProcess, d.job = Mock(), None, 'job'
        for failure in (False, RuntimeError('cleanup failed')):
            with self.subTest(failure=failure):
                d.threadQuit = False
                d.job = 'job'
                d.root.reset_mock()
                m.logger.reset_mock()
                with patch.object(m.application_lifecycle, 'join_workers') as join, \
                        patch.object(m.application_lifecycle, 'terminate_server') as terminate, \
                        patch.object(m.push_notifications, 'push_message') as notify, \
                        patch.object(m.os, 'execvp') as execute:
                    if failure is False:
                        join.return_value = False
                    else:
                        join.side_effect = failure
                    d.restart()
                    terminate.assert_called_once_with(None)
                    execute.assert_not_called()
                    notify.assert_called_once_with(f'{m.HOSTNAME} frame display restart cancelled: cleanup incomplete')
                d.root.quit.assert_called_once_with()
                d.root.after_cancel.assert_called_once_with('job')
                m.logger.error.assert_called_once_with('Restart cancelled: worker or web server cleanup incomplete')

    def test_restart_ignores_notification_failure_after_successful_cleanup(self):
        d, m = self.d, self.m
        d.imageThreadEvent = threading.Event()
        d.root, d.webServerProcess, d.job = Mock(), None, 'job'
        with patch.object(m.push_notifications, 'push_message', side_effect=RuntimeError('offline')), \
                patch.object(m.os, 'execvp') as execute:
            d.restart()
        execute.assert_called_once()
        d.root.quit.assert_not_called()
        m.logException.assert_called_once()

    def test_poll_reschedules_and_stops(self):
        d, m = self.d, self.m
        d.threadQuit = True
        d.poll()
        d.threadQuit = False
        d.processQueue, d.redraw, d.root = Mock(), Mock(), Mock()
        d.job, d.animate = 'old', True
        d.imageNameFrame, d.imageNameLabel = True, {'text': ''}
        d.getCurrentImageText = Mock(return_value='photo')
        d.lastWeatherGet, d.restartTS, d.animationDuration = 100, None, 20
        d.showTime = m.SHOW_TIME
        with patch.object(m.time, 'time', return_value=101), patch.object(m.time, 'sleep') as sleep:
            d.poll()
        sleep.assert_not_called()
        d.root.after_cancel.assert_called_once_with('old')
        d.redraw.assert_called_once()
        d.root.after.assert_called_once_with(21, d.poll)
        self.assertIs(d.job, d.root.after.return_value)

    def test_poll_recovers_from_queue_failure(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.job, d.root, d.animationDuration = 'old', Mock(), 20
        error = RuntimeError('queue failure')
        d.processQueue = Mock(side_effect=error)
        d.poll()
        d.root.after_cancel.assert_called_once_with('old')
        m.logException.assert_called_once_with(error)
        d.root.after.assert_called_once_with(21, d.poll)

    def test_poll_reports_catalog_contention_and_confirmed_recovery(self):
        d, m = self.d, self.m
        d.job, d.root, d.animationDuration = None, Mock(), 20
        d.processQueue = Mock()
        lock = sqlite3.OperationalError("database is locked")
        lock.sqlite_errorcode = sqlite3.SQLITE_BUSY
        d._pollDisplayUpdates = Mock(side_effect=[lock, lock, None, None, None, None])
        m.picturesDB5.check_catalog_readable.side_effect = [lock, lock, None]
        with patch.object(m.time, "monotonic", side_effect=[0, 4, 30, 31]):
            for _ in range(6):
                d.poll()
        m.logger.warning.assert_called_once_with(
            "Photo catalog is temporarily busy. The slideshow will retry automatically."
        )
        m.logException.assert_called_once_with(lock, additional="Photo catalog still busy after 30 seconds")
        m.logger.info.assert_called_once_with("Photo catalog is available again. Slideshow updates resumed.")
        self.assertIsNone(d._catalog_busy_since)
        self.assertFalse(d._catalog_busy_alerted)
        self.assertFalse(m.picturesDB5.display_handles_catalog_locks.get())
        self.assertEqual(d.root.after.call_count, 6)

    def test_review_text_menu_and_keep(self):
        d, m = self.d, self.m
        d.root = Mock()
        d.setAnimation, d.cancelCollage, d.home = Mock(), Mock(), Mock()
        d._navigate = Mock(side_effect=[True, False, True, True])
        d.getCurrentImageData = Mock(return_value={"id": 12})
        m.picturesDB5.is_in_text_review.side_effect = [True, True, True, False, False]
        m.picturesDB5.metadata_sync_settings.return_value = None
        m.picturesDB5.keep_text_photo.side_effect = [{"path": "page.png"}, None]
        with patch.object(m, "FRAME_DB", "/tmp/catalog.db"), patch.object(m, "IMPORT_DIR", "/test/inboxes"), \
                patch.object(m, "showinfo") as notice:
            d.reviewTextOnlyPhotos()
            d.keepTextPhoto()
            d.keepTextPhoto()
            d.keepTextPhoto()
            d.reviewTextOnlyPhotos()
            self.assertEqual(notice.call_count, 2)
        d.home.assert_called_once_with()
        m.picturesDB5.update_import_dbs.assert_called_once_with(
            "/test/inboxes", ("catalog", ".db"), {"path": "page.png"}, keep_only=True,
        )

    def test_review_keep_can_stay_local_during_a_trial(self):
        d, m = self.d, self.m
        d.getCurrentImageData = Mock(return_value={"id": 12})
        d._showTextReviewPhoto = Mock()
        m.picturesDB5.is_in_text_review.return_value = True
        m.picturesDB5.keep_text_photo.return_value = {"path": "page.png"}
        with patch.object(m, "IMPORT_DIR", "/test/inboxes"), patch.dict(m.settings, SYNC_TEXT_KEEPS=False):
            d.keepTextPhoto()
        m.picturesDB5.keep_text_photo.assert_called_once_with(m.FRAME_DB, 12)
        m.picturesDB5.update_import_dbs.assert_not_called()
        d._showTextReviewPhoto.assert_called_once_with()

    def test_start_leaves_text_review_and_restores_normal_history(self):
        d, m = self.d, self.m
        d.animate, d.animationMenu = False, None
        d._navigate = Mock()
        d.getBrightness = Mock()
        d.isCurrentImageShown = Mock(return_value=True)
        d.writeToWebServer = Mock()
        d._updateAnimationStatusPanels = Mock()
        m.picturesDB5.is_in_text_review.return_value = True
        d.setAnimation(True)
        self.assertTrue(d.animate)
        m.picturesDB5.toggle_review.assert_called_once_with("text")
        d._navigate.assert_called_once_with("home")

    def test_poll_shutdown_during_queue(self):
        d = self.d
        d.threadQuit = False
        d.job, d.root = None, Mock()
        d.processQueue = Mock(side_effect=lambda: setattr(d, 'threadQuit', True))
        d.redraw = Mock()
        d.poll()
        d.redraw.assert_not_called()
        d.root.after.assert_not_called()

    def test_poll_update_order_and_gui_shutdown(self):
        d, m = self.d, self.m
        d.job, d.animationDuration, d.animate = 'old', 20, True
        d.imageNameFrame, d.imageNameLabel = True, object()
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = True
        d.imageThread = object()
        d.getCurrentImageText = Mock(return_value='photo')
        trace = Mock()
        d.root = trace.root
        d._drainGuiRequests = trace.gui
        d.processQueue = trace.web
        d.redraw = trace.redraw
        d._setLabelText = trace.label
        d._refreshWeather = trace.weather
        d._resumeAfterInactivity = trace.resume
        with patch.object(m, '_runtime_health', trace.runtime), \
                patch.object(m, '_worker_health', trace.worker), \
                patch.object(m.time, 'time', return_value=123):
            d.poll()
            self.assertEqual(trace.mock_calls, [
                call.root.after_cancel('old'), call.gui(), call.web(), call.redraw(),
                call.label(d.imageNameLabel, 'photo'), call.runtime.sample(m.logger),
                call.worker.sample(d.imageThread, m.logger),
                call.worker.sample_progress(True, m.logger), call.weather(123),
                call.resume(123), call.root.after(21, d.poll)])
            trace.reset_mock()
            d.job = None
            trace.gui.side_effect = lambda: setattr(d, 'threadQuit', True)
            d.poll()
            self.assertEqual(trace.mock_calls, [call.gui()])

    def test_poll_schedule_failure_is_logged(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.job, d.root, d.animationDuration = None, Mock(), 20
        d.processQueue = Mock(side_effect=RuntimeError('queue'))
        error = RuntimeError('timer unavailable')
        d.root.after.side_effect = error
        d.poll()
        self.assertEqual(m.logException.call_count, 2)
        m.logException.assert_called_with(error)

    def test_next_image_and_shutdown(self):
        d, m = self.d, self.m
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = False
        d.copyNextToCurrentData, d.showCurrentImage = Mock(), Mock()
        d.collage = {'count': 0, 'numImages': 1}
        d.threadQuit = False
        d.getNextImage()
        d.copyNextToCurrentData.assert_called_once()
        d.showCurrentImage.assert_called_once()
        self.assertEqual(d.paintCount, -2)
        d.imageThreadEvent.is_set.return_value = True
        with patch.object(m.time, 'sleep') as sleep:
            d.getNextImage()
            sleep.assert_not_called()
        d.root, d.webServerProcess, d.job = Mock(), None, 'job'
        with patch.object(m.push_notifications, 'push_message', side_effect=ValueError('offline')), patch.object(m.Display, 'writeToWebServer'), patch.object(m.application_lifecycle.subprocess, 'run') as run:
            self.assertTrue(d._stop_display('stop', command=('/fake',)))
            self.assertEqual(run.call_args_list, [
                unittest.mock.call(('/usr/bin/sudo', '-n', '-l', '/fake'), check=True,
                    stdin=m.application_lifecycle.subprocess.DEVNULL, stdout=m.application_lifecycle.subprocess.DEVNULL,
                    stderr=m.application_lifecycle.subprocess.PIPE, timeout=10),
                unittest.mock.call(('/usr/bin/sudo', '-n', '/fake'), check=True,
                    stdin=m.application_lifecycle.subprocess.DEVNULL, stdout=m.application_lifecycle.subprocess.DEVNULL,
                    stderr=m.application_lifecycle.subprocess.PIPE, timeout=10)])
            d.root.quit.assert_called_once()
            self.assertFalse(d._stop_display('again'))
        self.assertTrue(d.threadQuit)
        self.assertTrue(m.picturesDB5.THREAD_QUIT)

    def test_animation_step_and_redraw(self):
        d, m = self.d, self.m
        d.haveCurrentImage = Mock(return_value=True)
        d.viewStartTS, d.viewDuration = 100, 10
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = False
        d.collage = {'count': -1}
        d.getNextImage, d.transition, d.paint = Mock(), Mock(), Mock()
        d.allowCollage = False
        m.VIEW_DURATION = 10
        with patch.object(m.time, 'time', return_value=105):
            self.assertTrue(d.stepAnimation())
        with patch.object(m.time, 'time', return_value=111):
            self.assertFalse(d.stepAnimation())
        d.getNextImage.assert_called_once()
        d.transition.assert_called_once()
        d.transitionId = 1
        d.redraw()
        self.assertEqual(d.transition.call_count, 2)
        d.transitionId = 0
        d.stepAnimation = Mock(return_value=True)
        d.redraw()
        d.paint.assert_called_once()

    def test_worker_selects_and_exits(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.wait.side_effect = [None, None]
        d.isShowingThisDay = Mock(return_value=False)
        d.collage = {'count': -1, 'numImages': 1}
        rows = [{'id': i} for i in range(8)]
        m.picturesDB5.choose_older_than.side_effect = lambda _p, _o, choose: (lambda result: (rows[result[0]], result[1]))(choose(len(rows)))
        for number, section in [(0, '1st 25'), (40, '1st quarter'), (60, '2nd/3rd quarter'), (90, '3rd/4rd quarter')]:
            with self.subTest(section=section):
                d.threadQuit = False
                d.imageThreadEvent.wait.side_effect = iter([None, None]).__next__
                d.imageThreadEvent.clear.side_effect = lambda: setattr(d, 'threadQuit', True)
                d.setNextImageData = Mock()
                with patch.object(m.time, 'sleep') as sleep, patch.object(m.secrets, 'randbelow', side_effect=[99, number, 0]), patch.object(m.secrets, 'choice', side_effect=lambda values: values[0]):
                    d.determineNextImage()
                sleep.assert_not_called()
                d.setNextImageData.assert_called_once()
                self.assertEqual(d.setNextImageData.call_args.args[1:], (False,))

    def test_small_picture_collection(self):
        d, m = self.d, self.m
        d.imageThreadEvent = Mock()
        d.isShowingThisDay = Mock(return_value=False)
        d.collage = {'count': -1, 'numImages': 1}
        row = {'id': 1}
        m.picturesDB5.choose_older_than.side_effect = lambda _p, _o, choose: (row, choose(1)[1])
        for section in (40, 60):
            d.threadQuit = False
            d.imageThreadEvent.wait.side_effect = [None, None]
            d.imageThreadEvent.clear.side_effect = lambda: setattr(d, 'threadQuit', True)
            d.setNextImageData = Mock()
            with patch.object(m.time, 'sleep'), patch.object(m.secrets, 'randbelow', side_effect=[99, section, 0]):
                d.determineNextImage()
            self.assertEqual(d.setNextImageData.call_args.args[0], row)
        m.logException.assert_not_called()

    def test_anniversary_search_expands(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.clear.side_effect = lambda: setattr(d, 'threadQuit', True)
        d.isShowingThisDay = Mock(return_value=False)
        row = {'id': 2}
        m.picturesDB5.get_this_day.side_effect = [[], [], [row]]
        d.setNextImageData = Mock()
        with patch.object(m.time, 'sleep'), patch.object(m.secrets, 'randbelow', side_effect=[0, 0]):
            d.determineNextImage()
        d.setNextImageData.assert_called_once_with(row, True)
        m.picturesDB5.choose_older_than.assert_not_called()

    def test_anniversary_worker_falls_back_to_regular(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.clear.side_effect = lambda: setattr(d, 'threadQuit', True)
        d.isShowingThisDay = Mock(return_value=False)
        m.picturesDB5.get_this_day.return_value = []
        row = {'id': 8}
        m.picturesDB5.choose_older_than.return_value = (row, 'regular')
        d.setNextImageData = Mock()
        with patch.object(m.secrets, 'randbelow', return_value=0):
            d.determineNextImage()
        self.assertEqual(m.picturesDB5.get_this_day.call_count, 57)
        d.setNextImageData.assert_called_once_with(row, False)
        m.picturesDB5.choose_older_than.assert_called_once()

    def test_anniversary_collage_draw_and_publish_order(self):
        d, m = self.d, self.m
        row = {'id': 1}
        for anniversary, expected in ((row, True), (None, False)):
            with self.subTest(anniversary=anniversary):
                d.threadQuit = False
                d.imageThreadEvent = Mock()
                d.imageThreadEvent.clear.side_effect = lambda: setattr(d, 'threadQuit', True)
                d.workerStopEvent = Mock()
                trace = Mock()
                trace.draw.return_value = 99
                trace.collage.return_value = True
                trace.anniversary.return_value = anniversary
                trace.regular.return_value = (row, 'regular')
                d._anniversaryCollageActive = trace.collage
                d._selectAnniversaryImage = trace.anniversary
                d._selectRegularImage = trace.regular
                d.setNextImageData = trace.publish
                with patch.object(m.secrets, 'randbelow', trace.draw):
                    d.determineNextImage()
                now, older = trace.anniversary.call_args.args
                self.assertEqual(now - older, m.timedelta(hours=3))
                calls = [call.draw(100), call.collage(), call.anniversary(now, older)]
                if not expected:
                    calls.append(call.regular(older))
                calls.append(call.publish(row, expected))
                self.assertEqual(trace.mock_calls, calls)
                d.imageThreadEvent.clear.assert_called_once_with()
                d.workerStopEvent.wait.assert_not_called()

    def test_regular_selection_group_fallback(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.people = {'Any': {'var': Mock()}}
        d.assignGroup = Mock()
        row = {'id': 7}
        m.picturesDB5.choose_older_than.side_effect = [(None, ""), (row, "3rd/4rd quarter")]
        with patch.object(m.secrets, 'randbelow', return_value=90):
            self.assertEqual(d._selectRegularImage('cutoff'), (row, '3rd/4rd quarter'))
        d.people['Any']['var'].set.assert_called_once_with('Any')
        d.assignGroup.assert_called_once_with()
        m.picturesDB5.choose_older_than.side_effect = [(None, ""), (None, "")]
        self.assertEqual(d._selectRegularImage('cutoff'), (None, ''))
        m.picturesDB5.choose_older_than.side_effect = [(None, ''), OSError('failed')]
        self.assertEqual(d._selectRegularImage('cutoff'), (None, ''))
        m.logException.assert_called_once()

    def test_anniversary_selection_exhausted(self):
        d, m = self.d, self.m
        m.picturesDB5.get_this_day.return_value = []
        now = m.datetime(2026, 11, 25)
        self.assertIsNone(d._selectAnniversaryImage(now, 'cutoff'))
        self.assertEqual(m.picturesDB5.get_this_day.call_count, 57)

    def test_shutdown_during_selection_discards_result(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.isShowingThisDay = Mock(return_value=False)
        d.setNextImageData = Mock()
        def select(older):
            d.threadQuit = True
            return {'id': 1}, 'regular'
        d._selectRegularImage = select
        with patch.object(m.time, 'sleep'), patch.object(m.secrets, 'randbelow', return_value=99):
            d.determineNextImage()
        d.setNextImageData.assert_not_called()
        d.imageThreadEvent.clear.assert_not_called()

    def test_next_image_shutdown_returns_failure(self):
        d = self.d
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = False
        d.copyNextToCurrentData = Mock()
        d.showCurrentImage = Mock()
        d.collage = {'count': 0, 'numImages': 1}
        d.threadQuit = True
        self.assertIs(d.getNextImage(), False)
        d.showCurrentImage.assert_not_called()
        d.copyNextToCurrentData.assert_not_called()
        d.imageThreadEvent.set.assert_not_called()

    def test_completed_collage_waits_for_worker(self):
        d, m = self.d, self.m
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.side_effect = [False, True, False]
        d.copyNextToCurrentData = Mock()
        d.showCurrentImage = Mock(return_value=True)
        d.collage = {'count': -1, 'numImages': 4}
        d.threadQuit = False
        with patch.object(m.time, 'sleep') as sleep:
            self.assertIs(d.getNextImage(), True)
        sleep.assert_called_once_with(0.1)
        d.showCurrentImage.assert_called_once_with()

    def test_completed_collage_wait_has_deadline(self):
        d, m = self.d, self.m
        d.imageThreadEvent = threading.Event()
        d.copyNextToCurrentData = Mock()
        d.showCurrentImage = Mock(return_value=True)
        d._drainGuiRequests = Mock()
        d.collage = {'count': -1, 'numImages': 4}
        d.threadQuit = False
        with patch.object(m.time, 'monotonic', side_effect=[10, 10, 11]), \
             patch.object(m.time, 'sleep') as sleep:
            self.assertTrue(d.getNextImage())
        sleep.assert_called_once_with(0.1)
        d.showCurrentImage.assert_called_once_with()
        self.assertTrue(d.imageThreadEvent.is_set())
        self.assertEqual(d.paintCount, -2)

    def test_review_toggle(self):
        d, m = self.d, self.m
        d.home = Mock()
        d.reviewDoNotShowImages()
        m.picturesDB5.toggle_review.assert_called_once_with()
        d.reviewDoNotShowImages()
        self.assertEqual(m.picturesDB5.toggle_review.call_count, 2)
        self.assertEqual(d.home.call_count, 2)

    def test_show_current_image_when_paused(self):
        d, m = self.d, self.m
        d.openImage = Mock(return_value=True)
        d.animate = False
        d.paint = Mock()
        d.isCurrentImageShown = Mock(return_value=True)
        d.getCurrentImageIndex = Mock(return_value=1)
        d.get_num_displayed = Mock(return_value=3)
        with patch.object(m.Display, 'writeToWebServer') as web:
            self.assertTrue(d.showCurrentImage())
        d.paint.assert_called_once_with()
        self.assertEqual(web.call_count, 3)

    def test_instance_lock_does_not_block_another_display(self):
        first = self.d
        second = self.m.Display.__new__(self.m.Display)
        second.webServerProcess = None
        second.varLock = threading.RLock()
        completed = threading.Event()
        def publish():
            second.setNextImageData({'id': 2}, False)
            completed.set()
        with first.varLock:
            worker = threading.Thread(target=publish, daemon=True)
            worker.start()
            self.assertTrue(completed.wait(2))
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(second.nextImageData, {'id': 2})

    def test_selection_retry_backoff_and_reset(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.isShowingThisDay = Mock(return_value=False)
        d.setNextImageData = Mock()
        d._selectRegularImage = Mock(side_effect=[(None, ''), OSError('offline'),
                                                 ({'id': 1}, 'regular'), (None, '')])
        d.workerStopEvent = Mock()
        d.workerStopEvent.wait.side_effect = [False, False, True]
        with patch.object(m.secrets, 'randbelow', return_value=99):
            d.determineNextImage()
        self.assertEqual([c.args[0] for c in d.workerStopEvent.wait.call_args_list], [0.1, 0.2, 0.1])
        d.setNextImageData.assert_called_once_with({'id': 1}, False)
        m.logException.assert_called_once()

    def test_retry_wait_interruptible(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.imageThreadEvent = threading.Event()
        d.imageThreadEvent.set()
        d.isShowingThisDay = Mock(return_value=False)
        ready = threading.Event()
        def select(older):
            ready.set()
            return None, ''
        d._selectRegularImage = select
        with patch.object(m.secrets, 'randbelow', return_value=99):
            worker = threading.Thread(target=d.determineNextImage, daemon=True)
            worker.start()
            try:
                self.assertTrue(ready.wait(2))
            finally:
                m.application_lifecycle.stop_workers(d, m.picturesDB5)
                worker.join(2)
        self.assertFalse(worker.is_alive())
