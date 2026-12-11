import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from pictureframe import sync_messages as sm, sync_consumer as sc, sync_delivery as sd


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.transport = self.root / 'transport'
        self.transport.mkdir()
        self.sender = self.root / 'sender.db'
        self.recipient = self.root / 'recipient.db'
        for path in (self.sender, self.recipient):
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute('CREATE TABLE pictures(path TEXT PRIMARY KEY, rotation INTEGER, rotation_mirror INTEGER, show INTEGER)')
                conn.execute('CREATE TABLE text_keeps(path TEXT PRIMARY KEY)')
                conn.execute("INSERT INTO pictures VALUES ('photo.jpg',0,NULL,1)")
        self.conn = sqlite3.connect(self.sender, timeout=.1)
        self.addCleanup(self.conn.close)

    def message(self, recipient='raspad', catalog='recipient.db'):
        return sm.new_message(sender='clevo', recipient=recipient, catalog=catalog,
                              path='photo.jpg', changes={'show':False})

    def queue(self, data):
        with self.conn:
            self.conn.execute('BEGIN IMMEDIATE')
            return sd.enqueue(self.conn, data, sender='clevo')

    def deliver(self, **kwargs):
        return sd.deliver_pending(self.conn, self.transport, sender='clevo', **kwargs)

    def counts(self):
        return sd.status(self.conn, sender='clevo')

    def apply(self, data):
        with closing(sqlite3.connect(self.recipient)) as conn:
            result = sc.consume_message(conn, data, recipient='raspad', catalog='recipient.db')
            sd.publish_receipt(conn, self.transport, data, recipient='raspad', catalog='recipient.db')
            return result

    def test_edit_and_enqueue_rollback_together(self):
        data = self.message()
        self.conn.execute('UPDATE pictures SET show=0')
        sd.enqueue(self.conn, data, sender='clevo')
        self.conn.rollback()
        self.assertEqual(self.counts()['pending'], 0)
        self.assertEqual(self.conn.execute('SELECT show FROM pictures').fetchone()[0], 1)

    def test_requires_caller_transaction_and_valid_sender(self):
        with self.assertRaises(ValueError): sd.enqueue(self.conn, self.message(), sender='clevo')
        self.conn.execute('BEGIN')
        with self.assertRaises(ValueError): sd.enqueue(self.conn, self.message(), sender='raspad')
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()

    def test_enqueue_idempotent_and_conflict(self):
        data = self.message()
        self.assertTrue(self.queue(data)); self.assertFalse(self.queue(data))
        body = sm.decode_message(data); body['changes'] = {'show':True}
        with self.assertRaises(ValueError): self.queue(sm._encode(body))
        self.assertEqual(self.counts()['pending'], 1)

    def test_offline_recipient_no_expiration_and_sender_restart(self):
        with patch.object(sm.time, 'time_ns', return_value=1): data = self.message()
        self.queue(data)
        for _ in range(3):
            self.assertEqual(self.deliver()['published'], 1)
            self.assertEqual(self.counts()['pending'], 1)
        self.conn.close()
        # The sender is offline while the recipient applies the published file.
        self.assertEqual(self.apply((self.transport / sm.message_name(data)).read_bytes()), sc.APPLIED)
        self.conn = sqlite3.connect(self.sender); self.addCleanup(self.conn.close)
        self.assertEqual(self.deliver()['acknowledged'], 1)
        self.assertEqual(self.counts()['pending'], 0)
        self.assertEqual(self.counts()['acknowledged'], 1)
        self.assertTrue((self.transport / sm.message_name(data)).exists())

    def test_offline_sender_transport_unavailable_then_retry(self):
        data = self.message(); self.queue(data)
        self.transport.rmdir()
        self.assertEqual(len(self.deliver()['errors']), 1)
        self.assertEqual(self.counts()['pending'], 1)
        self.transport.mkdir()
        self.assertEqual(self.deliver()['published'], 1)
        self.apply(data)
        self.assertEqual(self.deliver()['acknowledged'], 1)

    def test_offline_recipient_does_not_starve_other_recipient(self):
        offline = self.message('offline', 'offline.db'); online = self.message()
        self.queue(offline); self.queue(online)
        self.deliver(limit=1)
        self.deliver(limit=1)
        self.assertTrue((self.transport / sm.message_name(online)).exists())
        self.apply(online)
        for _ in range(3): self.deliver(limit=1)
        self.assertEqual(self.counts()['pending'], 1)
        self.assertEqual(self.counts()['acknowledged'], 1)

    def test_lost_ack_republished_after_duplicate(self):
        data = self.message(); self.queue(data); self.deliver(); self.apply(data)
        (self.transport / sd.acknowledgement_name(data)).unlink()
        self.deliver()
        with closing(sqlite3.connect(self.recipient)) as conn, conn:
            conn.execute('UPDATE pictures SET show=1')
        self.assertEqual(self.apply(data), sc.DUPLICATE)
        self.assertEqual(self.deliver()['acknowledged'], 1)
        with closing(sqlite3.connect(self.recipient)) as conn:
            self.assertEqual(conn.execute('SELECT show FROM pictures').fetchone()[0], 1)

    def test_receipt_not_published_before_commit_or_for_wrong_route(self):
        data = self.message()
        with closing(sqlite3.connect(self.recipient)) as conn:
            self.assertIsNone(sd.publish_receipt(conn, self.transport, data, recipient='raspad', catalog='recipient.db'))
            conn.execute('BEGIN')
            with self.assertRaises(ValueError): sd.publish_receipt(conn, self.transport, data, recipient='raspad', catalog='recipient.db')
            conn.rollback()
            with self.assertRaises(ValueError): sd.publish_receipt(conn, self.transport, data, recipient='other', catalog='recipient.db')
        self.assertFalse((self.transport / sd.acknowledgement_name(data)).exists())

    def test_invalid_ack_does_not_confirm_delivery(self):
        data = self.message(); self.queue(data); self.deliver()
        ack = self.transport / sd.acknowledgement_name(data)
        ack.write_bytes(sd.acknowledgement_bytes(self.message()))
        self.assertEqual(len(self.deliver()['errors']), 1)
        self.assertEqual(self.counts()['pending'], 1)
        ack.unlink(); self.apply(data)
        self.assertEqual(self.deliver()['acknowledged'], 1)

    def test_ack_publication_failure_after_commit_recovers(self):
        data = self.message(); self.queue(data); self.deliver()
        with patch.object(sd.os, 'replace', side_effect=OSError('offline')):
            with self.assertRaises(OSError): self.apply(data)
        self.assertEqual(list(self.transport.glob('*.part')), [])
        self.assertEqual(self.apply(data), sc.DUPLICATE)
        self.assertEqual(self.deliver()['acknowledged'], 1)

    def test_failed_photo_deferred_without_ack(self):
        data = self.message()
        with closing(sqlite3.connect(self.recipient)) as conn, conn:
            conn.execute('DELETE FROM pictures')
        self.assertEqual(self.apply(data), sc.DEFERRED)
        self.assertFalse((self.transport / sd.acknowledgement_name(data)).exists())

    def test_independent_process_publisher_and_receiver(self):
        data = self.message(); self.queue(data)
        env = dict(os.environ, PYTHONPATH=str(Path(sm.__file__).resolve().parent.parent))
        code = '''import sqlite3,sys
from pictureframe import sync_delivery as d
with sqlite3.connect(sys.argv[1]) as c: print(d.deliver_pending(c,sys.argv[2],sender='clevo'))
'''
        subprocess.run([sys.executable,'-c',code,str(self.sender),str(self.transport)],env=env,check=True,timeout=15,capture_output=True)
        code = '''import sqlite3,sys
from pathlib import Path
from pictureframe import sync_delivery as d,sync_consumer as c
with sqlite3.connect(sys.argv[1]) as db:
 data=Path(sys.argv[3]).read_bytes(); c.consume_message(db,data,recipient='raspad',catalog='recipient.db'); d.publish_receipt(db,sys.argv[2],data,recipient='raspad',catalog='recipient.db')
'''
        subprocess.run([sys.executable,'-c',code,str(self.recipient),str(self.transport),str(self.transport/sm.message_name(data))],env=env,check=True,timeout=15,capture_output=True)
        self.assertEqual(self.deliver()['acknowledged'], 1)

    def test_transaction_ownership_and_rollback(self):
        self.conn.execute('BEGIN')
        with self.assertRaisesRegex(ValueError, 'idle connection'), sd._transaction(self.conn):
            self.fail('Active caller transaction must not be entered')
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        for early_rollback in (False, True):
            with self.subTest(early_rollback=early_rollback):
                with self.assertRaisesRegex(RuntimeError, 'injected'), sd._transaction(self.conn):
                    self.conn.execute('UPDATE pictures SET show=0')
                    if early_rollback:
                        self.conn.rollback()
                    raise RuntimeError('injected')
                self.assertFalse(self.conn.in_transaction)
                self.assertEqual(self.conn.execute('SELECT show FROM pictures').fetchone()[0], 1)
        with closing(sqlite3.connect(':memory:')) as memory:
            with self.assertRaisesRegex(ValueError, 'file-backed'):
                sd.deliver_pending(memory, self.transport, sender='clevo')
        for limit in (True, 0, 1001):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, 'batch size'):
                self.deliver(limit=limit)

    def test_ack_existing_and_racing_publication(self):
        data = self.message()
        expected = sd.acknowledgement_bytes(data)
        path = self.transport / sd.acknowledgement_name(data)
        real_mkstemp = sd.tempfile.mkstemp
        path.write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError, 'unexpected content'):
            sd._publish_ack(self.transport, data)
        self.assertEqual(path.read_bytes(), b'wrong')
        for contents in (expected, b'wrong'):
            path.unlink()
            def racing(*args, **kwargs):
                result = real_mkstemp(*args, **kwargs)
                path.write_bytes(contents)
                return result
            with self.subTest(contents_match=contents == expected), patch.object(sd.tempfile, 'mkstemp', side_effect=racing):
                if contents == expected:
                    self.assertEqual(sd._publish_ack(self.transport, data), path)
                else:
                    with self.assertRaisesRegex(ValueError, 'unexpected content'):
                        sd._publish_ack(self.transport, data)
                self.assertEqual(path.read_bytes(), contents)
                self.assertFalse(list(self.transport.glob('*.part')))

    def test_receipt_and_outbox_integrity(self):
        data = self.message()
        self.apply(data)
        other = self.message()
        with closing(sqlite3.connect(self.recipient)) as conn:
            route = dict(recipient='raspad', catalog='recipient.db')
            self.assertIsNone(sd.publish_receipt(conn, self.transport, other, **route))
            body = sm.decode_message(data)
            body['changes'] = {'show': True}
            with self.assertRaisesRegex(ValueError, 'receipt does not match'):
                sd.publish_receipt(conn, self.transport, sm._encode(body), **route)
        self.queue(data)
        with self.conn:
            self.conn.execute('UPDATE sync_message_outbox SET data=?', (other,))
        result = self.deliver()
        self.assertEqual(result['errors'], {sm.decode_message(data)['id']: 'Outbox row does not match message'})
        self.assertEqual(self.counts()['pending'], 1)
        self.assertEqual(result['published'], 0)
