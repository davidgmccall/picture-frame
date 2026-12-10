"""Diagnose DB8c contention using disposable catalogs and real worker calls."""
from collections import Counter
from contextlib import ExitStack, closing
from functools import wraps
import json
import sqlite3
import time
import unittest
from unittest.mock import patch

import test_scanner_stress as stress
from pictureframe import sync_consumer as sc, sync_delivery as sd, sync_registry as sr


def category(exc):
    code = getattr(exc, 'sqlite_errorcode', None)
    if isinstance(exc, sqlite3.Error) and code is not None:
        if code & 255 == sqlite3.SQLITE_BUSY:
            return 'sqlite_busy'
        if code & 255 == sqlite3.SQLITE_LOCKED:
            return 'sqlite_locked'
        return 'sqlite_error_' + str(code)
    return type(exc).__name__


class Diagnostics:
    def __init__(self):
        self.errors = Counter()
        self.calls = Counter()
        self.transactions = Counter()
        self.slowest = {}

    def instrument(self, stack):
        for module, name in ((sr, 'reconcile'), (sd, 'deliver_pending'),
                             (sc, 'consume_message'), (sd, 'publish_receipt')):
            stack.enter_context(patch.object(module, name, self.wrap(name, getattr(module, name))))

    def wrap(self, stage, original):
        @wraps(original)
        def call(conn, *args, **kwargs):
            self.calls[stage] += 1
            def trace(sql):
                if sql.lstrip().upper().startswith('BEGIN'):
                    self.transactions[stage] += 1
            # The DB8c worker uses fresh connections without trace callbacks.
            conn.set_trace_callback(trace)
            start = time.perf_counter()
            try:
                result = original(conn, *args, **kwargs)
                if stage == 'deliver_pending':
                    self.errors['deliver_pending:returned_transport_error'] += len(result['errors'])
                return result
            except Exception as exc:
                self.errors[stage + ':' + category(exc)] += 1
                raise
            finally:
                self.slowest[stage] = max(self.slowest.get(stage, 0), time.perf_counter() - start)
                conn.set_trace_callback(None)
        return call

    def report(self, label):
        print('DB8c.1a ' + label + ': ' + json.dumps(dict(
            calls=dict(self.calls), begin_attempts=dict(self.transactions),
            errors=dict(self.errors), max_ms={k: round(v*1000, 3) for k,v in self.slowest.items()}),
            sort_keys=True), flush=True)


class ContentionDiagnosticsTests(unittest.TestCase):
    def exercise(self, delay):
        case = stress.ScannerStressTests('test_concurrent_scanner_display_and_worker')
        diag = Diagnostics()
        original_load = case.load_scanner
        def load():
            original_load()
            original_store = case.ns['_store_scanned_picture']
            def store(*args):
                # Override the actual production pacing, never stack delays.
                return original_store(*args, write_pause=delay)
            case.ns['_store_scanned_picture'] = store
        with patch.object(case, 'load_scanner', load), ExitStack() as stack:
            diag.instrument(stack)
            try:
                case.debug()
            finally:
                case.doCleanups()
        diag.report(f'actual scanner write pause={delay*1000:.0f}ms')
        self.assertGreater(diag.calls['consume_message'], 0)
        self.assertGreater(diag.calls['publish_receipt'], 0)
        self.assertGreater(diag.transactions['consume_message'], 0)

    def test_original_concurrent_workload_with_error_breakdown(self):
        self.exercise(0)

    def test_experimental_post_transaction_pacing(self):
        self.exercise(.008)

    def test_idle_and_duplicate_transaction_cost(self):
        case = stress.ScannerStressTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        peer = case.root/'peer'/'catalog.db'
        case.seed(case.catalog, 2)
        case.seed(peer, 2)
        a = case.worker(case.catalog, 'a')
        b = case.worker(peer, 'b')
        with closing(sqlite3.connect(case.catalog)) as conn:
            conn.row_factory = sqlite3.Row
            stress.se.edit_picture(conn, a.settings, 1, 'show', False)
        a.cycle(); b.cycle(); a.cycle()
        with closing(sqlite3.connect(case.catalog)) as conn:
            self.assertEqual(sd.status(conn, sender='a')['acknowledged'], 1)
        diag = Diagnostics()
        with ExitStack() as stack:
            diag.instrument(stack)
            for _ in range(3):
                for worker in (a,b):
                    result = worker.cycle()
                    self.assertEqual(result['errors'], 0)
                    self.assertEqual(result['applied'], 0)
        diag.report('six idle/duplicate cycles')
        self.assertEqual(diag.calls['reconcile'], 6)
        self.assertEqual(diag.transactions['reconcile'], 0)
        self.assertEqual(diag.calls['consume_message'], 3)
        self.assertEqual(diag.transactions['consume_message'], 0)
        self.assertEqual(diag.transactions['deliver_pending'], 0)
        case.integrity(case.catalog); case.integrity(peer)

    def test_actual_busy_error_classification(self):
        case = stress.ScannerStressTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.seed(case.catalog, 2)
        worker = case.worker(case.catalog, 'a')
        # Force a real registry change; an unchanged roster now reads through a reserved writer.
        with closing(sqlite3.connect(case.catalog)) as conn, conn:
            conn.execute("DELETE FROM sync_host_registry WHERE hostname='b'")
        diag = Diagnostics()
        with closing(sqlite3.connect(case.catalog)) as blocker, ExitStack() as stack:
            blocker.execute('BEGIN IMMEDIATE')
            diag.instrument(stack)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    worker.cycle()
            finally:
                blocker.rollback()
            self.assertEqual(diag.errors['reconcile:sqlite_busy'], 1)
            self.assertEqual(worker.cycle()['errors'], 0)
        diag.report('induced busy and recovery')
        case.integrity(case.catalog)


if __name__ == '__main__':
    unittest.main(verbosity=2)
