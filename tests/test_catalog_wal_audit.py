"""DB6: inspect snapshot behavior on disposable WAL catalogs only."""
from contextlib import closing, contextmanager
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from test_support import load_database


class CatalogWalAuditTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        temp = tempfile.TemporaryDirectory(prefix='picture-frame-db6-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'catalog.db'
        self.db.IMPORT_DIR = None
        with self.db.Connection(str(self.path), copy=False, import_db=False) as conn:
            conn.execute('INSERT INTO person(name) VALUES (?)', ('baseline',))

    @contextmanager
    def wal_source(self):
        with closing(sqlite3.connect(self.path)) as writer:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute('INSERT INTO person(name) VALUES (?)', ('wal-committed',))
            writer.commit()
            self.assertGreater(Path(str(self.path) + '-wal').stat().st_size, 0)
            yield writer

    def inspect(self, path):
        self.assertTrue(path.is_file(), str(path))
        with closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            return (conn.execute('PRAGMA journal_mode').fetchone()[0],
                    [row[0] for row in conn.execute('SELECT name FROM person ORDER BY name')])

    def assert_snapshot(self, path):
        # Copy only the published main file to another directory, before opening
        # it; this detects any dependence on sidecars at the original destination.
        isolated = self.root / 'isolated.db'
        shutil.copyfile(path, isolated)
        mode, names = self.inspect(isolated)
        self.assertEqual(names, ['baseline', 'wal-committed'])
        print(f'\nDB6 published snapshot mode: {mode} ({path.name})', flush=True)
        return mode

    def test_copy_snapshot_includes_committed_wal_not_pending(self):
        dest = self.root / 'snapshot.db'
        with self.wal_source() as writer:
            writer.execute('INSERT INTO person(name) VALUES (?)', ('pending',))
            self.db.copy(str(self.path), str(dest))
            self.assert_snapshot(dest)
            writer.rollback()
        self.assertEqual(self.inspect(self.path)[1], ['baseline', 'wal-committed'])

    def test_connection_backup_includes_committed_wal_not_pending(self):
        inbox = self.root / 'inbox'
        inbox.mkdir()
        self.db.IMPORT_DIR = str(inbox)
        dest = inbox / (self.db.HOSTNAME + self.path.name)
        with self.wal_source() as writer:
            writer.execute('INSERT INTO person(name) VALUES (?)', ('pending',))
            with self.db.Connection(str(self.path), copy=False, import_db=False) as conn:
                conn.backup()
            self.assert_snapshot(dest)
            writer.rollback()

    def test_raw_main_file_copy_loses_uncheckpointed_commits(self):
        # Characterize the danger, not a supported transfer method.
        with self.wal_source():
            raw = self.root / 'raw.db'
            shutil.copyfile(self.path, raw)
            self.assertEqual(self.inspect(raw)[1], ['baseline'])
            self.assertEqual(self.inspect(self.path)[1], ['baseline', 'wal-committed'])

    def test_explicit_checkpoint_and_delete_round_trip(self):
        # No other database connections are open during the mode change.
        with self.wal_source() as writer:
            self.assertEqual(writer.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone(), (0, 0, 0))
            self.assertEqual(writer.execute('PRAGMA journal_mode=DELETE').fetchone()[0], 'delete')
        self.assertEqual(self.inspect(self.path), ('delete', ['baseline', 'wal-committed']))
        for suffix in ('-wal', '-shm', '-journal'):
            self.assertFalse(Path(str(self.path) + suffix).exists())

    def test_merge_reads_committed_wal_metadata(self):
        imported = self.root / 'import.db'
        with self.db.Connection(str(imported), copy=False, import_db=False):
            pass
        with closing(sqlite3.connect(imported)) as writer:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute('INSERT INTO pictures(path, rotation, show) VALUES (?, ?, ?)', ('photo.jpg', 90, 0))
            writer.execute('INSERT INTO text_keeps(path) VALUES (?)', ('photo.jpg',))
            writer.commit()
            with self.db.Connection(str(self.path), copy=False, import_db=False) as dest:
                self.db.merge_db(dest, str(imported), remove=False)
                self.assertEqual(tuple(dest.fetchone('SELECT path, rotation, show FROM pictures')), ('photo.jpg', 90, 0))
                self.assertEqual(dest.fetchone('SELECT path FROM text_keeps')[0], 'photo.jpg')
        self.assertEqual(self.inspect(self.path)[0], 'delete')
