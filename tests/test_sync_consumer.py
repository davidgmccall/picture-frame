"""Real SQLite transactions and independent processes; no production data."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from pictureframe import sync_consumer as sc, sync_messages as sm


class SyncConsumerTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = self.root / '.frame.dropbox.db'
        self.route = dict(recipient='framepi5', catalog=self.db.name)
        self.photo = 'Camera Uploads/été.jpg'
        self.conn = sqlite3.connect(self.db, timeout=0.2)
        self.addCleanup(self.conn.close)
        self.conn.executescript('''CREATE TABLE pictures (id INTEGER PRIMARY KEY,
            path TEXT UNIQUE NOT NULL, rotation INTEGER NOT NULL, rotation_mirror INTEGER,
            show INTEGER NOT NULL, lastShownTS TEXT);
            CREATE TABLE text_keeps(path TEXT NOT NULL PRIMARY KEY);''')
        self.conn.execute('INSERT INTO pictures VALUES (7, ?, 0, NULL, 1, ?)', (self.photo, 'unchanged'))
        self.conn.commit()

    def message(self, **kw):
        return sm.new_message(**(dict(sender='raspad', **self.route, path=self.photo,
                                      changes={'show': False}) | kw))

    def apply(self, data, connection=None):
        return sc.consume_message(self.conn if connection is None else connection, data, **self.route)

    def row(self):
        return self.conn.execute('SELECT rotation,rotation_mirror,show,lastShownTS FROM pictures WHERE id=7').fetchone()

    def receipts(self):
        table = self.conn.execute("SELECT name FROM sqlite_master WHERE name='sync_message_receipts'").fetchone()
        return 0 if table is None else self.conn.execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0]

    def child(self, code, *args):
        root = str(Path(sm.__file__).resolve().parent.parent)
        return subprocess.Popen([sys.executable, '-c', code, str(self.db), *map(str,args)],
                                cwd=root, env=os.environ | {'PYTHONPATH': root},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def finish(self, child, expected=0):
        try:
            out, err = child.communicate(timeout=15)
            self.assertEqual(child.returncode, expected, err)
            return out.strip()
        finally:
            if child.poll() is None:
                child.kill(); child.communicate()

    def test_field_specific_updates_preserve_unrelated_metadata(self):
        self.assertEqual(self.apply(self.message(changes={'rotation':90,'rotation_mirror':True})), sc.APPLIED)
        self.assertEqual(self.row(), (90,1,1,'unchanged'))
        self.assertEqual(self.apply(self.message()), sc.APPLIED)
        self.assertEqual(self.apply(self.message(changes={'keep_text':True})), sc.APPLIED)
        self.assertEqual(self.row(), (90,1,0,'unchanged'))
        self.assertEqual(self.conn.execute('SELECT path FROM text_keeps').fetchall(), [(self.photo,)])
        self.assertEqual(self.receipts(), 3)

    def test_duplicate_persists_after_reopen_and_does_not_reapply(self):
        data = self.message()
        self.assertEqual(self.apply(data), sc.APPLIED)
        self.conn.execute('UPDATE pictures SET show=1'); self.conn.commit()
        with closing(sqlite3.connect(self.db)) as reopened:
            self.assertEqual(self.apply(data, reopened), sc.DUPLICATE)
        self.assertEqual(self.row()[2], 1)
        self.assertEqual(self.receipts(), 1)

    def test_conflicting_id_preserves_original(self):
        data = self.message(); self.apply(data)
        body = sm.decode_message(data); body['changes'] = {'show':True}
        with self.assertRaises(sc.MessageConflict): self.apply(sm._encode(body))
        self.assertEqual(self.row()[2], 0); self.assertEqual(self.receipts(), 1)
        self.assertFalse(self.conn.in_transaction)

    def test_missing_photo_deferred_then_applied(self):
        data = self.message(path='later.jpg', changes={'keep_text':True, 'show':False})
        self.assertEqual(self.apply(data), sc.DEFERRED)
        self.assertEqual(self.receipts(), 0)
        self.assertFalse(self.conn.execute('SELECT * FROM text_keeps').fetchall())
        self.conn.execute("INSERT INTO pictures VALUES (8,'later.jpg',0,NULL,1,NULL)"); self.conn.commit()
        self.assertEqual(self.apply(data), sc.APPLIED)
        self.assertEqual(self.conn.execute('SELECT show FROM pictures WHERE id=8').fetchone(), (0,))
        self.assertEqual(self.receipts(), 1)

    def test_alias_and_exact_path_precedence(self):
        alias = 'CameraUploads/été.jpg'
        self.assertEqual(self.apply(self.message(path=alias, changes={'keep_text':True})), sc.APPLIED)
        self.assertEqual(self.conn.execute('SELECT path FROM text_keeps').fetchone(), (self.photo,))
        self.conn.execute('INSERT INTO pictures VALUES (8,?,0,NULL,1,NULL)', (alias,)); self.conn.commit()
        self.apply(self.message(path=alias))
        self.assertEqual(self.conn.execute('SELECT show FROM pictures ORDER BY id').fetchall(), [(1,), (0,)])

    def test_routing_filename_and_corrupt_data(self):
        for data in (self.message(recipient='raspad5'), self.message(catalog='other.db'), self.message()[:-1]):
            with self.assertRaises(ValueError): self.apply(data)
        wrong = self.root / 'other.db'
        with closing(sqlite3.connect(wrong)) as other:
            with self.assertRaises(ValueError): self.apply(self.message(), other)
        data = self.message(); file = sm.publish_message(self.root, data)
        part = file.with_suffix('.part'); part.write_bytes(data)
        with self.assertRaises(ValueError): sc.consume_file(self.conn, part, **self.route)
        wrong_name = self.root / sm.message_name(self.message()); wrong_name.write_bytes(data)
        with self.assertRaises(ValueError): sc.consume_file(self.conn, wrong_name, **self.route)
        self.assertEqual(self.receipts(), 0)
        self.assertEqual(sc.consume_file(self.conn, file, **self.route), sc.APPLIED)
        self.assertEqual(file.read_bytes(), data)

    def test_caller_transaction_not_committed_or_rolled_back(self):
        self.conn.execute('UPDATE pictures SET rotation=90')
        with self.assertRaises(ValueError): self.apply(self.message())
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback(); self.assertEqual(self.row()[0], 0)

    def test_receipt_failure_rolls_back_all_fields(self):
        self.apply(self.message(changes={'show':True}))
        self.conn.execute("CREATE TRIGGER refuse_receipt BEFORE INSERT ON sync_message_receipts BEGIN SELECT RAISE(ABORT,'receipt failure'); END")
        data = self.message(changes={'show':False,'keep_text':True,'rotation':90,'rotation_mirror':False})
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'receipt failure'): self.apply(data)
        self.assertEqual(self.row(), (0,None,1,'unchanged'))
        self.assertEqual(self.receipts(), 1)
        self.assertFalse(self.conn.execute('SELECT * FROM text_keeps').fetchall())
        self.conn.execute('DROP TRIGGER refuse_receipt')
        self.assertEqual(self.apply(data), sc.APPLIED)

    def test_busy_database_retries_without_receipt(self):
        data = self.message()
        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError): self.apply(data)
            writer.rollback()
        self.assertEqual(self.receipts(), 0)
        self.assertEqual(self.apply(data), sc.APPLIED)

    def test_independent_consumers_apply_exactly_once(self):
        file = sm.publish_message(self.root, self.message())
        code = '''import sqlite3,sys
from pathlib import Path
from pictureframe import sync_consumer as sc
with sqlite3.connect(sys.argv[1],timeout=5) as conn:
    print(sc.consume_file(conn,sys.argv[2],recipient='framepi5',catalog=Path(sys.argv[1]).name))
'''
        children = []
        try:
            for _ in range(4): children.append(self.child(code, file))
            results = [self.finish(child) for child in children]
        finally:
            for child in children:
                if child.poll() is None: child.kill(); child.communicate()
        self.assertEqual(sorted(results), sorted([sc.APPLIED]+[sc.DUPLICATE]*3))
        self.assertEqual(self.receipts(), 1); self.assertEqual(self.row()[2],0)

    def test_process_death_between_update_and_receipt(self):
        file = sm.publish_message(self.root, self.message(changes={'show':False,'keep_text':True}))
        code = '''import os,sqlite3,sys
from pathlib import Path
from pictureframe import sync_consumer as sc
conn=sqlite3.connect(sys.argv[1],timeout=5)
def interrupt(sql):
    if sql.lstrip().startswith('INSERT INTO sync_message_receipts'): os._exit(77)
conn.set_trace_callback(interrupt)
sc.consume_file(conn,sys.argv[2],recipient='framepi5',catalog=Path(sys.argv[1]).name)
'''
        self.finish(self.child(code,file), expected=77)
        self.assertEqual(self.row()[2],1); self.assertEqual(self.receipts(),0)
        self.assertFalse(self.conn.execute('SELECT * FROM text_keeps').fetchall())
        self.assertEqual(self.conn.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.assertEqual(sc.consume_file(self.conn,file,**self.route),sc.APPLIED)
        self.assertEqual(self.receipts(),1)

    def test_receipt_rechecked_after_lock(self):
        from unittest.mock import patch, MagicMock
        data = self.message()
        self.assertEqual(self.apply(data), sc.APPLIED)
        body = sm.decode_message(data); body['changes'] = {'show':True}
        conflict = sm._encode(body)
        for payload in (data, conflict):
            proxy = MagicMock(wraps=self.conn)
            reads = []
            def execute(sql, *args):
                if 'SELECT sha256 FROM sync_message_receipts' in sql:
                    reads.append(sql)
                    if len(reads) == 1:
                        cursor = MagicMock(); cursor.fetchone.return_value = None
                        return cursor
                return self.conn.execute(sql, *args)
            proxy.execute.side_effect = execute
            # Mirror the live transaction state instead of a fixed mock attribute.
            from unittest.mock import PropertyMock
            with patch.object(type(proxy), 'in_transaction', new_callable=PropertyMock, create=True) as active:
                active.side_effect = lambda: self.conn.in_transaction
                if payload == data:
                    self.assertEqual(self.apply(payload, proxy), sc.DUPLICATE)
                else:
                    with self.assertRaises(sc.MessageConflict):
                        self.apply(payload, proxy)
            self.assertEqual(len(reads), 2)
            self.assertFalse(self.conn.in_transaction)
            self.assertEqual(self.receipts(), 1)
            self.assertEqual(self.row()[2], 0)

    def test_automatic_rollback_and_rollback_failure(self):
        from unittest.mock import patch, MagicMock, PropertyMock
        self.apply(self.message(changes={'show':True}))
        self.conn.execute("CREATE TRIGGER refuse_receipt BEFORE INSERT ON sync_message_receipts BEGIN SELECT RAISE(ROLLBACK,'automatic rollback'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'automatic rollback'):
            self.apply(self.message())
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.row()[2], 1)
        self.conn.execute('DROP TRIGGER refuse_receipt')
        proxy = MagicMock(wraps=self.conn)
        def execute(sql, *args):
            if sql == 'ROLLBACK':
                raise sqlite3.OperationalError('simulated rollback failure')
            return self.conn.execute(sql, *args)
        proxy.execute.side_effect = execute
        try:
            with patch.object(type(proxy), 'in_transaction', new_callable=PropertyMock, create=True) as active, patch.object(sc.sync_ordering, 'apply_fields', side_effect=ValueError('original failure')):
                active.side_effect = lambda: self.conn.in_transaction
                with self.assertRaisesRegex(ValueError, 'original failure') as caught:
                    self.apply(self.message(), proxy)
                self.assertIn('Consumer rollback failed: simulated rollback failure', caught.exception.__notes__)
        finally:
            self.conn.rollback()
        self.assertEqual(self.receipts(), 1)
        self.assertEqual(self.row()[2], 1)


if __name__ == '__main__': unittest.main()
