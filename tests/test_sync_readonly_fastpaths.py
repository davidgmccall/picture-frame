"""Read-only idle paths and atomic slow paths with real disposable SQLite files."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pictureframe import sync_registry as sr, sync_delivery as sd, sync_consumer as sc, sync_messages as sm


class ReadonlyFastPathTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'catalog.db'
        self.conn = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.conn.close)
        self.conn.executescript("CREATE TABLE pictures(path TEXT PRIMARY KEY, rotation INTEGER, rotation_mirror INTEGER, show INTEGER); CREATE TABLE text_keeps(path TEXT PRIMARY KEY); INSERT INTO pictures VALUES ('photo.jpg',0,NULL,1);")
        self.transport = self.root / 'transport'; self.transport.mkdir()
        self.settings = self.config(('a','catalog.db'), ('b','catalog.db'))
        self.route = dict(recipient='a', catalog='catalog.db')
        self.data = sm.new_message(sender='b', **self.route, path='photo.jpg', changes={'show':False})
        self.out = sm.new_message(sender='a', recipient='b', catalog='catalog.db', path='photo.jpg', changes={'show':True})

    def config(self, *hosts):
        return sr.load_settings(dict(SYNC_ENABLED=True, SYNC_HOSTS=hosts, SYNC_TRANSFER_DIR=str(self.transport)),hostname='a',catalog='catalog.db')

    @contextmanager
    def reserved_writer(self):
        with closing(sqlite3.connect(self.path, timeout=0)) as blocker:
            blocker.execute('BEGIN IMMEDIATE')
            try: yield blocker
            finally: blocker.rollback()

    @contextmanager
    def readonly(self):
        # query_only also rejects accidental writes that never reach a commit.
        self.conn.execute('PRAGMA query_only=ON')
        trace=[]; self.conn.set_trace_callback(trace.append)
        try: yield
        finally:
            self.conn.set_trace_callback(None)
            self.conn.execute('PRAGMA query_only=OFF')
            self.assertFalse(self.conn.in_transaction)
            self.assertFalse(any(s.lstrip().upper().startswith(('BEGIN','INSERT','UPDATE','DELETE','CREATE','REPLACE')) for s in trace),trace)

    def queue(self):
        with self.conn:
            self.conn.execute('BEGIN IMMEDIATE')
            sd.enqueue(self.conn,self.out,sender='a')

    def deliver(self):
        return sd.deliver_pending(self.conn,self.transport,sender='a')

    def consume(self,data=None):
        return sc.consume_message(self.conn,self.data if data is None else data,**self.route)

    def test_registry_unchanged_and_retained_routes_with_reserved_writer(self):
        sr.reconcile(self.conn,self.config(('a','catalog.db'),('b','catalog.db'),('c','other.db')))
        with self.reserved_writer(),self.readonly():
            self.assertEqual(sr.reconcile(self.conn,self.settings),{'b':'catalog.db','c':'other.db'})

    def test_registry_change_rechecked_in_write_transaction(self):
        sr.reconcile(self.conn,self.settings)
        changed=self.config(('a','catalog.db'),('b','catalog.db'),('c','other.db'))
        original=sd._transaction
        @contextmanager
        def racing(connection):
            with closing(sqlite3.connect(self.path)) as other,other:
                other.execute("INSERT INTO sync_host_registry VALUES ('c','different.db')")
            with original(connection): yield
        with patch.object(sd,'_transaction',racing),self.assertRaisesRegex(ValueError,'route changed'):
            sr.reconcile(self.conn,changed)
        self.assertEqual(sr.recipients(self.conn,self.settings),{'b':'catalog.db','c':'different.db'})

    def test_registry_missing_peer_needs_write_and_recovers(self):
        sr.reconcile(self.conn,self.settings)
        changed=self.config(('a','catalog.db'),('b','catalog.db'),('c','other.db'))
        with self.reserved_writer(),self.assertRaises(sqlite3.OperationalError): sr.reconcile(self.conn,changed)
        self.assertEqual(sr.reconcile(self.conn,changed),{'b':'catalog.db','c':'other.db'})

    def test_duplicate_receipt_readonly_and_ack_republication(self):
        self.assertEqual(self.consume(),sc.APPLIED)
        with self.reserved_writer(),self.readonly():
            self.assertEqual(self.consume(),sc.DUPLICATE)
            self.assertIsNotNone(sd.publish_receipt(self.conn,self.transport,self.data,**self.route))
        self.assertEqual(self.conn.execute('SELECT show FROM pictures').fetchone()[0],0)

    def test_duplicate_conflict_readonly(self):
        self.consume(); body=sm.decode_message(self.data); body['changes']={'show':True}
        with self.reserved_writer(),self.readonly(),self.assertRaises(sc.MessageConflict):
            self.consume(sm._encode(body))

    def test_new_receipt_requires_writer(self):
        with self.reserved_writer(),self.assertRaises(sqlite3.OperationalError): self.consume()
        self.assertEqual(self.consume(),sc.APPLIED)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0],1)

    def test_absent_and_acknowledged_outbox_readonly(self):
        with self.reserved_writer(),self.readonly(): self.assertEqual(self.deliver(),dict(published=0,acknowledged=0,errors={}))
        self.queue(); self.deliver()
        (self.transport/sd.acknowledgement_name(self.out)).write_bytes(sd.acknowledgement_bytes(self.out))
        self.assertEqual(self.deliver()['acknowledged'],1)
        before=sd.status(self.conn,sender='a')
        with self.reserved_writer(),self.readonly(): self.assertEqual(self.deliver(),dict(published=0,acknowledged=0,errors={}))
        self.assertEqual(sd.status(self.conn,sender='a'),before)

    def test_pending_outbox_requires_writer_and_recovers(self):
        self.queue()
        with self.reserved_writer(),self.assertRaises(sqlite3.OperationalError): self.deliver()
        self.assertEqual(sd.status(self.conn,sender='a')['attempts'],0)
        self.assertEqual(self.deliver()['published'],1)
        self.assertEqual(sd.status(self.conn,sender='a')['attempts'],1)

    def test_caller_transaction_not_disturbed_by_fast_paths(self):
        sr.reconcile(self.conn,self.settings); self.consume(); self.conn.execute('BEGIN')
        for call in (lambda:sr.reconcile(self.conn,self.settings),self.consume,self.deliver):
            with self.assertRaises(ValueError):call()
            self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
