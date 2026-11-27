"""Regression tests for database failures and scanner metadata variants."""
import datetime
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
