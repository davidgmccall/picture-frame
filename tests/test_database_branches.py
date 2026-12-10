"""Exercise scanner rescans, legacy paths and shutdown boundaries."""
from pictureframe import push_notifications
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from test_support import load_database, temporary_root


class DatabaseBranchTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.root = temporary_root(self)
        env = patch.dict("os.environ", {"XDG_STATE_HOME": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        self.config = dict(ALSO_STDOUT=False, DB_LOG_FILE=str(self.root/'absent'/'db.log'), DB_LOAD_OLD_JSON=False, DEBUG=False, EXCLUDE_FILE='', FRAME_DB=str(self.root/'pictures.db'), FRAME_FILE='', IMPORT_DIR=None, LOCAL_DIR=str(self.photos)+'/', STARTEND=False, SCAN_EXTS=['.jpg'], TRACE=False)

    def test_scheduled_text_scan_uses_configured_engine(self):
        db = self.db
        self.config.update(FLAG_TEXT_ONLY=True, TEXT_SCAN_LIMIT=3, TEXT_OCR_EXECUTABLE="/private/tesseract")
        with patch.object(db, "flag_text_only_batch", side_effect=[{"keep": 1}, OSError("OCR unavailable")]) as flag:
            self.assertEqual(self.scan(lambda _: {}), 0)
            self.assertEqual(self.scan(lambda _: {}), 0)
        self.assertEqual(flag.call_count, 2)
        flag.assert_called_with(self.config["FRAME_DB"], self.config["LOCAL_DIR"], 3, "eng",
                                executable="/private/tesseract")

    def test_periodic_face_scan_uses_configured_model_and_batch_size(self):
        db = self.db
        self.config.update(FACE_SCAN_MODEL="/private/face.onnx", FACE_SCAN_LIMIT=12)
        with patch.object(db, "scan_photo_faces", side_effect=[{"with_faces": 2}, OSError("no model")]) as scan:
            self.assertEqual(self.scan(lambda _: {}), 0)
            self.assertEqual(self.scan(lambda _: {}), 0)
        self.assertEqual(scan.call_count, 2)
        scan.assert_called_with(self.config["FRAME_DB"], self.config["LOCAL_DIR"], "/private/face.onnx", 12)

    def scan(self, metadata):
        db = self.db
        with patch.object(db, 'load_config', return_value={db.HOSTNAME:self.config}), patch.object(db, 'file_to_dict', side_effect=metadata), patch.object(db.signal, 'signal'), patch('builtins.print'):
            return db.main()

    def test_rescan_people_and_legacy_paths(self):
        db = self.db
        folder = self.photos / '2024' / '2024-02'
        folder.mkdir(parents=True)
        for name in ('keep.jpg', 'gone.jpg', 'new.jpg'):
            (folder/name).touch()
        with db.Connection(self.config['FRAME_DB'], copy=False, import_db=False) as conn:
            for name in ('keep.jpg', 'gone.jpg'):
                conn.execute('insert into pictures(path,rotation,show) values (?,90,1)', (name,))
        def metadata(names):
            return lambda p: {'http://purl.org/dc/elements/1.1/': [(f'dc:subject[{i}]', n) for i,n in enumerate(names)]}
        original_exists = db.os.path.exists
        with patch.object(db.os.path, 'exists', side_effect=lambda p: True if p == 'keep.jpg' else original_exists(p)):
            self.assertEqual(self.scan(metadata(['Alice','Bob'])), 0)
        self.assertEqual(self.scan(metadata(['Alice','Carol'])), 0)
        with db.Connection(self.config['FRAME_DB'], copy=False, import_db=False) as conn:
            rows = {r['path']:r['rotation'] for r in conn.fetchall('select * from pictures')}
            self.assertEqual(rows, {'2024/2024-02/keep.jpg':90, '2024/2024-02/gone.jpg':0, '2024/2024-02/new.jpg':0})
            self.assertEqual([r[0] for r in conn.fetchall('select distinct name from people join person on person.id=people.person_id order by name')], ['Alice','Carol'])

    def test_unavailable_photo_root_preserves_records(self):
        (self.photos / 'a.jpg').touch()
        self.assertEqual(self.scan(lambda _: {}), 0)
        self.photos.rename(self.root / 'offline')
        self.assertEqual(self.scan(lambda _: {}), 1)
        with self.db.Connection(self.config['FRAME_DB']) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 1)

    def test_root_disappears_before_finish_scan(self):
        db = self.db
        (self.photos / 'a.jpg').touch()
        self.assertEqual(self.scan(lambda _: {}), 0)
        self.photos.rename(self.root / 'offline')
        with self.assertRaisesRegex(OSError, 'Photo directory unavailable'):
            db._finish_scan(str(self.photos), lambda: self.fail('opened database'))
        with db.Connection(self.config['FRAME_DB']) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 1)

    def test_root_disappears_during_missing_file_check(self):
        db = self.db
        photo = self.photos / 'a.jpg'
        photo.touch()
        self.assertEqual(self.scan(lambda _: {}), 0)
        original_stat = db.os.stat
        def disappearing_stat(path, *args, **kwargs):
            if str(path) == str(photo):
                self.photos.rename(self.root / 'offline')
            return original_stat(path, *args, **kwargs)
        with db.Connection(self.config['FRAME_DB']) as conn:
            @contextmanager
            def connection():
                yield conn
            with patch.object(db.os, 'stat', side_effect=disappearing_stat):
                with self.assertRaisesRegex(OSError, 'Photo directory unavailable') as caught:
                    db._finish_scan(str(self.photos), connection)
                self.assertIsInstance(caught.exception.__cause__, FileNotFoundError)
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 1)

    def test_walk_error_preserves_records(self):
        (self.photos / 'a.jpg').touch()
        self.assertEqual(self.scan(lambda _: {}), 0)
        (self.photos / 'a.jpg').unlink()
        def failed_walk(*args, onerror, **kwargs):
            onerror(PermissionError('inaccessible directory'))
        with patch.object(self.db.os, 'walk', side_effect=failed_walk):
            self.assertEqual(self.scan(lambda _: {}), 1)
        with self.db.Connection(self.config['FRAME_DB']) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 1)

    def test_missing_picture_deletion_rolls_back_people(self):
        (self.photos / 'a.jpg').touch()
        self.assertEqual(self.scan(lambda _: {'http://purl.org/dc/elements/1.1/': [('dc:subject[1]', 'Alice')]}), 0)
        (self.photos / 'a.jpg').unlink()
        with self.db.Connection(self.config['FRAME_DB']) as conn:
            conn.execute("create trigger reject_delete before delete on pictures begin select raise(abort, 'blocked'); end")
        with self.assertRaises(self.db.sqlite3.IntegrityError):
            self.scan(lambda _: {})
        with self.db.Connection(self.config['FRAME_DB']) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 1)
            self.assertEqual(conn.fetchone('select count(*) from people')[0], 1)

    def test_scan_reuses_connection_without_import_directory(self):
        db = self.db
        for name in ('a.jpg', 'b.jpg', 'c.jpg'):
            (self.photos / name).touch()
        with patch.object(db, 'Connection', wraps=db.Connection) as connect:
            self.assertEqual(self.scan(lambda _: {}), 0)
            self.assertEqual(connect.call_count, 1)
        (self.photos / 'b.jpg').unlink()
        with patch.object(db, 'Connection', wraps=db.Connection) as connect:
            self.assertEqual(self.scan(lambda _: {}), 0)
            self.assertEqual(connect.call_count, 1)
        with db.Connection(self.config['FRAME_DB']) as conn:
            self.assertEqual([r[0] for r in conn.fetchall('select path from pictures order by path')], ['a.jpg', 'c.jpg'])

    def test_scan_checks_external_imports_on_each_connection(self):
        db = self.db
        imports = self.root / 'imports'
        imports.mkdir()
        self.config['IMPORT_DIR'] = str(imports)
        for name in ('a.jpg', 'b.jpg'):
            (self.photos / name).touch()
        with patch.object(db, 'merge_db') as merge:
            self.assertEqual(self.scan(lambda _: {}), 0)
            self.assertEqual(merge.call_count, 6)  # Two photos, three cleanup opens, one availability check.
        with db.Connection(self.config['FRAME_DB'], copy=False, import_db=False) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 2)

    def test_shared_connection_closed_after_scan_failure(self):
        db = self.db
        for name in ('a.jpg', 'b.jpg'):
            (self.photos / name).touch()
        connections = []
        original = db.Connection

        def connect(*args, **kwargs):
            conn = original(*args, **kwargs)
            connections.append(conn)
            return conn

        for error in (KeyboardInterrupt(), RuntimeError('metadata failure')):
            with self.subTest(error=type(error).__name__), patch.object(db, 'Connection', side_effect=connect):
                if isinstance(error, KeyboardInterrupt):
                    self.assertEqual(self.scan([{}, error]), 1)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'metadata failure'):
                        self.scan([{}, error])
                with self.assertRaises(db.sqlite3.ProgrammingError):
                    connections[-1].conn.execute('select 1')
        self.assertEqual(len(connections), 2)

    def test_scan_connection_is_lazy_and_closes_on_system_exit(self):
        db = self.db
        photo = self.photos / 'a.jpg'
        photo.touch()
        with patch.object(db, 'Connection', wraps=db.Connection) as connect:
            self.assertEqual(self.scan(KeyboardInterrupt()), 1)
            connect.assert_not_called()
        (self.photos / 'b.jpg').touch()
        connections = []
        original = db.Connection

        def connect(*args, **kwargs):
            conn = original(*args, **kwargs)
            connections.append(conn)
            return conn

        with patch.object(db, 'Connection', side_effect=connect):
            with self.assertRaises(SystemExit) as caught:
                self.scan([{}, SystemExit(15)])
        self.assertEqual(caught.exception.code, 15)
        self.assertEqual(len(connections), 1)
        with self.assertRaises(db.sqlite3.ProgrammingError):
            connections[0].conn.execute('select 1')

    def test_scan_import_policy_is_checked_at_each_open(self):
        db = self.db
        imports = self.root / 'imports'
        imports.mkdir()
        for name in ('a.jpg', 'b.jpg', 'c.jpg'):
            (self.photos / name).touch()
        connections = []
        original = db.Connection
        mode = iter((None, str(imports), None))

        def metadata(_):
            db.IMPORT_DIR = next(mode)
            return {}

        def connect(*args, **kwargs):
            conn = original(*args, **kwargs)
            connections.append(conn)
            return conn

        with patch.object(db, 'Connection', side_effect=connect), patch.object(db, 'merge_db') as merge:
            self.assertEqual(self.scan(metadata), 0)
            merge.assert_called_once()
        self.assertEqual(len(connections), 2)
        for conn in connections:
            with self.assertRaises(db.sqlite3.ProgrammingError):
                conn.conn.execute('select 1')
        with original(self.config['FRAME_DB'], copy=False, import_db=False) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 3)

    def test_legacy_path_conflict_preserves_existing_rows(self):
        db = self.db
        folder = self.photos / '2024' / '2024-02'
        folder.mkdir(parents=True)
        (folder / 'keep.jpg').touch()
        (self.photos / 'keep.jpg').touch()
        with db.Connection(self.config['FRAME_DB'], copy=False, import_db=False) as conn:
            for path in ('keep.jpg', '2024/2024-02/keep.jpg'):
                conn.execute('insert into pictures(path,rotation,show) values (?,90,1)', (path,))
        exists = db.os.path.exists
        with patch.object(db.os.path, 'exists', side_effect=lambda p: p == 'keep.jpg' or exists(p)):
            self.assertEqual(self.scan(lambda _: {}), 0)
        with db.Connection(self.config['FRAME_DB'], copy=False, import_db=False) as conn:
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 2)
        self.assertTrue(any('Unable to update path' in str(call) for call in db.log_exception.call_args_list))

    def test_interrupt_and_signal(self):
        db = self.db
        (self.photos/'a.jpg').touch()
        self.assertEqual(self.scan(KeyboardInterrupt()), 1)
        with patch.object(db,'load_config',return_value={db.HOSTNAME:self.config}), patch.object(db.signal,'signal') as register, patch.object(db,'file_to_dict',return_value={}), patch('builtins.print'):
            self.assertEqual(db.main(),0)
        handler = register.call_args_list[0].args[1]
        with self.assertRaises(SystemExit) as caught:
            handler(15)
        self.assertEqual(caught.exception.code,15)
        self.assertTrue(db.THREAD_QUIT)

    def test_copy_without_logger_and_shutdown_under_lock(self):
        db = self.db
        db.logger = None
        with patch.object(push_notifications,'push_message') as notify:
            db.copy(self.root/'missing', self.root/'dest')
            notify.assert_not_called()
            db.log_exception.assert_called_once()
        (self.root/'remote.pictures.db').touch()
        @contextmanager
        def stopping_lock():
            db.THREAD_QUIT = True
            yield
        with patch.object(db.threading,'Thread') as thread, patch.object(db,'_database_lock',stopping_lock()), patch.object(db.shutil,'copyfile') as copy:
            db.update_import_dbs(str(self.root), ('pictures','.db'), {})
            thread.call_args.kwargs['target']()
            copy.assert_not_called()

    def test_empty_count(self):
        with patch.object(self.db,'fetchone',return_value=None):
            self.assertEqual(self.db.get_num_new_past_days(str(self.root/'db'), 7),0)
