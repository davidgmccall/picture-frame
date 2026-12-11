"""Verify scanner exit status and cleanup on exhausted contention."""
import ast
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import time
import unittest
from unittest.mock import Mock


class ScannerFailureTests(unittest.TestCase):
    def run_scan(self, error=None, stage='_scan_files'):
        source = Path(__file__).resolve().parents[1] / 'picturesDB5.py'
        nodes = [n for n in ast.parse(source.read_text()).body
                 if getattr(n, 'name', '') in ('_scan_catalog', 'is_catalog_locked')]
        log = Mock()
        closed = []
        @contextmanager
        def connections(_):
            try:
                yield Mock()
            finally:
                closed.append(True)
        ns = dict(sqlite3=sqlite3, time=time, os=Mock(), signal=Mock(),
                  photo_scanner=Mock(), UnbufferedLogger=Mock(return_value=log),
                  _scanner_connections=connections, _scan_files=Mock(return_value=1),
                  _finish_scan=Mock(), _publish_scan_availability=Mock())
        ns['os'].path.exists.return_value = True
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), ns)
        settings = dict.fromkeys(('ALSO_STDOUT DB_LOG_FILE DB_LOAD_OLD_JSON DEBUG EXCLUDE_FILE FRAME_DB FRAME_FILE IMPORT_DIR LOCAL_DIR STARTEND SCAN_EXTS TRACE').split(), '')
        if error:
            ns[stage].side_effect = error
        try:
            result = ns['_scan_catalog'](settings, None)
        finally:
            self.assertEqual(closed, [True])
        return result, log, ns

    def test_lock_failure(self):
        error = sqlite3.OperationalError('database is locked')
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        for stage, label in (('_scan_files', 'scan photographs'), ('_finish_scan', 'finish catalog'), ('_publish_scan_availability', 'publish availability')):
            with self.subTest(stage=stage):
                result, log, ns = self.run_scan(error, stage)
                self.assertEqual(result, 1)
                self.assertEqual(log.error.call_args.args[1], label)
                log.info.assert_called_with('Done(1)')
                if stage == '_scan_files':
                    ns['_finish_scan'].assert_not_called()

    def test_unexpected_error_propagates(self):
        with self.assertRaisesRegex(sqlite3.OperationalError, 'no such table'):
            self.run_scan(sqlite3.OperationalError('no such table'))

    def test_success(self):
        result, log, _ = self.run_scan()
        self.assertEqual(result, 0)
        log.info.assert_called_with('Done(0)')
