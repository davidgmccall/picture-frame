"""Exercise actual scanner definitions and lazy connection helper with private SQLite catalogs."""
import ast
from contextlib import contextmanager, closing
from contextvars import ContextVar
import datetime
import fcntl
import importlib.util
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch


ROOT = Path(os.environ.get('DB8B1_ROOT', Path(__file__).resolve().parents[1]))
SOURCE = Path(os.environ.get('DB8B1_SOURCE', ROOT / 'picturesDB5.py'))


def load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScannerReuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='db8b1-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = str(self.root / 'catalog.db')
        self.gate_path = self.root / 'gate'
        self.gate_path.mkdir(mode=0o700)
        self.gate = load_file('pictureframe.sync_interlock', ROOT / 'pictureframe/sync_interlock.py')
        self.helper = load_file('scanner_helper_for_tests', ROOT / 'pictureframe/photo_scanner.py')
        self.gate._directory = lambda: self.gate_path
        package = types.ModuleType('pictureframe')
        package.__path__ = []
        package.sync_interlock = self.gate
        self.modules = patch.dict(sys.modules, {'pictureframe': package, 'pictureframe.sync_interlock': self.gate})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.tree = ast.parse(SOURCE.read_text())
        names = {'Connection', 'CursorWrapper', 'is_catalog_locked', '_gui_catalog_context',
                 '_is_retryable_lock_error', '_scanner_connections', '_scan_files',
                 '_store_scanned_picture', '_resolve_legacy_scan_path', '_sync_scan_people'}
        nodes = [n for n in self.tree.body if getattr(n, 'name', None) in names]
        self.assertEqual({n.name for n in nodes}, names)
        self.ns = dict(sqlite3=sqlite3, time=time, os=os, re=re, threading=threading,
                       contextmanager=contextmanager, closing=closing, ContextVar=ContextVar,
                       display_handles_catalog_locks=ContextVar('gui', default=False),
                       photo_scanner=self.helper, IMPORT_DIR='legacy-transfer', HOSTNAME='test',
                       logger=Mock(), log_exception=Mock())
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), 'exec'), self.ns)
        self.cls = self.ns['Connection']
        self.opens = []
        self.hooks = []
        self.schema_checks = []
        original = self.cls._schema_ready
        def schema(conn):
            self.schema_checks.append(conn)
            return original(conn)
        self.cls._schema_ready = schema
        self.cls._import_or_backup = lambda conn, imp, copy: self.hooks.append((imp, copy))
        def connect(*args, **kwargs):
            result = self.cls(*args, **kwargs)
            self.opens.append(result)
            return result
        self.ns['Connection'] = connect

    def fence(self):
        self.gate.block_legacy()

    def assert_closed(self, conn):
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.conn.execute('SELECT 1')

    def test_blocked_legacy_reuses_one_connection(self):
        self.fence()
        with self.ns['_scanner_connections'](self.path) as get:
            self.assertEqual(self.opens, [])
            with get() as first:
                first.execute('INSERT INTO person(name) VALUES (?)', ('A',))
            with get() as second:
                self.assertIs(first, second)
                self.assertEqual(second.fetchone('SELECT name FROM person')[0], 'A')
                self.assertFalse(second.conn.in_transaction)
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(len(self.schema_checks), 1)
        self.assertEqual(self.hooks, [(False, False)])
        self.assert_closed(first)

    def test_legacy_allowed_preserves_per_open_behavior(self):
        with self.ns['_scanner_connections'](self.path) as get:
            with get() as first:
                pass
            self.assert_closed(first)
            with get() as second:
                self.assertIsNot(first, second)
        self.assert_closed(second)
        self.assertEqual(self.hooks, [(True, True)] * 2)
        self.assertEqual(len(self.schema_checks), 2)

    def test_no_import_directory_reuses_without_gate_access(self):
        self.ns['IMPORT_DIR'] = None
        with patch.object(self.gate, 'legacy_access', side_effect=AssertionError('unexpected gate access')):
            with self.ns['_scanner_connections'](self.path) as get:
                with get() as first, get() as second:
                    self.assertIs(first, second)
        self.assertEqual(self.hooks, [(False, False)])

    def test_exclusive_gate_denial_never_attempts_legacy(self):
        with self.gate.exclusive_cutover():
            with self.ns['_scanner_connections'](self.path) as get:
                with get() as first, get() as second:
                    self.assertIs(first, second)
        self.assertEqual(self.hooks, [(False, False)])

    def test_gate_failure_does_not_open_catalog(self):
        with patch.object(self.gate, 'legacy_access', side_effect=OSError('gate failure')):
            with self.assertRaises(OSError):
                self.ns['_scanner_connections'](self.path)
        self.assertEqual(self.opens, [])
        self.assertFalse(Path(self.path).exists())

    def test_empty_scan_remains_lazy(self):
        self.fence()
        with self.ns['_scanner_connections'](self.path):
            pass
        self.assertEqual(self.opens, [])
        self.assertFalse(Path(self.path).exists())

    def test_shared_connection_closed_on_exception(self):
        self.fence()
        with self.assertRaisesRegex(RuntimeError, 'failure'):
            with self.ns['_scanner_connections'](self.path) as get:
                with get() as conn:
                    conn.conn.execute('BEGIN')
                    conn.conn.execute("INSERT INTO person(name) VALUES ('uncommitted')")
                    raise RuntimeError('failure')
        self.assert_closed(conn)
        with closing(sqlite3.connect(self.path)) as check:
            self.assertEqual(check.execute('SELECT count(*) FROM person').fetchone()[0], 0)

    def test_actual_scan_loop_reuses_and_leaves_no_transaction_during_metadata(self):
        self.fence()
        local = str(self.root) + '/'
        files = [local + f'photo-{i}.jpg' for i in range(20)]
        self.ns['find_files'] = lambda *_: iter(files)
        def metadata(_):
            for conn in self.opens:
                self.assertFalse(conn.conn.in_transaction)
            return {}
        self.ns.update(file_to_dict=metadata, _scan_person_names=lambda *_: ['Alice'],
                       get_time_info=lambda *_: (2026, 12, 9, '2026-12-09 00:00:00'))
        old = {'doNotShow': {}, 'rotate': {}}
        with self.ns['_scanner_connections'](self.path) as get:
            self.assertEqual(self.ns['_scan_files'](local, re.compile(r'.*\.jpg$'), old, get, None), 20)
            with get() as conn:
                conn.execute('UPDATE pictures SET rotation=90, show=0 WHERE path=?', ('photo-0.jpg',))
            self.assertEqual(self.ns['_scan_files'](local, re.compile(r'.*\.jpg$'), old, get, None), 20)
            with get() as conn:
                self.assertEqual(conn.fetchone('SELECT count(*) FROM pictures')[0], 20)
                self.assertEqual(tuple(conn.fetchone('SELECT rotation,show FROM pictures WHERE path=?', ('photo-0.jpg',))), (90, 0))
                self.assertEqual(conn.fetchone('SELECT count(*) FROM people')[0], 20)
                self.assertFalse(conn.conn.in_transaction)
                # A separate writer can commit while the shared connection is idle.
                with closing(sqlite3.connect(self.path, timeout=0)) as other:
                    other.execute('UPDATE pictures SET rotation=180 WHERE path=?', ('photo-1.jpg',))
                    other.commit()
                self.assertEqual(conn.fetchone('SELECT rotation FROM pictures WHERE path=?', ('photo-1.jpg',))[0], 180)
        self.assertEqual(len(self.opens), 1)
        self.assertEqual(len(self.schema_checks), 1)
        self.assert_closed(conn)

    def test_production_entry_uses_new_helper(self):
        scan = next(n for n in self.tree.body if getattr(n, 'name', '') == '_scan_catalog')
        calls = [n for n in ast.walk(scan) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == '_scanner_connections']
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args[0].id, 'frame_db')


if __name__ == '__main__':
    unittest.main(verbosity=2)
