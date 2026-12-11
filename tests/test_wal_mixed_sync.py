"""Four disposable hosts using real durable message publication and consumption."""
from contextlib import ExitStack, closing
import sqlite3

import unittest
from test_support import temporary_root
from pictureframe import sync_consumer as sc, sync_delivery as sd
from pictureframe import sync_messages as sm, sync_ordering as so


class WalMixedSyncTests(unittest.TestCase):
    def test_all_delete(self):
        self.convergence(())

    def test_raspad_wal(self):
        self.convergence(("raspad",))

    def test_three_wal(self):
        self.convergence(("clevo", "raspad5", "framepi5"))

    def convergence(self, wal_hosts):
        root = temporary_root(self)
        hosts = ('clevo', 'raspad', 'raspad5', 'framepi5')
        catalog = 'frame.db'
        transport = root / 'transport'
        transport.mkdir()
        with ExitStack() as stack:
            dbs = {}
            for host in hosts:
                directory = root / host
                directory.mkdir()
                db = stack.enter_context(closing(sqlite3.connect(directory / catalog)))
                dbs[host] = db
                mode = 'wal' if host in wal_hosts else 'delete'
                assert db.execute('PRAGMA journal_mode=' + mode).fetchone()[0] == mode
                db.executescript('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER); CREATE TABLE text_keeps(path TEXT PRIMARY KEY); INSERT INTO pictures VALUES (\'photo.jpg\',0,NULL,1);')

            def edit(host, changes):
                return so.queue_edit(dbs[host], sender=host, recipients={h: catalog for h in hosts if h != host}, path='photo.jpg', changes=changes)

            def cycle(messages):
                for host, db in dbs.items():
                    assert not sd.deliver_pending(db, transport, sender=host)['errors']
                for data in messages:
                    host = sm.decode_message(data)['recipient']
                    db = dbs[host]
                    path = transport / sm.message_name(data)
                    assert sc.consume_file(db, path, recipient=host, catalog=catalog) == sc.APPLIED
                    assert sc.consume_file(db, path, recipient=host, catalog=catalog) == sc.DUPLICATE
                    assert sd.publish_receipt(db, transport, data, recipient=host, catalog=catalog) is not None
                for host, db in dbs.items():
                    assert not sd.deliver_pending(db, transport, sender=host)['errors']
                    assert sd.status(db, sender=host)['pending'] == 0

            # Conflicting offline edits at the same logical clock, plus independent fields.
            first = edit('clevo', {'show': False}) + edit('raspad', {'show': True})
            cycle(list(reversed(first)))
            second = edit('raspad', {'rotation': 90, 'rotation_mirror': True}) + edit('framepi5', {'keep_text': True})
            cycle(second)
            third = edit('raspad5', {'show': False})
            cycle(third)
            versions = []
            for host, db in dbs.items():
                assert db.execute('SELECT rotation,rotation_mirror,show FROM pictures').fetchone() == (90, 1, 0)
                assert db.execute('SELECT path FROM text_keeps').fetchall() == [('photo.jpg',)]
                versions.append(db.execute('SELECT * FROM sync_field_versions ORDER BY path,field').fetchall())
                assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
                assert db.execute('PRAGMA journal_mode').fetchone()[0] == ('wal' if host in wal_hosts else 'delete')
                assert db.execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0] == sum(sm.decode_message(m)['recipient'] == host for m in first + second + third)
            assert all(v == versions[0] for v in versions)
            assert not any(p.name.endswith(('-wal', '-shm', '-journal', '.part')) for p in transport.iterdir())
