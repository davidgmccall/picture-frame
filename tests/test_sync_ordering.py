"""Conflict resolution tests with independent disposable local catalogs."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import uuid
from pictureframe import sync_messages as sm, sync_consumer as sc, sync_delivery as sd, sync_ordering as so


class OrderingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = 'frame.db'
        self.path = 'Camera Uploads/a.jpg'
        self.a = self.database('a')
        self.b = self.database('b')

    def database(self, host):
        directory = self.root / host
        directory.mkdir(exist_ok=True)
        conn = sqlite3.connect(directory / self.catalog, timeout=.2)
        self.addCleanup(conn.close)
        conn.executescript('''CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER);
            CREATE TABLE text_keeps(path TEXT PRIMARY KEY);''')
        conn.execute('INSERT INTO pictures VALUES (?,0,NULL,1)', (self.path,))
        conn.commit()
        return conn

    def msg(self, **kwargs):
        return sm.new_message(**(dict(sender='c', recipient='a', catalog=self.catalog, path=self.path,
                                     changes={'show':False}, logical_clock=1) | kwargs))

    def apply(self, data, conn=None, host='a'):
        return sc.consume_message(self.a if conn is None else conn, data, recipient=host, catalog=self.catalog)

    def row(self, conn=None):
        return (self.a if conn is None else conn).execute('SELECT rotation,rotation_mirror,show FROM pictures').fetchone()

    def edit(self, conn, host, recipients, changes):
        return so.queue_edit(conn, sender=host, recipients={r:self.catalog for r in recipients}, path=self.path, changes=changes)

    def test_reverse_order_stale_is_receipted(self):
        newer = self.msg(logical_clock=4, changes={'show':True})
        older = self.msg(logical_clock=2)
        self.apply(newer); self.assertEqual(self.apply(older), sc.APPLIED)
        self.assertEqual(self.row()[2],1)
        self.assertEqual(self.apply(older), sc.DUPLICATE)
        self.assertIsNotNone(sd.publish_receipt(self.a,self.root,older,recipient='a',catalog=self.catalog))

    def test_two_offline_writers_converge(self):
        a_to_b, a_to_c = self.edit(self.a,'a',['b','c'],{'show':False})
        b_to_a, b_to_c = self.edit(self.b,'b',['a','c'],{'show':True})
        self.apply(b_to_a); self.apply(a_to_b,self.b,'b')
        c = self.database('c'); d = self.database('d')
        self.apply(a_to_c,c,'c'); self.apply(b_to_c,c,'c')
        # Reuse the exact same destination identity in a second isolated catalog.
        self.apply(b_to_c,d,'c'); self.apply(a_to_c,d,'c')
        self.assertEqual([self.row(x)[2] for x in (self.a,self.b,c,d)], [1]*4)

    def test_independent_fields_and_rotation_pair(self):
        self.apply(self.msg(logical_clock=8, changes={'rotation':90,'rotation_mirror':True}))
        self.apply(self.msg(logical_clock=2, changes={'rotation':180,'rotation_mirror':False,'show':False,'keep_text':True}))
        self.assertEqual(self.row(),(90,1,0))
        self.assertEqual(self.a.execute('SELECT path FROM text_keeps').fetchone(),(self.path,))

    def test_clock_observed_then_local_edit_even_wrong_wall_clock(self):
        with patch.object(sm.time,'time_ns',return_value=999999):
            self.apply(self.msg(logical_clock=100))
        with patch.object(sm.time,'time_ns',return_value=1):
            data, = self.edit(self.a,'a',['b'],{'show':True})
        self.assertEqual(sm.decode_message(data)['logical_clock'],101)
        self.apply(data,self.b,'b')
        self.assertEqual(self.row(self.b)[2],1)

    def test_fanout_same_event_distinct_ids_and_durable_restart(self):
        data = self.edit(self.a,'a',['b','c','offline'],{'show':False})
        bodies = list(map(sm.decode_message,data))
        self.assertEqual(len({b['event_id'] for b in bodies}),1)
        self.assertEqual(len({b['id'] for b in bodies}),3)
        with closing(sqlite3.connect(self.root/'a'/self.catalog)) as reopened:
            self.assertEqual(sd.status(reopened,sender='a')['pending'],3)
            next_data, = self.edit(reopened,'a',['b'],{'show':True})
            self.assertEqual(sm.decode_message(next_data)['logical_clock'],2)

    def test_edit_enqueue_failure_rolls_back_all(self):
        with patch.object(sd,'enqueue',side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError): self.edit(self.a,'a',['b'],{'show':False})
        self.assertEqual(self.row()[2],1)
        self.assertEqual(sd.status(self.a,sender='a')['pending'],0)
        data, = self.edit(self.a,'a',['b'],{'show':False})
        self.assertEqual(sm.decode_message(data)['logical_clock'],1)

    def test_legacy_message_cannot_override_versioned_field(self):
        self.apply(self.msg(logical_clock=4,changes={'show':True}))
        self.apply(self.msg(logical_clock=None,changes={'show':False,'rotation':90,'rotation_mirror':False}))
        self.assertEqual(self.row(),(90,0,1))

    def test_path_alias_uses_same_version(self):
        self.apply(self.msg(logical_clock=7,changes={'show':True}))
        self.apply(self.msg(logical_clock=1,path='CameraUploads/a.jpg'))
        self.assertEqual(self.row()[2],1)
        self.assertEqual(self.a.execute('SELECT count(*) FROM sync_field_versions').fetchone(),(1,))

    def test_reused_counter_tie_break_event_and_conflicting_values(self):
        events = sorted([uuid.uuid4().hex,uuid.uuid4().hex])
        self.apply(self.msg(event_id=events[1],changes={'show':True}))
        self.apply(self.msg(event_id=events[0]))
        self.assertEqual(self.row()[2],1)
        with self.assertRaises(ValueError): self.apply(self.msg(event_id=events[1]))
        self.assertEqual(self.row()[2],1)

    def test_v2_filename_validation_and_delivery(self):
        data, = self.edit(self.a,'a',['b'],{'show':False})
        path = sm.publish_message(self.root,data)
        self.assertTrue(path.name.startswith('pf-update-v2-'))
        self.assertEqual(sm.read_message(path),sm.decode_message(data))
        wrong = path.with_name(path.name.replace('-v2-','-v1-')); wrong.write_bytes(data)
        with self.assertRaises(ValueError): sc.consume_file(self.b,wrong,recipient='b',catalog=self.catalog)
        self.assertEqual(sc.consume_file(self.b,path,recipient='b',catalog=self.catalog),sc.APPLIED)
        sd.publish_receipt(self.b,self.root,data,recipient='b',catalog=self.catalog)
        self.assertEqual(sd.deliver_pending(self.a,self.root,sender='a')['acknowledged'],1)

    def test_invalid_versions_and_clock_values(self):
        for clock in (False,0,-1,2**63-1,1.5):
            with self.subTest(clock=clock), self.assertRaises(ValueError): self.msg(logical_clock=clock)
        with self.assertRaises(ValueError): self.msg(event_id='invalid')
        with self.assertRaises(ValueError): self.edit(self.a,'a',['a'],{'show':False})
        self.assertEqual(self.row()[2],1)

    def test_missing_photo_deferred_then_versioned(self):
        data = self.msg(path='later.jpg',logical_clock=50)
        self.assertEqual(self.apply(data),sc.DEFERRED)
        self.a.execute("INSERT INTO pictures VALUES ('later.jpg',0,NULL,1)"); self.a.commit()
        self.assertEqual(self.apply(data),sc.APPLIED)
        self.assertEqual(self.a.execute('SELECT counter FROM sync_logical_clock').fetchone(),(50,))


    def test_transaction_and_invalid_edit_inputs(self):
        body = sm.decode_message(self.msg())
        with self.assertRaisesRegex(ValueError, 'active transaction'):
            so.apply_fields(self.a, self.path, body)
        args = dict(sender='a', recipients={'b': self.catalog}, path=self.path, changes={'show': False})
        with self.assertRaisesRegex(ValueError, 'active transaction'):
            so.queue_edit_in_transaction(self.a, **args)
        for overrides, error in (({'sender': 'invalid/name'}, 'Invalid sender'),
                                 ({'recipients': {}}, 'Configured recipients'),
                                 ({'recipients': []}, 'Configured recipients'),
                                 ({'path': 'missing.jpg'}, 'Photo not found')):
            with self.subTest(overrides=overrides):
                with self.assertRaisesRegex(ValueError, error):
                    so.queue_edit(self.a, **(args | overrides))
                self.assertFalse(self.a.in_transaction)
                self.assertEqual(self.row(), (0, None, 1))
        self.assertEqual(sd.status(self.a, sender='a')['pending'], 0)


if __name__ == '__main__': unittest.main()
