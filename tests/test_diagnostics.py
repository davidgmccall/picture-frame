import unittest
from unittest.mock import Mock, patch
from pictureframe.diagnostics import ExceptionReporter


class ExceptionReporterTests(unittest.TestCase):
    def report(self, reporter, error, **kwargs):
        reporter.report(error, logger=self.logger, hostname='host', filename='frame.py', **kwargs)

    def setUp(self):
        self.logger = Mock()
        patcher = patch('pictureframe.diagnostics.push_notifications.push_message')
        self.push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_message_and_traceback(self):
        error = ValueError('bad')
        self.report(ExceptionReporter(), error, additional='context', app_token='test')
        self.logger.error.assert_called_once_with('context')
        self.logger.exception.assert_called_once_with(error, exc_info=(ValueError, error, None))
        self.assertIn('host:frame.py:context:ValueError: bad', self.push.call_args.args[0])
        self.assertEqual(self.push.call_args.kwargs, {'app_token': 'test'})

    def test_notify_false(self):
        self.report(ExceptionReporter(), ValueError(), notify=False)
        self.push.assert_not_called()
        self.logger.exception.assert_called_once()

    def test_deduplication(self):
        reporter = ExceptionReporter(deduplicate=True)
        error = ValueError()
        self.report(reporter, error)
        self.report(reporter, error)
        self.report(reporter, ValueError())
        self.assertEqual(self.push.call_count, 2)
        self.assertEqual(self.logger.exception.call_count, 3)

    def test_database_repeats(self):
        reporter = ExceptionReporter()
        error = ValueError()
        self.report(reporter, error)
        self.report(reporter, error)
        self.assertEqual(self.push.call_count, 2)

    def test_notification_failure(self):
        self.push.side_effect = OSError('offline')
        self.report(ExceptionReporter(), ValueError())
        self.logger.exception.assert_called_with('Unable to send exception notification')

    def test_failed_notification_can_be_retried(self):
        reporter = ExceptionReporter(deduplicate=True)
        error = ValueError('bad')
        self.push.side_effect = [OSError('offline'), None]
        self.report(reporter, error)
        self.assertIsNone(reporter.last_exception)
        self.report(reporter, error)
        self.assertIs(reporter.last_exception, error)
        self.report(reporter, error)
        self.assertEqual(self.push.call_count, 2)

    @patch('pictureframe.diagnostics.time.monotonic')
    def test_repeat_notification_interval(self, clock):
        reporter = ExceptionReporter(deduplicate=True, repeat_interval=300)
        clock.return_value = 10
        self.report(reporter, ValueError('bad'))
        clock.return_value = 309
        self.report(reporter, ValueError('bad'))
        self.assertEqual(self.push.call_count, 1)
        clock.return_value = 310
        self.report(reporter, ValueError('bad'))
        self.report(reporter, ValueError('different'))
        self.assertEqual(self.push.call_count, 3)
        self.assertEqual(self.logger.exception.call_count, 4)

    @patch('pictureframe.diagnostics.time.monotonic')
    def test_alternating_errors_and_rate_limit(self, clock):
        reporter = ExceptionReporter(repeat_interval=300)
        clock.return_value = 10
        for message in ['a', 'b', 'a', 'b'] + [str(i) for i in range(20)]:
            self.report(reporter, ValueError(message))
        self.assertEqual(self.push.call_count, 10)
        self.assertEqual(len(reporter.notifications), 10)
        self.assertEqual(self.logger.exception.call_count, 24)
        clock.return_value = 310
        self.report(reporter, ValueError('a'))
        self.assertEqual(self.push.call_count, 11)
        self.assertEqual(len(reporter.notifications), 1)

    def test_no_logger(self):
        self.logger = None
        self.report(ExceptionReporter(), ValueError())
        self.push.assert_called_once()


    @patch('pictureframe.diagnostics.time.monotonic')
    def test_failed_notification_does_not_consume_window(self, clock):
        reporter = ExceptionReporter(deduplicate=True, repeat_interval=300)
        error = ValueError('retry')
        clock.return_value = 10
        self.push.side_effect = [OSError('offline'), None]
        self.report(reporter, error)
        self.assertFalse(reporter.notifications)
        self.assertIsNone(reporter.last_exception)
        clock.return_value = 20
        self.report(reporter, error)
        self.assertEqual(list(reporter.notifications.values()), [20])
        self.assertIs(reporter.last_exception, error)
        clock.return_value = 319
        self.report(reporter, ValueError('retry'))
        self.assertEqual(self.push.call_count, 2)
        clock.return_value = 320
        self.report(reporter, ValueError('retry'))
        self.assertEqual(self.push.call_count, 3)

class ConfigLoggingTests(unittest.TestCase):
    def test_normal_values(self):
        from pictureframe.diagnostics import log_config_value
        for key, value in [('allow_collage', True), ('view_duration', 30),
                           ('brightness_day', 1.0), ('web_dir', None),
                           ('scan_exts', ['png']), ('local_dir', '/pictures')]:
            with self.subTest(key=key):
                logger = Mock()
                log_config_value(logger, 'host', key, value)
                logger.info.assert_called_once_with(
                    "%s[%s] = '%s' (%s)", 'host', key.upper(), value, type(value))

    def test_sensitive_values(self):
        from pictureframe.diagnostics import log_config_value
        for key in ('clicksend_password', 'clicksend_username', 'imgbb_api_key',
                    'imgur_client_id', 'imgur_client_secret', 'twilio_auth_token',
                    'twilio_account_sid', 'twilio_msg_svc_id', 'example_text_number', 'text_recipients', 'text_default_recipient', 'phone_number'):
            with self.subTest(key=key):
                logger = Mock()
                value = 1234567890 if key.endswith('number') else 'private-value'
                log_config_value(logger, 'host', key, value)
                logger.info.assert_called_once_with(
                    "%s[%s] = '%s' (%s)", 'host', key.upper(), '<redacted>', type(value))


class RuntimeHealthTests(unittest.TestCase):
    @patch('pictureframe.diagnostics.psutil.Process')
    @patch('pictureframe.diagnostics.time.monotonic')
    def test_sampling_interval_and_failure(self, clock, process):
        from pictureframe.diagnostics import RuntimeHealthMonitor
        logger = Mock()
        monitor = RuntimeHealthMonitor()
        process.return_value.memory_info.return_value.rss = 10485760
        process.return_value.num_fds.return_value = 4
        process.return_value.num_threads.return_value = 3
        clock.return_value = 100
        monitor.sample(logger)
        logger.info.assert_called_once_with(
            'Runtime health: RSS=%.2f MiB, FDs=%d, threads=%d', 10, 4, 3)
        clock.return_value = 999
        monitor.sample(logger)
        process.assert_called_once()
        clock.return_value = 1000
        process.side_effect = OSError('unavailable')
        monitor.sample(logger)
        logger.exception.assert_called_once_with('Runtime health sampling failed')
        clock.return_value = 1001
        monitor.sample(logger)
        self.assertEqual(process.call_count, 2)
        clock.return_value = 1900
        process.side_effect = None
        monitor.sample(logger)
        self.assertEqual(logger.info.call_count, 2)


class WorkerHealthTests(unittest.TestCase):
    def test_worker_lifecycle(self):
        from pictureframe.diagnostics import WorkerHealthMonitor
        monitor, logger = WorkerHealthMonitor(), Mock()
        worker = Mock()
        worker.name = 'determineNextImage'
        monitor.sample(None, logger)
        worker.is_alive.return_value = True
        monitor.sample(worker, logger)
        logger.error.assert_not_called()
        worker.is_alive.return_value = False
        monitor.sample(worker, logger)
        monitor.sample(worker, logger)
        logger.error.assert_called_once_with(
            'Background worker terminated unexpectedly: %s', worker.name)
        monitor.sample(None, logger)
        monitor.sample(worker, logger)
        self.assertEqual(logger.error.call_count, 2)

    @patch('pictureframe.diagnostics.time.monotonic')
    def test_stalled_progress(self, clock):
        from pictureframe.diagnostics import WorkerHealthMonitor
        clock.return_value = 0
        monitor, logger = WorkerHealthMonitor(), Mock()
        clock.return_value = 500
        monitor.sample_progress(False, logger)
        clock.return_value = 619
        monitor.sample_progress(True, logger)
        logger.warning.assert_not_called()
        clock.return_value = 620
        monitor.sample_progress(True, logger)
        monitor.sample_progress(True, logger)
        logger.warning.assert_called_once()
        monitor.heartbeat()
        monitor.sample_progress(True, logger)
        clock.return_value = 740
        monitor.sample_progress(True, logger)
        self.assertEqual(logger.warning.call_count, 2)
