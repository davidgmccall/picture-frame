"""Database scanner and background import regression tests."""
import datetime
import json
import re
from contextlib import contextmanager
import threading
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from test_support import load_database, temporary_root


class DatabaseProcessingTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.db.logger = Mock()
        self.root = temporary_root(self)
        self.db.HOSTNAME = 'localhost'

    def test_find_files_filters_names(self):
        nested = self.root / 'nested'
        nested.mkdir()
        (nested / 'photo.jpg').touch()
        (nested / 'notes.txt').touch()
        self.assertEqual(list(self.db.find_files('', '*.jpg')), [])
        self.assertEqual(list(self.db.find_files(str(self.root), '*.jpg')),
                         [str(nested / 'photo.jpg')])

    def test_dump_multiple_metadata_entries(self):
        self.db.dump({'empty': [], 'namespace': [('first', 'one'), ('second', 'two')],
                      'other': [('third', 'three')]})
        self.assertEqual([call.args[0] for call in self.db.logger.debug.call_args_list],
                         [' key=namespace', "  'first'='one'", "  'second'='two'",
                          ' key=other', "  'third'='three'"])

    def test_scan_progress_threshold(self):
        db = self.db
        local_dir = str(self.root) + '/'
        paths = [local_dir + f'2025-01-02_03-04-05-{i}.jpg' for i in range(1001)]
        with db.Connection(str(self.root / 'progress.db'), copy=False, import_db=False) as conn:
            @contextmanager
            def connection():
                yield conn
            with patch.object(db, 'find_files', return_value=iter(paths)), patch.object(db, 'file_to_dict', return_value={}):
                db._scan_files(local_dir, re.compile(r'.*\.jpg$'),
                               {'doNotShow': {}, 'rotate': {}}, connection, db._person_name_rules({}))
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 1001)
        db.logger.info.assert_called_once_with('Processed #1000 files')

    def test_background_import(self):
        db = self.db
        remote = self.root / 'remote.pictures.db'
        remote.touch()
        (self.root / 'localhost.pictures.db').touch()
        (self.root / 'absent.pictures.db').touch()
        target = self.root / 'remote.import.db'
        with db.Connection(str(target), copy=False, import_db=False):
            pass
        row = dict(path='new.jpg', timestamp=datetime.datetime(2025, 1, 2), year=2025, month=1, day=2, rotation=90, show=1)
        with patch.object(db.threading, 'Thread') as thread, patch.object(db.time, 'sleep'):
            db.update_import_dbs(str(self.root), ('pictures', '.db'), row)
            thread.return_value.start.assert_called_once()
            self.assertTrue(thread.return_value.daemon)
            worker = thread.call_args.kwargs['target']
            worker()
            db.THREAD_QUIT = True
            row['rotation'] = 180
            worker()
        with db.Connection(str(target), copy=False, import_db=False) as conn:
            self.assertEqual(tuple(conn.fetchone('select path,rotation,show from pictures')), ('new.jpg',90,1))
        self.assertFalse((self.root / 'localhost.import.db').exists())

    def test_import_worker_tracking(self):
        db = self.db
        entered = threading.Event()
        release = threading.Event()
        def blocked_glob(*args):
            entered.set()
            release.wait(2)
            return []
        with patch.object(db.glob, 'glob', side_effect=blocked_glob):
            worker = db.update_import_dbs(str(self.root), ('pictures', '.db'), {})
            try:
                self.assertTrue(entered.wait(2))
                self.assertIn(worker, db._import_workers)
                db.THREAD_QUIT = True
                self.assertIsNone(db.update_import_dbs(str(self.root), ('pictures', '.db'), {}))
                self.assertFalse(db.join_import_workers(timeout=0))
                self.assertTrue(worker.is_alive())
            finally:
                release.set()
                self.assertTrue(db.join_import_workers(timeout=2))
            self.assertFalse(worker.is_alive())
            self.assertFalse(db._import_workers)

    def test_import_worker_start_failure(self):
        db = self.db
        with patch.object(db.threading.Thread, 'start', side_effect=RuntimeError('start')):
            with self.assertRaises(RuntimeError):
                db.update_import_dbs(str(self.root), ('pictures', '.db'), {})
        self.assertFalse(db._import_workers)

    def test_backup_cleanup(self):
        db = self.db
        db.IMPORT_DIR = str(self.root)
        with db.Connection(str(self.root / 'source.db'), copy=False, import_db=False) as conn:
            conn.execute('insert into person(name) values (?)', ('Alice',))
            conn.backup()
            with db.Connection(str(self.root / 'localhostsource.db'), copy=False, import_db=False) as backup:
                self.assertEqual(backup.fetchone('select name from person')[0], 'Alice')
            with patch.object(db.shutil, 'move', side_effect=OSError('failure')) as move:
                with self.assertRaises(OSError):
                    conn.backup()
                self.assertFalse(Path(move.call_args.args[0]).parent.exists())

    def test_import_failure_cleanup(self):
        db = self.db
        (self.root / 'remote.pictures.db').touch()
        target = self.root / 'remote.import.db'
        with db.Connection(str(target), copy=False, import_db=False):
            pass
        original = target.read_bytes()
        with patch.object(db.threading, 'Thread') as thread, patch.object(db.shutil, 'copyfile', side_effect=OSError('failure')) as copy:
            db.update_import_dbs(str(self.root), ('pictures', '.db'), {})
            thread.call_args.kwargs['target']()
            self.assertFalse(Path(copy.call_args.args[1]).parent.exists())
            db.log_exception.assert_called_once()
        self.assertEqual(target.read_bytes(), original)

    def test_person_name_rules(self):
        db = self.db
        self.assertEqual(db._normalize_person_name('A & B', db._person_name_rules({})), 'A&B')
        self.assertEqual(db._normalize_person_name('A & B', db._person_name_rules({'PERSON_NAME_RULES': []})), 'A & B')
        rules = db._person_name_rules({'PERSON_NAME_RULES': [[r' Smith$', '', True], ['Alice', 'A', False]]})
        self.assertEqual(db._normalize_person_name('Alice SMITH', rules), 'A')
        self.assertEqual(db._normalize_person_name('alice Smith', rules), 'alice')
        for invalid in (None, {}, ['bad'], [[1, '', False]], [['a', 1, False]], [['a', '', 1]], [['[', '', False]], [['a', r'\2', False]]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(db.ConfigurationError, 'Invalid PERSON_NAME_RULES'):
                db._person_name_rules({'PERSON_NAME_RULES': invalid})

    def test_scanner(self):
        db = self.db
        photos = self.root / 'photos'
        photos.mkdir()
        for name in ('2025-01-02_03-04-05.jpg','metadata.jpg','fallback.jpg','skip.txt'):
            (photos / name).touch()
        config = dict(ALSO_STDOUT=False, DB_LOG_FILE=str(self.root/'db.log'), DB_LOAD_OLD_JSON=True, DEBUG=False, EXCLUDE_FILE=str(self.root/'exclude'), FRAME_DB=str(self.root/'pictures.db'), FRAME_FILE=str(self.root/'old.json'), IMPORT_DIR=None, LOCAL_DIR=str(photos)+'/', STARTEND=False, SCAN_EXTS=['.jpg','.png'], TRACE=False)
        config['PERSON_NAME_RULES'] = [[' Example$', '', False]]
        Path(config['FRAME_FILE']).write_text(json.dumps({'doNotShow':{},'rotate':{'metadata.jpg':90}}))
        Path(config['EXCLUDE_FILE']).write_text('fallback.jpg\n')
        def metadata(path):
            if path.endswith('metadata.jpg'):
                return {'http://ns.adobe.com/exif/1.0/':[('exif:DateTimeOriginal','2024-02-03T04:05:06')], 'http://purl.org/dc/elements/1.1/':[('dc:subject[1]','Alice Example'),('dc:subject[2]','People')]}
            return {}
        with patch.object(db,'load_config',return_value={db.HOSTNAME:config}), patch.object(db,'file_to_dict',side_effect=metadata), patch.object(db.signal,'signal'), patch('builtins.print'):
            self.assertEqual(db.main(), 0)
        with db.Connection(config['FRAME_DB'],copy=False,import_db=False) as conn:
            rows = {r['path']:r for r in conn.fetchall('select * from pictures')}
            self.assertEqual(set(rows), {'2025-01-02_03-04-05.jpg','metadata.jpg','fallback.jpg'})
            self.assertEqual(rows['metadata.jpg']['rotation'],90)
            self.assertEqual(rows['metadata.jpg']['timestamp'],datetime.datetime(2024,2,3,4,5,6))
            self.assertEqual(rows['fallback.jpg']['show'],0)
            self.assertEqual(rows['2025-01-02_03-04-05.jpg']['day'],2)
            self.assertEqual(conn.fetchone('select name from person')[0],'Alice')
