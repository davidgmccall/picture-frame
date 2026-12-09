"""Real process-lock regression tests; usable with the repository test fixtures."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# Child uses an independent process and a real POSIX advisory lock.
HOLDER = '''import fcntl, sys
with open(sys.argv[1], 'a+b') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print('held', flush=True)
    sys.stdin.read()
'''


class LockChecks(unittest.TestCase):
    def setUp(self):
        from test_support import load_database
        self.db = load_database()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'catalog.db'

    def test_separate_process_and_alias(self):
        self.path.touch()
        alias = self.path.with_name('alias.db')
        alias.symlink_to(self.path)
        lock_path = str(self.path) + '.scan.lock'
        with subprocess.Popen([sys.executable, '-c', HOLDER, lock_path],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), 'held')
                with self.db.scanner_process_lock(alias) as acquired:
                    self.assertFalse(acquired)
                with self.db.scanner_process_lock(self.path.with_name('other.db')) as acquired:
                    self.assertTrue(acquired)
            finally:
                child.terminate()
                child.wait(timeout=5)
        with self.db.scanner_process_lock(alias) as acquired:
            self.assertTrue(acquired)
        self.assertTrue(Path(lock_path).exists())
        self.assertEqual(self.path.read_bytes(), b'')

    def test_release_after_exception(self):
        with self.assertRaisesRegex(RuntimeError, 'scan failed'):
            with self.db.scanner_process_lock(self.path) as acquired:
                self.assertTrue(acquired)
                raise RuntimeError('scan failed')
        with self.db.scanner_process_lock(self.path) as acquired:
            self.assertTrue(acquired)

    def test_main_skips_before_scan_and_runs_when_free(self):
        settings = {'FRAME_DB': str(self.path)}
        stderr = io.StringIO()
        with patch.object(self.db, 'load_config', return_value={self.db.HOSTNAME: settings}), \
             patch.object(self.db, '_person_name_rules', return_value=()), \
             patch.object(self.db, '_scan_catalog', return_value=7) as scan, redirect_stderr(stderr):
            with self.db.scanner_process_lock(self.path):
                self.assertEqual(self.db.main(), 0)
                scan.assert_not_called()
            self.assertIn('another scanner holds', stderr.getvalue())
            self.assertEqual(self.db.main(), 7)
            scan.assert_called_once_with(settings, ())

    def test_lock_io_failure_is_not_a_skip(self):
        with self.assertRaises(FileNotFoundError):
            with self.db.scanner_process_lock(self.path.parent / 'missing' / 'catalog.db'):
                self.fail('must not scan without lock')
