"""Exercise real database utilities without production services or files."""
from contextlib import closing
from pictureframe import push_notifications
import datetime
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


from test_support import load_database, temporary_root


class DatabaseUtilityTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()

    def test_missing_xmp_dependency(self):
        import builtins
        import io
        from contextlib import redirect_stderr

        original_import = builtins.__import__
        for error in (ImportError("libxmp missing"), OSError("libexempi missing")):
            with self.subTest(error=type(error).__name__):
                def import_without_xmp(name, *args, error=error, **kwargs):
                    if name == "libxmp.utils":
                        raise error
                    return original_import(name, *args, **kwargs)

                with patch("builtins.__import__", side_effect=import_without_xmp):
                    db = load_database()
                self.assertIsNone(db.file_to_dict)
                with patch.object(db, "load_config") as config, redirect_stderr(io.StringIO()) as stderr:
                    self.assertEqual(db.main(), 1)
                config.assert_not_called()
                self.assertIn("Picture scanning unavailable", stderr.getvalue())
                self.assertIn("libexempi", stderr.getvalue())
                self.assertEqual(db.adapt_date(datetime.date(2025, 1, 2)),
                                 "2025-01-02 00:00:00")

    def test_exception_reporting(self):
        db = load_database(mock_exceptions=False)
        db.logger = Mock()
        error = OSError("database unavailable")
        with patch.object(push_notifications, "push_message") as push:
            db.log_exception(error, "opening database", push_over=False)
            push.assert_not_called()
            db.logger.error.assert_called_once_with("opening database")
            db.logger.exception.assert_called_once_with(
                error, exc_info=(OSError, error, None))
            db.log_exception(error)
            push.assert_called_once()
            self.assertIn("OSError: database unavailable", push.call_args.args[0])
            self.assertIn(db.HOSTNAME, push.call_args.args[0])
            self.assertEqual(db.logger.exception.call_count, 2)

    def test_notification_token_configuration(self):
        db = load_database(mock_exceptions=False)
        for environment, expected in (({}, None), ({'PUSHOVER_DB_APP_TOKEN': ''}, None),
                                      ({'PUSHOVER_DB_APP_TOKEN': 'test-app'}, 'test-app')):
            with self.subTest(environment=environment), patch.dict('os.environ', environment, clear=True), patch.object(push_notifications, 'push_message') as push:
                db = load_database(mock_exceptions=False)
                db.log_exception(OSError('test'))
                push.assert_called_once()
                self.assertEqual(push.call_args.kwargs, {'app_token': expected})

    def test_adapters(self):
        d = datetime.date(2025, 1, 2)
        dt = datetime.datetime(2025, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)
        self.assertEqual(self.db.adapt_date(d), '2025-01-02 00:00:00')
        self.assertEqual(self.db.adapt_datetime(dt), '2025-01-02 03:04:05')
        self.assertEqual(self.db.convert_datetime(bytearray(b'2025-01-02 03:04:05.9')), dt.replace(tzinfo=None))
        self.assertEqual(self.db.convert_datetime(1.9), datetime.datetime.fromtimestamp(1))
        self.assertEqual(self.db.convert_datetime(b'unknown'), b'unknown')
        self.assertIsNone(self.db.convert_datetime(None))

    def test_datetime_legacy_formats(self):
        expected = datetime.datetime(2024, 2, 29, 12, 34, 56)
        for value in (b'2024-02-29 12:34:56', b'2024-02-29 12:34:56.123+00:00'):
            self.assertEqual(self.db.convert_datetime(value), expected)
        for value in (b'2023-02-29 12:34:56', b'prefix 2024-02-29 12:34:56', b'2024-02-29 12:34:56+00:00'):
            with self.assertRaises(ValueError):
                self.db.convert_datetime(value)
        self.assertEqual(self.db.convert_datetime(b'2024-02-29T12:34:56'), b'2024-02-29T12:34:56')

    def test_cursor_wrapper(self):
        cursor = Mock()
        wrapper = self.db.CursorWrapper(cursor)
        wrapper.execute('select 1')
        cursor.execute.assert_called_with('select 1')
        wrapper.execute('select ?', (1,))
        cursor.execute.assert_called_with('select ?', (1,))
        self.assertIs(wrapper.fetchone(), cursor.fetchone.return_value)
        self.assertIs(wrapper.fetchall(), cursor.fetchall.return_value)
        with wrapper as entered:
            self.assertIs(entered, cursor)
        cursor.close.assert_called_once()

    def test_catalog_lock_detection_and_nonblocking_recovery_probe(self):
        db = load_database(mock_exceptions=False)
        catalog = temporary_root(self) / "catalog.db"
        with closing(sqlite3.connect(catalog)) as writer:
            writer.execute("CREATE TABLE example(id INTEGER)")
            writer.execute("BEGIN EXCLUSIVE")
            with self.assertRaises(sqlite3.OperationalError) as raised:
                db.check_catalog_readable(catalog)
            self.assertTrue(db.is_catalog_locked(raised.exception))
            with patch.object(db._exception_reporter, "report") as report:
                token = db.display_handles_catalog_locks.set(True)
                try:
                    db.log_exception(raised.exception)
                    report.assert_not_called()
                    unrelated = sqlite3.OperationalError("no such table")
                    db.log_exception(unrelated)
                    self.assertIs(report.call_args.args[0], unrelated)
                finally:
                    db.display_handles_catalog_locks.reset(token)
                db.log_exception(raised.exception)
                self.assertIs(report.call_args.args[0], raised.exception)
            writer.rollback()
            db.check_catalog_readable(catalog)

    def test_connection_and_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'test.db')
            with self.db.Connection(path, copy=False, import_db=False) as conn:
                conn.execute('insert into person(name) values (?)', ('Alice',))
                self.assertEqual(conn.fetchone('select name from person where name=?', ('Alice',))[0], 'Alice')
                self.assertEqual(len(conn.fetchall('select * from person')), 1)
                conn.commit()
            self.assertEqual(self.db.fetchone(path, 'select name from person')[0], 'Alice')
            self.assertEqual(len(self.db.get_people(path)), 1)
            self.assertEqual(self.db.get_groups(path), [])

    def test_commit_retry_and_failure(self):
        conn = self.db.Connection.__new__(self.db.Connection)
        conn.conn = Mock()
        error = sqlite3.OperationalError('locked')
        conn.conn.execute.side_effect = [error, None, None]
        with patch.object(self.db.time, 'sleep') as sleep:
            conn.commit('select 1', tries=2)
        sleep.assert_called_once_with(0.1)
        conn.conn.rollback.assert_not_called()
        conn.conn.commit.assert_called_once()
        conn.conn.execute.side_effect = error
        with self.assertRaises(sqlite3.OperationalError):
            conn.commit(tries=1)
        self.db.log_exception.assert_called_once_with(error)

    def test_commit_zero_attempts_and_parameter_forwarding(self):
        conn = self.db.Connection.__new__(self.db.Connection)
        conn.conn = Mock()
        conn.commit(tries=0)
        conn.conn.execute.assert_not_called()
        conn.conn.commit.assert_not_called()
        conn.commit('select ?', (42,), tries=1)
        self.assertEqual(conn.conn.execute.call_args_list,
                         [unittest.mock.call('begin'), unittest.mock.call('select ?', (42,))])
        conn.conn.commit.assert_called_once()

    def test_real_lock_contention_rolls_back_before_retry(self):
        db = self.db
        root = temporary_root(self)
        path = str(root / 'locked.db')
        with db.Connection(path, copy=False, import_db=False, timeout=0) as conn, \
             closing(sqlite3.connect(path, timeout=0)) as blocker:
            blocker.execute('BEGIN IMMEDIATE')
            blocker.execute("insert into person(name) values ('uncommitted')")
            trace = []
            conn.conn.set_trace_callback(trace.append)

            def release_lock(delay):
                self.assertEqual(delay, 0.1)
                self.assertFalse(conn.conn.in_transaction)
                self.assertEqual(trace[-1].upper(), 'ROLLBACK')
                blocker.rollback()

            with patch.object(db.time, 'sleep', side_effect=release_lock) as sleep:
                conn.commit('insert into person(name) values (?)', ('committed',), tries=2)
            conn.conn.set_trace_callback(None)
            sleep.assert_called_once_with(0.1)
            self.assertEqual([sql.upper() for sql in trace], [
                'BEGIN', "INSERT INTO PERSON(NAME) VALUES ('COMMITTED')", 'ROLLBACK',
                'BEGIN', "INSERT INTO PERSON(NAME) VALUES ('COMMITTED')", 'COMMIT'])
            self.assertEqual([row[0] for row in conn.fetchall('select name from person')], ['committed'])
        db.log_exception.assert_not_called()

    def test_explicit_batch_precedence_and_commit_failure(self):
        db = self.db
        conn = db.Connection.__new__(db.Connection)
        conn.conn = Mock()
        # Explicit empty batch overrides both the many flag and the query.
        conn.commit('unused', (42,), many=True, statements=())
        conn.conn.execute.assert_called_once_with('begin')
        conn.conn.executemany.assert_not_called()
        conn.conn.commit.assert_called_once_with()
        conn.conn.reset_mock()
        failure = sqlite3.OperationalError('locked in text but not in error code')
        failure.sqlite_errorcode = sqlite3.SQLITE_READONLY
        conn.conn.commit.side_effect = failure
        with patch.object(db.time, 'sleep') as sleep, self.assertRaises(sqlite3.OperationalError) as caught:
            conn.commit('select 1', tries=3)
        self.assertIs(caught.exception, failure)
        self.assertEqual(conn.conn.method_calls, [
            unittest.mock.call.execute('begin'), unittest.mock.call.execute('select 1'),
            unittest.mock.call.commit(), unittest.mock.call.rollback()])
        sleep.assert_not_called()
        db.log_exception.assert_called_once_with(failure)

    def test_copy_success_and_failure(self):
        self.db.logger = Mock()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            dest = Path(directory) / 'dest'
            with closing(sqlite3.connect(source)) as conn, conn:
                conn.execute('create table pictures(id, path, timestamp, year, month, day, rotation, show, lastShownTS)')
                conn.execute('create table grp_name(id, name)')
                conn.execute('create table person(id, name)')
                conn.execute('create table people(id, person_id, picture_id)')
                conn.execute('create table groups(id, group_id, person_id)')
                conn.execute("insert into pictures(path, rotation, show) values ('picture', 0, 1)")
            with patch.object(push_notifications, 'push_message') as notify:
                self.db.copy(source, dest)
                with closing(sqlite3.connect(dest)) as conn:
                    self.assertEqual(conn.execute('select path from pictures').fetchone(), ('picture',))
                original = dest.read_bytes()
                with closing(sqlite3.connect(source)) as conn, conn:
                    conn.execute('drop table groups')
                self.db.copy(source, dest)
                self.assertEqual(dest.read_bytes(), original)
                self.db.log_exception.assert_called_once()
                self.db.log_exception.reset_mock()
                source.write_bytes(b'corrupt')
                self.db.copy(source, dest)
                self.assertEqual(dest.read_bytes(), original)
                self.db.log_exception.reset_mock()
                notify.assert_not_called()
                self.db.copy(source.with_name('missing'), dest)
                notify.assert_not_called()
                self.db.log_exception.assert_called_once()

    def test_integrity_rejection(self):
        connection = Mock()
        connection.execute.return_value.fetchall.return_value = [("damaged",)]
        with self.assertRaises(sqlite3.DatabaseError):
            self.db._verify_integrity(connection)

    def test_copy_notification_failure(self):
        db = self.db
        db.logger = Mock()
        db.log_exception.side_effect = lambda error, **kw: db._exception_reporter.report(
            error, logger=db.logger, hostname='host', filename='db', **kw)
        with patch.object(db.sqlite3, 'connect', side_effect=OSError('missing')), \
             patch.object(push_notifications, 'push_message', side_effect=OSError('offline')):
            db.copy('source', 'dest')
        db.logger.exception.assert_called_with('Unable to send exception notification')

    def test_assign_people(self):
        self.db.logger = Mock()
        self.db.assign_people(['Alice', 'Bob'])
        self.assertEqual(self.db.PEOPLE, ("Alice", "Bob"))
        self.db.assign_people([])
        self.assertEqual(self.db.PEOPLE, ())

    def test_copy_committed_wal_snapshot(self):
        root = temporary_root(self)
        source, dest = root / 'source.db', root / 'dest.db'
        with self.db.Connection(str(source), copy=False, import_db=False):
            pass
        with closing(sqlite3.connect(source)) as writer:
            self.assertEqual(writer.execute('pragma journal_mode=wal').fetchone()[0], 'wal')
            writer.execute('pragma wal_autocheckpoint=0')
            writer.execute("insert into pictures(path, rotation, show) values ('committed', 90, 1)")
            writer.commit()
            writer.execute("insert into pictures(path, rotation, show) values ('pending', 0, 1)")
            self.assertTrue(Path(str(source) + '-wal').exists())
            self.db.copy(source, dest)
            with closing(sqlite3.connect(dest)) as snapshot:
                self.assertEqual(snapshot.execute('pragma integrity_check').fetchall(), [('ok',)])
                self.assertEqual(snapshot.execute('select path, rotation, show from pictures').fetchall(),
                                 [('committed', 90, 1)])
            self.assertTrue(writer.in_transaction)
            writer.rollback()
            self.assertEqual(writer.execute('select path from pictures').fetchall(), [('committed',)])
        self.db.log_exception.assert_not_called()
        self.assertFalse(list(root.glob('picture-copy-*')))
