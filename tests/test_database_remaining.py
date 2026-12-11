"""Regression tests for database failures and scanner metadata variants."""
import datetime
import os
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from test_support import load_database, temporary_root


class DatabaseRemainingTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.root = temporary_root(self)

    def test_connection_errors(self):
        db = self.db
        with self.assertRaises(sqlite3.OperationalError):
            db.Connection(str(self.root / 'absent' / 'db'))
        conn = db.Connection.__new__(db.Connection)
        conn.conn = Mock()
        error = sqlite3.OperationalError('failure')
        conn.conn.close.side_effect = error
        with self.assertRaises(sqlite3.OperationalError):
            conn.close()
        conn.conn.cursor.return_value.execute.side_effect = error
        with self.assertRaises(sqlite3.OperationalError):
            conn.select('invalid')
        conn.conn.cursor.return_value.close.assert_called_once()
        self.assertEqual(db.log_exception.call_count, 3)

    def test_failed_initialization_closes_connection(self):
        db = self.db
        for error in (ValueError('schema'), KeyboardInterrupt()):
            with self.subTest(error=error), patch.object(db.sqlite3, 'connect') as connect, patch.object(db.Connection, 'execute', side_effect=error):
                with self.assertRaises(type(error)) as caught:
                    db.Connection('unused')
                self.assertIs(caught.exception, error)
                connect.return_value.close.assert_called_once()

    def test_failed_cleanup_preserves_original_error(self):
        db = self.db
        with patch.object(db.sqlite3, 'connect') as connect, patch.object(db.Connection, 'execute', side_effect=ValueError('schema')):
            connect.return_value.close.side_effect = OSError('close')
            with self.assertRaisesRegex(ValueError, 'schema') as caught:
                db.Connection('unused')
            self.assertIn('Database cleanup failed: close', caught.exception.__notes__)

    def test_query_errors(self):
        db = self.db
        path = str(self.root / 'db')
        with db.Connection(path, detect_types=0, copy=False, import_db=False):
            pass
        with self.assertRaises(sqlite3.OperationalError):
            db.fetchall(path, 'select * from absent')
        with self.assertRaises(sqlite3.OperationalError):
            db.fetchone(path, 'select * from absent')
        with patch.object(db, 'Connection', side_effect=OSError('failure')):
            with self.assertRaises(OSError):
                db.update_rotation(path, 1, 90)
        self.assertGreaterEqual(db.log_exception.call_count, 3)

    def test_shared_read_update_lock_and_error_policy(self):
        db = self.db
        for operation in (lambda: db.fetchone('db', 'query'),
                          lambda: db.fetchall('db', 'query'),
                          lambda: db.update_rotation('db', 1, 90)):
            for failing_stage in ('enter', 'operation', 'exit'):
                with self.subTest(operation=operation, failing_stage=failing_stage):
                    self._assert_shared_error_policy(operation, failing_stage)

    def _assert_shared_error_policy(self, operation, failing_stage):
        db = self.db
        events = []
        failure = OSError(failing_stage)

        self_test = self

        class Lock:
            def acquire(self, *, blocking):
                self_test.assertTrue(blocking)
                events.append('lock')
                return True

            def release(self):
                events.append('unlock')

        class Connection:
            def __enter__(self):
                events.append('enter')
                if failing_stage == 'enter':
                    raise failure
                return self

            def __exit__(self, *args):
                events.append('exit')
                if failing_stage == 'exit':
                    raise failure

            def execute(self, *args):
                events.append('execute')
                if failing_stage == 'operation':
                    raise failure

            def fetchone(self, *args):
                events.append('fetch')
                if failing_stage == 'operation':
                    raise failure

            fetchall = fetchone

        with patch.object(db, '_database_lock', Lock()), \
             patch.object(db, 'Connection', return_value=Connection()), \
             patch.object(db, 'log_exception', side_effect=lambda exc: events.append(('log', exc))):
            with self.assertRaises(OSError) as caught:
                operation()
        self.assertIs(caught.exception, failure)
        self.assertEqual(events[:2], ['lock', 'enter'])
        self.assertEqual(events[-2:], [('log', failure), 'unlock'])
        self.assertEqual(events.count('exit'), int(failing_stage != 'enter'))
        if failing_stage != 'enter':
            self.assertEqual(events[-3], 'exit')

    def test_import_on_connect(self):
        db = self.db
        db.HOSTNAME = 'local'
        db.IMPORT_DIR = str(self.root)
        source = self.root / 'localpictures.import.db'
        with db.Connection(str(source), copy=False, import_db=False) as conn:
            conn.execute('insert into pictures(path,rotation,show) values (?,?,?)', ('a.jpg',90,1))
        with db.Connection(str(self.root / 'pictures.base.db')) as conn:
            self.assertEqual(tuple(conn.fetchone('select path,rotation from pictures')), ('a.jpg',90))
        self.assertFalse(source.exists())

    def test_import_single_extension_in_dotted_directory(self):
        db = self.db
        db.HOSTNAME = 'local'
        directory = self.root / 'incoming.backups'
        directory.mkdir()
        db.IMPORT_DIR = str(directory)
        source = directory / 'localpictures.import.db'
        with db.Connection(str(source), copy=False, import_db=False) as conn:
            conn.execute('insert into pictures(path,rotation,show) values (?,?,?)', ('b.jpg',180,1))
        with db.Connection(str(self.root / 'pictures.db')) as conn:
            self.assertEqual(tuple(conn.fetchone('select path,rotation from pictures')), ('b.jpg',180))
        self.assertFalse(source.exists())

    def test_import_precedence_and_connection_cleanup(self):
        db = self.db
        db.HOSTNAME = 'local'
        db.IMPORT_DIR = str(self.root)
        failure = OSError('import failure')
        with patch.object(db.sqlite3, 'connect') as connect, \
             patch.object(db.Connection, '_schema_ready', return_value=True), \
             patch.object(db.Connection, 'backup') as backup, \
             patch.object(db, 'merge_db', side_effect=failure) as merge:
            with self.assertRaises(OSError) as caught:
                db.Connection('pictures.base.db', copy=True, import_db=True)
            self.assertIs(caught.exception, failure)
            self.assertEqual(merge.call_args.args[1], str(self.root / 'localpictures.import.db'))
            connect.return_value.close.assert_called_once_with()
            backup.assert_not_called()
            db.log_exception.assert_called_once_with(failure)
            with db.Connection('pictures.base.db', import_db=False):
                backup.assert_called_once_with()
            merge.assert_called_once()

    def test_metadata_timestamp_precedence_and_fallback_boundaries(self):
        db = self.db
        path = self.root / '2025-01-02_03-04-05.jpg'
        path.touch()
        os.utime(path, (1700000000, 1700000000))
        fallback = datetime.datetime.fromtimestamp(1700000000)
        namespace = 'http://www.video/'
        field = 'video:DateTimeOriginal'
        exif = {'http://ns.adobe.com/exif/1.0/': [('exif:DateTimeOriginal', '2023-02-03T04:05:06')]}
        for values, expected, log_count in (
                ([], datetime.datetime(2023, 2, 3, 4, 5, 6), 0),
                (['2024:02:03T04:05'], datetime.datetime(2024, 2, 3, 4, 5), 0),
                (['2024-02-03T04:05:06.125'], datetime.datetime(2024, 2, 3, 4, 5, 6), 0),
                (['2024-02-03T04:05:06-07:00'], datetime.datetime(2024, 2, 3, 4, 5, 6), 0),
                (['2024-02-03T04:05:06', '2024-02-04T04:05:06'], fallback, 0),
                (['2024-99-99T04:05:06'], fallback, 1),
                (['nonsense'], None, 1)):
            with self.subTest(values=values):
                db.log_exception.reset_mock()
                metadata = {**exif, namespace: [(field, value) for value in values]}
                result = db.get_time_info(metadata, str(path))
                self.assertEqual(result, (None, None, None, None) if expected is None else
                                 (expected.year, expected.month, expected.day, expected))
                self.assertEqual(db.log_exception.call_count, log_count)
                if values == ['2024-99-99T04:05:06']:
                    self.assertIn("time_str='2024-99-99T04:05:06'", db.log_exception.call_args.args[1])
                if values == ['nonsense']:
                    self.assertEqual(len(db.log_exception.call_args.args), 1)
        filename_time = datetime.datetime(2025, 1, 2, 3, 4, 5)
        self.assertEqual(db.get_time_info({}, str(path)), (2025, 1, 2, filename_time))
        invalid = self.root / '2025-99-99_03-04-05.jpg'
        invalid.touch()
        self.assertEqual(db.get_time_info({}, str(invalid)), (None, None, None, None))

    def test_metadata_reporting_follows_current_database_owner(self):
        db = self.db
        path = self.root / '2025-01-02_03-04-05.jpg'
        path.touch()
        os.utime(path, (1700000000, 1700000000))
        fallback = datetime.datetime.fromtimestamp(1700000000)
        metadata = {'http://www.video/': [('video:DateTimeOriginal', '2024-99-99T04:05:06')]}
        original = db.log_exception
        with patch.object(db, 'log_exception') as report:
            self.assertEqual(db.get_time_info(metadata, str(path)),
                             (fallback.year, fallback.month, fallback.day, fallback))
            report.assert_called_once()
            self.assertIsInstance(report.call_args.args[0], ValueError)
            self.assertEqual(report.call_args.args[1],
                             f"time_str='2024-99-99T04:05:06':filename='{path}'")
        original.assert_not_called()
        self.assertEqual(db.get_time_info(metadata, str(path)),
                         (fallback.year, fallback.month, fallback.day, fallback))
        original.assert_called_once()

    def test_scanner_metadata_and_cleanup(self):
        db = self.db
        photos = self.root / 'photos'
        photos.mkdir()
        config = dict(ALSO_STDOUT=False, DB_LOG_FILE=str(self.root/'db.log'), DB_LOAD_OLD_JSON=False, DEBUG=False, EXCLUDE_FILE='', FRAME_DB=str(self.root/'pictures.db'), FRAME_FILE='', IMPORT_DIR=None, LOCAL_DIR=str(photos)+'/', STARTEND=False, SCAN_EXTS=['.jpg'], TRACE=False)
        metadata = {
            'video.jpg': {'http://www.video/': [('video:DateTimeOriginal','2024-02-03T04:05')]},
            'photoshop.jpg': {'http://ns.adobe.com/photoshop/1.0/': [('photoshop:DateCreated','2024-02-04T04:05:06')]},
            'xmp.jpg': {'http://ns.adobe.com/xap/1.0/': [('xmp:CreateDate','2024-02-05T04:05:06')]},
            'invalid.jpg': {'http://www.video/': [('video:DateTimeOriginal','2024-99-99T04:05:06')]},
            'broken.jpg': {'http://www.video/': [('video:DateTimeOriginal','nonsense')]},
        }
        metadata['priority.jpg'] = {
            **metadata['xmp.jpg'], **metadata['photoshop.jpg'],
            'http://ns.adobe.com/exif/1.0/': [('exif:DateTimeOriginal', '2023-01-02T03:04:05')],
            **metadata['video.jpg'],
        }
        metadata['missing_tag.jpg'] = {
            **metadata['priority.jpg'],
            'http://www.video/': [('video:Other', 'ignored')],
        }
        for name in metadata:
            (photos/name).touch()
        with db.Connection(config['FRAME_DB'], copy=False, import_db=False) as conn:
            conn.execute('insert into pictures(path,rotation,show) values (?,?,?)', ('missing.jpg',0,1))
        with patch.object(db,'load_config',return_value={db.HOSTNAME:config}), patch.object(db,'file_to_dict',side_effect=lambda p: metadata[Path(p).name]), patch.object(db.signal,'signal'), patch('builtins.print'):
            self.assertEqual(db.main(),0)
        with db.Connection(config['FRAME_DB'],copy=False,import_db=False) as conn:
            rows = {r['path']:r['timestamp'] for r in conn.fetchall('select * from pictures')}
        self.assertEqual(rows['video.jpg'],datetime.datetime(2024,2,3,4,5))
        self.assertEqual(rows['photoshop.jpg'],datetime.datetime(2024,2,4,4,5,6))
        self.assertEqual(rows['xmp.jpg'],datetime.datetime(2024,2,5,4,5,6))
        self.assertEqual(rows['priority.jpg'], datetime.datetime(2024,2,3,4,5))
        self.assertEqual(rows['missing_tag.jpg'], datetime.datetime(2023,1,2,3,4,5))
        self.assertIn('invalid.jpg',rows)
        self.assertNotIn('broken.jpg',rows)
        self.assertNotIn('missing.jpg',rows)

    def test_configuration_failure(self):
        with patch.object(self.db,'load_config',side_effect=self.db.ConfigurationError('invalid config')):
            with self.assertRaisesRegex(SystemExit,'invalid config'):
                self.db.main()

    def test_metadata_settings_route(self):
        from pictureframe import sync_edits
        path = str(self.root / 'catalog.db')
        section = {'SYNC_ENABLED': False}
        self.assertIsNone(self.db.metadata_sync_settings(section, 'test', path))
        with patch.object(sync_edits, 'application_settings', return_value='route') as settings:
            self.assertEqual(self.db.metadata_sync_settings(section, 'test', path), 'route')
            settings.assert_called_once_with(section, 'test', path)

    def test_remove_requires_path(self):
        with self.db.Connection(str(self.root / 'catalog.db'), copy=False, import_db=False) as conn:
            with self.assertRaisesRegex(ValueError, 'photograph path'):
                conn.remove_picture_rows(None)

    def test_availability_rejects_remote_and_active_transaction(self):
        from contextlib import nullcontext
        from pictureframe import local_availability
        path = str(self.root / 'catalog.db')
        with self.db.Connection(path, copy=False, import_db=False) as conn:
            conn.execute('CREATE TABLE sync_test(value INTEGER)')
            with patch.object(local_availability, 'collect') as collect:
                with patch.object(self.db, '_is_rclone_transfer', return_value=True):
                    with self.assertRaisesRegex(ValueError, 'local catalog'):
                        self.db._publish_scan_availability(self.root, lambda: nullcontext(conn))
                conn.conn.execute('BEGIN')
                try:
                    with patch.object(self.db, '_is_rclone_transfer', return_value=False):
                        with self.assertRaisesRegex(RuntimeError, 'idle catalog'):
                            self.db._publish_scan_availability(self.root, lambda: nullcontext(conn))
                    self.assertTrue(conn.conn.in_transaction)
                finally:
                    conn.conn.rollback()
                collect.assert_not_called()

    def test_availability_publication_releases_connection_before_observation(self):
        from contextlib import contextmanager
        from pictureframe import local_availability
        path = str(self.root / 'catalog.db')
        with self.db.Connection(path, copy=False, import_db=False) as conn:
            conn.execute('CREATE TABLE sync_test(value INTEGER)')
        active = []
        @contextmanager
        def connection():
            with self.db.Connection(path, copy=False, import_db=False) as conn:
                active.append(True)
                try:
                    yield conn
                finally:
                    active.pop()
        snapshot = {'unavailable': {}}
        def collect(*args):
            self.assertEqual(active, [])
            self.assertEqual(Path(args[0]), Path(path))
            self.assertEqual(args[1], self.root)
            self.assertEqual(args[2], [])
            return snapshot
        with patch.object(self.db, '_is_rclone_transfer', return_value=False), \
                patch.object(local_availability, 'collect', side_effect=collect) as observe, \
                patch.object(local_availability, 'publish') as publish, patch.object(self.db, 'logger', Mock()):
            self.db._publish_scan_availability(self.root, connection)
            observe.assert_called_once()
            self.assertEqual(Path(publish.call_args.args[0]), Path(path))
            self.assertIs(publish.call_args.args[1], snapshot)
