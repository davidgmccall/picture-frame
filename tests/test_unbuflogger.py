import io
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from unbuflogger import UnbufferedLogger, StreamToLogger, startEnd, write_flush
from unbuflogger import logger as implementation


class LoggerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.log'
        self.log = logging.getLogger(implementation.__name__)
        self.addCleanup(self.reset)

    def reset(self):
        for handler in self.log.handlers[:]:
            self.log.removeHandler(handler)
            handler.close()
        for filt in self.log.filters[:]:
            self.log.removeFilter(filt)
        implementation.STARTEND = False
        implementation.logger = None

    def test_levels_and_clear(self):
        self.path.write_text('old')
        logger = UnbufferedLogger(self.path, CLEAR_ON_START=True)
        logger.debug('hidden')
        logger.info('hello %s', 'world')
        logger.warning('warning')
        logger.error('error')
        logger.critical('critical')
        try:
            raise ValueError('failure')
        except ValueError:
            logger.exception('exception')
        contents = self.path.read_text()
        for message in ('hello world', 'warning', 'error', 'critical', 'ValueError: failure'):
            self.assertIn(message, contents)
        self.assertNotIn('hidden', contents)
        self.assertNotIn('old', contents)

    def test_trace_and_decorator(self):
        output = io.StringIO()
        with patch('sys.stdout', output):
            logger = UnbufferedLogger(self.path, DEBUG=True, TRACE=True, ALSO_STDOUT=True, START_END=True)
        @startEnd
        def sample(value):
            return value + 1
        self.assertEqual(sample(2), 3)
        for method in ('info', 'warning', 'error', 'debug', 'exception', 'critical'):
            getattr(logger, method)('trace ' + method)
        contents = self.path.read_text()
        self.assertIn('sample>', contents)
        self.assertIn('sample<', contents)
        self.assertIn('Stack (most recent call last)', contents)
        self.assertIn('trace debug', output.getvalue())

    def test_stream_and_flush(self):
        target = Mock()
        stream = StreamToLogger(target)
        stream.write('one\ntwo  \n')
        self.assertEqual([c.args for c in target.log.call_args_list], [(logging.INFO, 'one'), (logging.INFO, 'two')])
        output = io.StringIO()
        write_flush('hello', output.write)
        self.assertEqual(output.getvalue(), 'hello')
        write_flush('ignored', Mock(side_effect=OSError))

    def test_flush_propagates_unexpected_errors(self):
        for error in (KeyboardInterrupt, SystemExit, TypeError):
            with self.subTest(error=error), self.assertRaises(error):
                write_flush('message', Mock(side_effect=error))
        write_flush('closed', Mock(side_effect=ValueError))

    def test_stream_writes_independently(self):
        target = Mock()
        stream = StreamToLogger(target, logging.WARNING)
        stream.write('first')
        stream.write('second\n')
        stream.write('  \n')
        self.assertEqual([c.args for c in target.log.call_args_list],
                         [(logging.WARNING, 'first'), (logging.WARNING, 'second')])

    def test_machine_info(self):
        logger = UnbufferedLogger(self.path)
        with (
            patch.object(implementation.psutil, 'cpu_freq',
                         return_value=None),
            patch.object(implementation.os.path, 'exists',
                         return_value=False),
        ):
            logger.machineInfo(3)
        self.assertIn('imFiles: #3', self.path.read_text())

    def test_machine_info_wireless_and_frequency(self):
        logger = UnbufferedLogger(self.path, DEBUG=True)
        logger.startFunc('start')
        logger.endFunc('end')
        with patch.object(implementation.psutil, 'virtual_memory', return_value=Mock(total=1024, available=512, percent=50)), patch.object(implementation.psutil, 'swap_memory', return_value=Mock(percent=0)), patch.object(implementation.psutil, 'cpu_count', return_value=4), patch.object(implementation.psutil, 'cpu_freq', return_value=Mock(current=1000)), patch.object(implementation.os.path, 'exists', return_value=True), patch('builtins.open', unittest.mock.mock_open(read_data='wireless data\n')):
            logger.machineInfo()
        self.assertIn('wireless data', self.path.read_text())

    def test_empty_trace_messages_use_caller_name(self):
        logger = UnbufferedLogger(self.path, DEBUG=True)
        logger.startFunc('')
        logger.endFunc('')
        contents = self.path.read_text()
        self.assertIn('test_empty_trace_messages_use_caller_name>', contents)
        self.assertIn('test_empty_trace_messages_use_caller_name<', contents)

    def test_caller_fields_and_trace_markers(self):
        logger = UnbufferedLogger(self.path, DEBUG=True)
        records = []
        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record)
        handler = Capture()
        self.log.addHandler(handler)

        def caller():
            logger.info('ordinary')
            logger.startFunc('explicit')
            logger.endFunc('explicit')

        caller()
        ordinary, start, end = records
        self.assertEqual(ordinary.funcName, 'caller')
        self.assertEqual(ordinary.pathname, __file__)
        self.assertEqual(ordinary.filename, Path(__file__).name)
        self.assertEqual(ordinary.levelname, 'INFO')
        self.assertRegex(start.msg, r'^_+explicit>+$')
        self.assertEqual(end.msg, start.msg.replace('>', '<'))
        self.assertEqual(start.levelname, 'DEBUG')
        self.assertEqual(end.levelname, 'DEBUG')
