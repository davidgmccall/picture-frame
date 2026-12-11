"""DB7c tests: local SQLite staging, remote transfer simulation, publication safety."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock
from test_support import load_database


class CatalogTransferPublicationTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        tmp = tempfile.TemporaryDirectory(prefix='db7c-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / 'dropbox'
        self.remote.mkdir()
        self.db.IMPORT_DIR = str(self.remote)
        self.db.THREAD_QUIT = False
        home = patch.object(Path, 'home', return_value=self.root)
        home.start(); self.addCleanup(home.stop)
        self.catalog = self.root / 'source.db'
        self.recipient = self.remote / 'peer.pictures.db'
        self.recipient.touch()
        self.inbox = self.remote / 'peer.import.db'
        self.row = dict(path='one.jpg', timestamp=None, year=2020, month=1, day=2, rotation=90, show=0, rotation_mirror=1)
        with self.db.Connection(str(self.catalog), import_db=False, copy=False) as conn:
            conn.execute('INSERT INTO person(name) VALUES (?)', ('baseline',))

    def is_remote(self, path):
        path = Path(path).resolve()
        return path == self.remote or self.remote in path.parents

    def update(self, row=None, **kwargs):
        worker = self.db.update_import_dbs(str(self.remote), ('pictures', '.db'), row or self.row, **kwargs)
        worker.join(10)
        self.assertFalse(worker.is_alive())

    def rows(self, path):
        with closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
            return conn.execute('SELECT path,rotation,show,rotation_mirror FROM pictures ORDER BY path').fetchall()

    def test_publish_rotation_visibility_and_keep(self):
        self.update()
        self.update(dict(self.row, path='two.jpg', rotation=180))
        self.update({'path':'text.jpg'}, keep_only=True)
        self.assertEqual(self.rows(self.inbox), [('one.jpg',90,0,1),('two.jpg',180,0,1)])
        with closing(sqlite3.connect(self.inbox)) as conn:
            self.assertEqual(conn.execute('SELECT path FROM text_keeps').fetchall(), [('text.jpg',)])
        self.assertFalse(list(self.remote.glob('.picture-transfer-*')))
        self.db.log_exception.assert_not_called() if isinstance(self.db.log_exception, Mock) else None

    def test_local_wal_stage_preserves_committed(self):
        self.update()
        with closing(sqlite3.connect(self.inbox)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute("INSERT INTO pictures(path,rotation,show) VALUES ('committed.jpg',0,1)")
            writer.commit()
            writer.execute("INSERT INTO pictures(path,rotation,show) VALUES ('pending.jpg',0,1)")
            target = self.root / 'stage.db'
            self.db._stage_import_database(self.inbox, target)
            self.assertEqual([r[0] for r in self.rows(target)], ['committed.jpg','one.jpg'])
            writer.rollback()

    def test_rclone_publisher_uses_only_local_sqlite(self):
        self.update()
        real = sqlite3.connect
        def connect(path, *args, **kwargs):
            self.assertNotIn(str(self.remote), str(path), 'SQLite opened a mounted transfer')
            return real(path, *args, **kwargs)
        with patch.object(self.db, '_is_rclone_transfer', side_effect=self.is_remote), patch.object(self.db.sqlite3, 'connect', side_effect=connect):
            self.update(dict(self.row,path='two.jpg'))
            self.db.copy(str(self.catalog), str(self.remote / 'export.db'))
            with self.db.Connection(str(self.catalog),import_db=False,copy=False) as conn:
                conn.backup()
            self.db.restore_catalog(str(self.remote / 'export.db'),str(self.catalog))
            with self.db.Connection(str(self.catalog),import_db=False,copy=False) as conn:
                self.db.merge_db(conn,str(self.inbox),remove=False)
        self.assertEqual([r[0] for r in self.rows(self.inbox)], ['one.jpg','two.jpg'])
        self.assertEqual([r[0] for r in self.rows(self.catalog)], ['one.jpg','two.jpg'])

    def test_remote_wal_and_sidecar_rejected(self):
        self.update()
        with patch.object(self.db, '_is_rclone_transfer', side_effect=self.is_remote):
            sidecar = Path(str(self.inbox)+'-wal'); sidecar.touch()
            with self.assertRaises(sqlite3.DatabaseError):
                with self.db._local_snapshot_source(self.inbox): pass
            sidecar.unlink()
            with closing(sqlite3.connect(self.inbox)) as conn:
                conn.execute('PRAGMA journal_mode=WAL')
            with self.assertRaises(sqlite3.DatabaseError):
                with self.db._local_snapshot_source(self.inbox): pass

    def test_failed_publish_preserves_previous(self):
        self.update(); before=self.inbox.read_bytes()
        with patch.object(self.db.os,'replace',side_effect=OSError('rename failed')):
            self.update(dict(self.row,path='two.jpg'))
        self.assertEqual(self.inbox.read_bytes(),before)
        self.assertFalse(list(self.remote.glob('.picture-transfer-*')))

    def test_bad_download_preserved(self):
        self.inbox.write_bytes(b'incomplete')
        with patch.object(self.db,'_is_rclone_transfer',side_effect=self.is_remote):
            self.update()
        self.assertEqual(self.inbox.read_bytes(),b'incomplete')

    def test_local_lock_serializes_and_releases(self):
        started=threading.Event(); entered=threading.Event(); errors=[]
        def worker():
            started.set()
            try:
                with self.db._import_publication_lock(self.inbox): entered.set()
            except Exception as e: errors.append(e)
        with self.db._import_publication_lock(self.inbox):
            t=threading.Thread(target=worker); t.start()
            self.assertTrue(started.wait(1)); self.assertFalse(entered.wait(.15))
        t.join(5); self.assertFalse(t.is_alive()); self.assertFalse(errors); self.assertTrue(entered.is_set())

    def test_mount_detection_escaped_path_and_nested_mount(self):
        from unittest.mock import mock_open
        data='1 0 0:1 / / rw - ext4 /dev/a rw\n2 1 0:2 / /mnt/Drop\\040box rw - fuse.rclone dropbox: rw\n3 2 0:3 / /mnt/Drop\\040box/local rw - ext4 /dev/b rw\n'
        with patch('builtins.open',mock_open(read_data=data)):
            self.assertTrue(self.db._is_rclone_transfer('/mnt/Drop box/file.db'))
            self.assertFalse(self.db._is_rclone_transfer('/mnt/Drop box/local/file.db'))
            self.assertFalse(self.db._is_rclone_transfer('/mnt/Drop boxes/file.db'))

    def test_merge_retains_replaced_import(self):
        self.update()
        with self.db.Connection(str(self.catalog),import_db=False,copy=False) as conn:
            original=conn.backup
            def replaced():
                original()
                os.utime(self.inbox,ns=(self.inbox.stat().st_atime_ns,self.inbox.stat().st_mtime_ns+1000000000))
            with patch.object(conn,'backup',side_effect=replaced):
                with self.assertRaisesRegex(OSError,'changed during merge'):
                    self.db.merge_db(conn,str(self.inbox))
        self.assertTrue(self.inbox.exists())

    def test_local_lock_released_after_process_kill(self):
        import hashlib, subprocess, sys, selectors
        directory = self.root / '.local/state/picture-frame/import-locks'
        directory.mkdir(parents=True)
        key = hashlib.sha256(os.fsencode(self.inbox.resolve())).hexdigest()
        lock = directory / (key + '.lock')
        code = "import fcntl,sys,time; f=open(sys.argv[1],'a+b'); fcntl.flock(f,fcntl.LOCK_EX); print('ready',flush=True); time.sleep(60)"
        proc = subprocess.Popen([sys.executable,'-u','-c',code,str(lock)],stdout=subprocess.PIPE,text=True)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout,selectors.EVENT_READ)
                self.assertTrue(selector.select(5))
                self.assertEqual(proc.stdout.readline().strip(),'ready')
            with patch.object(self.db,'time',Mock(monotonic=Mock(side_effect=[0,3]))):
                with self.assertRaises(BlockingIOError):
                    with self.db._import_publication_lock(self.inbox): pass
        finally:
            proc.kill(); proc.communicate(timeout=5)
        with self.db._import_publication_lock(self.inbox): pass

    def test_changed_transfer_rejected_before_sqlite_open(self):
        self.update()
        real_copy = self.db.shutil.copyfile
        def changing(source, destination):
            real_copy(source, destination)
            with Path(source).open('ab') as stream:
                stream.write(b'changed')
        with patch.object(self.db, '_is_rclone_transfer', return_value=True), \
                patch.object(self.db.shutil, 'copyfile', side_effect=changing), \
                patch.object(self.db.sqlite3, 'connect') as connect:
            with self.assertRaisesRegex(OSError, 'changed during download'):
                with self.db._local_snapshot_source(self.inbox):
                    self.fail('changed transfer accepted')
            connect.assert_not_called()

    def test_restore_refuses_mounted_destination(self):
        self.update()
        before = self.inbox.read_bytes()
        with patch.object(self.db, '_is_rclone_transfer', side_effect=self.is_remote):
            with self.assertRaisesRegex(ValueError, 'requires a local catalog'):
                self.db.restore_catalog(self.catalog, self.inbox)
        self.assertEqual(self.inbox.read_bytes(), before)
        self.assertFalse(self.db.display_handles_catalog_locks.get())
