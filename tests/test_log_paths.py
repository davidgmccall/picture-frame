import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pictureframe.log_paths import fallback_log_path


class LogPathTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {'XDG_STATE_HOME': str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def test_private_file(self):
        path = Path(fallback_log_path('frame.log'))
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_text('keep')
        self.assertEqual(fallback_log_path('frame.log'), str(path))
        self.assertEqual(path.read_text(), 'keep')

    def test_default(self):
        with patch.dict(os.environ, {'XDG_STATE_HOME': 'relative'}), patch('pathlib.Path.home', return_value=self.root):
            self.assertEqual(fallback_log_path('frame.log'), str(self.root / '.local/state/picture-frame/frame.log'))

    def test_directory_symlink(self):
        (self.root / 'picture-frame').symlink_to(self.root)
        with self.assertRaises(PermissionError):
            fallback_log_path('frame.log')

    def test_file_symlink(self):
        path = Path(fallback_log_path('frame.log'))
        path.unlink()
        path.symlink_to(self.root / 'target')
        with self.assertRaises(OSError):
            fallback_log_path('frame.log')

    def test_fifo_and_hardlink(self):
        path = Path(fallback_log_path('frame.log'))
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises(OSError):
            fallback_log_path('frame.log')
        path.unlink()
        path.touch()
        os.link(path, self.root / 'other')
        with self.assertRaises(PermissionError):
            fallback_log_path('frame.log')
