import io
import os
import shutil
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from pictureframe import web_server


class WebTests(unittest.TestCase):
    def test_write(self):
        stream = Mock()
        self.assertTrue(web_server.write_message(stream, 'restart\n'))
        stream.write.assert_called_once_with('restart\n')
        stream.flush.assert_called_once_with()

    def test_write_real_pipe(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, 'rb', buffering=0) as stream, \
                io.TextIOWrapper(os.fdopen(writer, 'wb', buffering=0),
                                 encoding='utf-8', write_through=True) as output:
            os.set_blocking(reader, False)
            self.assertTrue(web_server.write_message(output, '/next\nCafé\n'))
            self.assertEqual(web_server.read_message(stream), '/next')
            self.assertEqual(web_server.read_message(stream), 'Café')
            self.assertIsNone(web_server.read_message(stream))
            stream.close()
            self.assertFalse(web_server.write_message(output, '/last\n'))

    def test_broken_pipe(self):
        stream = Mock()
        stream.write.side_effect = BrokenPipeError
        self.assertFalse(web_server.write_message(stream, 'restart\n'))
        stream.flush.assert_not_called()

    def test_closed_pipe(self):
        stream = io.StringIO()
        stream.close()
        self.assertFalse(web_server.write_message(stream, 'restart\n'))

    def test_pipe_closed_during_flush(self):
        stream = Mock(closed=False)
        def close_and_fail():
            stream.closed = True
            raise ValueError('I/O operation on closed file.')
        stream.flush.side_effect = close_and_fail
        self.assertFalse(web_server.write_message(stream, 'restart\n'))
        stream.write.assert_called_once()

    def test_unexpected_write_value_error(self):
        stream = Mock(closed=False)
        stream.write.side_effect = ValueError('unexpected')
        with self.assertRaises(ValueError):
            self.assertFalse(web_server.write_message(stream, 'restart\n'))

    def test_read(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, 'rb', buffering=0) as stream, os.fdopen(writer, 'wb', buffering=0) as output:
            os.set_blocking(reader, False)
            self.assertIsNone(web_server.read_message(stream))
            output.write(b'/ne')
            self.assertIsNone(web_server.read_message(stream))
            output.write(b'xt\n/last\nCaf\xc3')
            self.assertEqual(web_server.read_message(stream), '/next')
            self.assertEqual(web_server.read_message(stream), '/last')
            self.assertIsNone(web_server.read_message(stream))
            output.write(b'\xa9\n')
            self.assertEqual(web_server.read_message(stream), 'Café')
            output.close()
            self.assertIsNone(web_server.read_message(stream))
        self.assertIsNone(web_server.read_message(None))

    def test_eof_discards_incomplete_command(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, 'rb', buffering=0) as stream, os.fdopen(writer, 'wb', buffering=0) as output:
            os.set_blocking(reader, False)
            output.write(b'/next\n/r90')
            self.assertEqual(web_server.read_message(stream), '/next')
            self.assertIsNone(web_server.read_message(stream))
            self.assertEqual(stream._frame_pending, b'/r90')
            output.close()
            for _ in range(100):
                self.assertIsNone(web_server.read_message(stream))
                self.assertEqual(stream._frame_pending, b'')

    def test_oversized_messages(self):
        stream = io.BytesIO()
        chunks = [b'1234', b'56789', b'/next', b'\n/last\n',
                  b'123456789\n/r90\n', b'12345678\n', b'123456789', b'']
        with patch.object(web_server, 'MAX_MESSAGE_BYTES', 8), \
                patch.object(web_server.os, 'read', side_effect=chunks), \
                patch.object(stream, 'fileno', return_value=3), \
                self.assertLogs(web_server.__name__, level='WARNING') as logs:
            expected = [None, None, None, '/last', None, '/r90', '12345678', None, None]
            for value in expected:
                self.assertEqual(web_server.read_message(stream), value)
                self.assertLessEqual(len(stream._frame_pending), 8)
            self.assertFalse(stream._frame_discarding)
        self.assertEqual(len(logs.output), 3)

    def test_unexpected_read_error(self):
        stream = Mock(_frame_pending=b'')
        with patch.object(web_server.os, 'read', side_effect=OSError('unexpected')):
            with self.assertRaises(OSError):
                web_server.read_message(stream)

    @patch('pictureframe.web_server.requests.get')
    def test_health(self, get):
        response = get.return_value.__enter__.return_value
        for status in (200, 503):
            response.status_code = status
            self.assertEqual(web_server.server_healthy(), status == 200)
        get.assert_called_with('http://localhost:8000/', timeout=5)
        self.assertEqual(get.return_value.__exit__.call_count, 2)

    @patch('pictureframe.web_server.shutil.which', return_value='/opt/node/bin/node')
    @patch('pictureframe.web_server.os.set_blocking')
    @patch('pictureframe.web_server.os.chdir')
    @patch('pictureframe.web_server.Popen')
    def test_start(self, popen, chdir, blocking, which):
        process = popen.return_value
        process.stdout.fileno.return_value = 3
        process.stderr.fileno.return_value = 4
        self.assertIs(web_server.start_server('/web'), process)
        which.assert_called_once_with('node')
        popen.assert_called_once_with(
            ['/opt/node/bin/node', 'frameweb.js'],
            stdin=web_server.PIPE, stdout=web_server.PIPE, stderr=web_server.PIPE,
            universal_newlines=True, bufsize=0, cwd='/web')
        chdir.assert_not_called()
        self.assertEqual(popen.call_args.kwargs['cwd'], '/web')
        self.assertEqual([c.args for c in blocking.call_args_list], [(3, False), (4, False)])

    @patch('pictureframe.web_server.shutil.which', return_value='/opt/node/bin/node')
    @patch('pictureframe.web_server.terminate_server')
    @patch('pictureframe.web_server.os.set_blocking', side_effect=OSError('pipe'))
    @patch('pictureframe.web_server.os.chdir')
    @patch('pictureframe.web_server.Popen')
    def test_start_failure_cleanup(self, popen, chdir, blocking, terminate, which):
        with self.assertRaises(OSError):
            web_server.start_server('/web')
        terminate.assert_called_once_with(popen.return_value)

    @patch('pictureframe.web_server.shutil.which', return_value=None)
    @patch('pictureframe.web_server.Popen')
    def test_missing_node(self, popen, which):
        with self.assertRaises(FileNotFoundError):
            web_server.start_server('/web')
        popen.assert_not_called()

    @unittest.skipUnless(shutil.which('node'), 'Node.js is not installed')
    def test_start_real_node_with_all_pipes(self):
        # Use an isolated fixture rather than starting the production web server.
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, 'frameweb.js').write_text(
                "process.stdin.once('data', data => {"
                "process.stdout.write(data); process.stderr.write('ready\\n');"
                "process.stdin.pause(); });", encoding='utf-8')
            process = web_server.start_server(directory)
            try:
                for stream in (process.stdin, process.stdout, process.stderr):
                    self.assertIsNotNone(stream)
                self.assertFalse(os.get_blocking(process.stdout.fileno()))
                self.assertFalse(os.get_blocking(process.stderr.fileno()))
                self.assertTrue(web_server.write_message(process.stdin, '/next\n'))
                process.stdin.close()
                self.assertEqual(process.wait(timeout=5), 0)
                self.assertEqual(web_server.read_message(process.stdout), '/next')
                self.assertEqual(web_server.read_message(process.stderr), 'ready')
            finally:
                web_server.terminate_server(process)
