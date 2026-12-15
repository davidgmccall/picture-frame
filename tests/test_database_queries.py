"""Integration tests for picture queries using disposable SQLite files."""
from contextlib import closing
import datetime
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from test_support import load_database, temporary_root


class DatabaseQueryTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.db.logger = Mock()
        self.path = str(temporary_root(self) / 'pictures.db')
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            for i, show, shown in [(1, 1, None), (2, 1, '2025-02-01 00:00:00'), (3, 0, '2025-02-02 00:00:00'), (4, 0, None)]:
                conn.execute('insert into pictures (id,path,timestamp,year,month,day,rotation,show,lastShownTS) values (?,?,?,?,?,?,?,?,?)', (i, str(i), f'2025-01-0{i} 00:00:00', 2025, 1, i, 0, show, shown))
            conn.execute("insert into person values (1,'Alice')")
            conn.execute('insert into people(person_id,picture_id) values (1,2)')
            conn.execute("insert into grp_name values (1,'Family')")
            conn.execute('insert into groups(group_id,person_id) values (1,1)')

    def ids(self, rows):
        return [row['id'] for row in rows]

    def test_remove_missing_picture(self):
        self.assertFalse(self.db.remove_missing_picture(self.path, '2'))
        self.assertIsNotNone(self.db.get_by_id(self.path, 2))
        self.assertIsNotNone(self.db.get_by_id(self.path, 1))
        self.assertEqual(len(self.db.fetchall(self.path, 'select * from people where picture_id=2')), 1)
        self.db.remove_missing_picture(self.path, '2')

    def test_selection_and_people(self):
        cutoff = datetime.datetime(2025, 3, 1)
        self.assertEqual(self.ids(self.db.get_older_than(self.path, cutoff)), [1, 2])
        self.assertEqual(self.ids(self.db.get_this_day(self.path, cutoff, 1, 1)), [1])
        self.assertEqual(self.ids(self.db.get_older_than(self.path, datetime.datetime(2025, 1, 1))), [1])
        self.assertEqual([tuple(r) for r in self.db.get_groups(self.path)], [('Family', 'Alice')])
        self.db.assign_people(['Alice'])
        self.assertEqual(self.ids(self.db.get_older_than(self.path, cutoff)), [2])
        self.assertEqual(self.db.get_this_day(self.path, cutoff, 1, 1), [])

    def test_eligible_picture_order_and_cutoff(self):
        db, p = self.db, self.path
        cutoff = datetime.datetime(2025, 2, 1)
        with db.Connection(p, copy=False, import_db=False) as conn:
            conn.execute("insert into pictures (id,path,timestamp,year,month,day,rotation,show,lastShownTS) values (5,'5','2026-01-01 00:00:00',2026,1,1,0,1,NULL)")
            conn.execute("insert into pictures (id,path,timestamp,year,month,day,rotation,show,lastShownTS) values (6,'6','2024-01-01 00:00:00',2024,1,1,0,1,'2025-01-01 00:00:00')")
        self.assertEqual(self.ids(db.get_older_than(p, cutoff)), [5, 1, 6])
        self.assertEqual(self.ids(db.get_this_day(p, cutoff, 1, 1)), [5, 1, 6])
        self.assertEqual(db.get_this_day(p, cutoff, 1, 2), [])
        db.assign_people(['Alice'])
        self.assertEqual(db.get_older_than(p, cutoff), [])
        self.assertEqual(self.ids(db.get_this_day(p, datetime.datetime(2025, 3, 1), 1, 2)), [2])

    def test_people_names_are_bound_as_values(self):
        db, p = self.db, self.path
        name = 'O\'Brien "Family"'
        with db.Connection(p, copy=False, import_db=False) as conn:
            conn.execute('insert into person values (?,?)', (2, name))
            conn.execute('insert into people(person_id,picture_id) values (2,1)')
        cutoff = datetime.datetime(2025, 3, 1)
        db.assign_people([name, 'Alice'])
        self.assertEqual(self.ids(db.get_older_than(p, cutoff)), [1, 2])
        db.assign_people([name])
        self.assertEqual(self.ids(db.get_this_day(p, cutoff, 1, 1)), [1])
        db.assign_people(['unknown " name'])
        self.assertEqual(db.get_older_than(p, cutoff), [])
        self.assertEqual(db.get_num_displayed(p), 0)
        db.assign_people([])
        self.assertEqual(self.ids(db.get_older_than(p, cutoff)), [1, 2])

    def test_sql_metacharacters_remain_bound_values(self):
        db, p = self.db, self.path
        payload = "x') OR 1=1 --"
        cutoff = datetime.datetime(2025, 3, 1)
        db.assign_people([payload])
        self.assertEqual(db.get_older_than(p, cutoff), [])
        self.assertEqual(db.choose_older_than(p, cutoff, lambda _: self.fail('unexpected row')), (None, ''))
        db.assign_people([])
        self.assertEqual(db.get_this_day(p, cutoff, payload, 1), [])
        row = db.get_by_id(p, 2)
        for review in (False, True):
            db.IN_REVIEW = review
            self.assertEqual(db.get_num_displayed(p, (payload,)), db.get_num_displayed(p))
            self.assertEqual(db.get_shown_index(p, row, (payload,)), db.get_shown_index(p, row))
        self.assertEqual(db.fetchone(p, 'select count(*) from pictures')[0], 4)

    def test_literal_metacharacters_with_combined_filters(self):
        db, p = self.db, self.path
        name = "O'Brien') OR 1=1 --"
        shown_path = "shown') OR 1=1 --.jpg"
        review_path = 'review"?;--.jpg'
        with db.Connection(p, copy=False, import_db=False) as conn:
            conn.execute('insert into person values (?,?)', (2, name))
            for picture_id in (2, 3, 4):
                conn.execute('insert into people(person_id,picture_id) values (?,?)',
                             (2, picture_id))
            conn.execute('update pictures set path=? where id=2', (shown_path,))
            conn.execute('update pictures set path=? where id=3', (review_path,))

        cutoff = datetime.datetime(2025, 3, 1)
        db.assign_people([name])
        self.assertEqual(self.ids(db.get_older_than(p, cutoff)), [2])
        self.assertEqual(self.ids(db.get_this_day(p, cutoff, 1, 2)), [2])
        self.assertEqual(db.get_this_day(p, cutoff, 1, 1), [])
        row, count = db.choose_older_than(p, cutoff, lambda n: (0, str(n)))
        self.assertEqual((row['id'], count), (2, '1'))
        db.assign_people([name, 'Alice'])
        self.assertEqual(db.get_num_displayed(p), 2)
        # The history query binds people before paths, despite the other
        # exclusion queries binding paths before people.
        self.assertEqual(db.get_num_displayed(p, (shown_path, 'absent?')), 1)
        self.assertEqual(db.get_num_displayed(p, (shown_path, review_path)), 0)
        self.assertEqual(db.get_shown_index(p, row, (review_path, 'absent?')), 1)

        db.IN_REVIEW = True
        review_row = db.get_by_id(p, 3)
        self.assertEqual(db.get_num_displayed(p), 2)
        self.assertEqual(db.get_num_displayed(p, (review_path, 'absent?')), 1)
        self.assertEqual(db.get_num_displayed(p, (review_path, '4')), 0)
        self.assertEqual(db.get_shown_index(p, review_row), 2)
        self.assertEqual(db.get_shown_index(p, review_row, ('4', 'absent?')), 1)
        self.assertEqual(db.get_by_id(p, 2)['path'], shown_path)
        self.assertEqual(db.get_by_id(p, 3)['path'], review_path)
        self.assertEqual(db.fetchone(p, 'select count(*) from pictures')[0], 4)

    def test_selection_indexes_migrate_existing_database(self):
        cutoff = datetime.datetime(2025, 3, 1)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('DROP INDEX pictures_anniversary_idx')
            conn.execute('DROP INDEX pictures_eligible_idx')
            conn.execute("insert into pictures (id,path,timestamp,year,month,day,rotation,show,lastShownTS) values (5,'5','2025-01-01 00:00:00',2025,1,1,0,1,NULL)")
            expected = [r[0] for r in conn.execute(
                'SELECT id FROM pictures WHERE show=1 AND (lastShownTS < ? OR lastShownTS IS NULL) ORDER BY lastShownTS ASC,timestamp DESC', (cutoff,))]
        self.assertEqual(self.ids(self.db.get_older_than(self.path, cutoff)), expected)
        self.assertEqual(self.ids(self.db.get_this_day(self.path, cutoff, 1, 1)), [1, 5])
        with closing(sqlite3.connect(self.path)) as conn, conn:
            names = {r[1] for r in conn.execute('PRAGMA index_list(pictures)')}
            self.assertTrue({'pictures_anniversary_idx', 'pictures_eligible_idx'} <= names)
        self.db.update_show(self.path, 1, 0)
        self.assertEqual(self.ids(self.db.get_this_day(self.path, cutoff, 1, 1)), [5])
        self.db.assign_people(['Alice'])
        self.assertEqual(self.ids(self.db.get_older_than(self.path, cutoff)), [2])

    def test_navigation_indexes_migrate_existing_database(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('DROP INDEX pictures_history_idx')
            conn.execute('DROP INDEX pictures_review_idx')
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            self.assertTrue(conn._schema_ready())
            for query, index in (
                ('SELECT * FROM pictures WHERE lastShownTS IS NOT NULL ORDER BY lastShownTS DESC LIMIT 99', 'pictures_history_idx'),
                ('SELECT * FROM pictures WHERE show=0 ORDER BY timestamp DESC LIMIT 1', 'pictures_review_idx'),
            ):
                plan = conn.fetchall('EXPLAIN QUERY PLAN ' + query)
                self.assertIn(index, str([tuple(row) for row in plan]))
        self.assertEqual(self.db.home(self.path, None)['id'], 3)
        self.db.IN_REVIEW = True
        self.assertEqual(self.db.home(self.path, None)['id'], 4)

    def test_photo_dimension_migration_preserves_catalog_rows(self):
        with closing(sqlite3.connect(self.path)) as raw, raw:
            for statement in (
                'ALTER TABLE pictures DROP COLUMN width',
                'ALTER TABLE pictures DROP COLUMN height',
                'ALTER TABLE pictures DROP COLUMN dimensions_file_stamp',
            ):
                raw.execute(statement)
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            self.assertTrue(conn._schema_ready())
            row = conn.fetchone('SELECT * FROM pictures WHERE id=2')
            self.assertEqual(row['path'], '2')
            self.assertEqual(row['lastShownTS'], datetime.datetime(2025, 2, 1))
            self.assertIsNone(row['width'])
            self.assertIsNone(row['height'])
            self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')

    def test_manual_rotation_migrates_and_round_trips_through_import(self):
        with closing(sqlite3.connect(self.path)) as raw, raw:
            raw.execute('ALTER TABLE pictures DROP COLUMN rotation_mirror')
        row = self.db.update_manual_rotation(self.path, 2, 0, True)
        self.assertEqual((row['rotation'], row['rotation_mirror']), (0, 1))
        self.assertIsNone(self.db.get_by_id(self.path, 1)['rotation_mirror'])
        source = Path(self.path).with_name('import.db')
        with self.db.Connection(source, copy=False, import_db=False) as import_db:
            import_db.execute("INSERT INTO pictures(path,rotation,show,rotation_mirror) VALUES ('2',0,1,0)")
        with self.db.Connection(self.path, copy=False, import_db=False) as target:
            self.db.merge_db(target, source, remove=False)
            self.assertEqual(tuple(target.fetchone("SELECT rotation,rotation_mirror FROM pictures WHERE id=2")), (0, 0))
        with self.db.Connection(source, copy=False, import_db=False) as import_db:
            import_db.execute("UPDATE pictures SET show=0,rotation_mirror=NULL WHERE path='2'")
        with self.db.Connection(self.path, copy=False, import_db=False) as target:
            self.db.merge_db(target, source, remove=False)
            self.assertEqual(tuple(target.fetchone("SELECT show,rotation_mirror FROM pictures WHERE id=2")), (0, 0))

    def test_existing_schema_skips_initialization(self):
        with patch.object(self.db.Connection, '_initialize_schema') as initialize:
            with self.db.Connection(self.path, copy=False, import_db=False) as conn:
                self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 4)
            initialize.assert_not_called()
        Path(self.path).unlink()
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            self.assertTrue(conn._schema_ready())
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 0)

    def test_choose_older_than_matches_ordered_rows(self):
        db, p = self.db, self.path
        cutoff = datetime.datetime(2025, 3, 1)
        for people in ([], ['Alice'], ['missing']):
            db.assign_people(people)
            rows = db.get_older_than(p, cutoff)
            for offset, expected in enumerate(rows):
                row, name = db.choose_older_than(p, cutoff, lambda count, offset=offset: (offset, str(count)))
                self.assertEqual(tuple(row), tuple(expected))
                self.assertEqual(name, str(len(rows)))
            if not rows:
                self.assertEqual(db.choose_older_than(p, cutoff, lambda count: self.fail('empty')), (None, ''))

    def test_selection_uses_same_people_snapshot(self):
        db, p = self.db, self.path
        cutoff = datetime.datetime(2025, 3, 1)
        db.assign_people(['Alice'])
        expected = db.get_older_than(p, cutoff)[0]

        def choose(count):
            self.assertEqual(count, 1)
            db.assign_people(['missing'])
            return 0, 'snapshot'

        row, name = db.choose_older_than(p, cutoff, choose)
        self.assertEqual(tuple(row), tuple(expected))
        self.assertEqual(name, 'snapshot')
        self.assertEqual(db.get_older_than(p, cutoff), [])

    def test_normal_navigation(self):
        db, p = self.db, self.path
        first, last = db.home(p, None), db.end(p, None)
        self.assertEqual((first['id'], last['id']), (3, 2))
        self.assertEqual(db.prior(p, first)['id'], 2)
        self.assertEqual(db.next(p, last)['id'], 3)
        self.assertIsNone(db.prior(p, last))
        self.assertIsNone(db.next(p, first))
        self.assertEqual(db.get_shown_index(p, last), 2)
        self.assertEqual(db.get_num_displayed(p), 2)
        db.assign_people(['Nobody'])
        self.assertIsNone(db.end(p, None))
        self.assertEqual(db.get_shown_index(p, last), 1)

    def test_display_review_mode_controls_real_queries(self):
        from test_support import load_display
        m = load_display()
        m.picturesDB5 = self.db
        d = m.Display.__new__(m.Display)
        d.webServerProcess = None
        d.home = Mock()
        d.setAnimation = Mock()
        d.reviewDoNotShowImages()
        self.assertTrue(self.db.IN_REVIEW)
        self.assertEqual(self.db.home(self.path, None)['id'], 4)
        d._dispatchWebCommand('/start')
        self.assertFalse(self.db.IN_REVIEW)
        self.assertEqual(self.db.home(self.path, None)['id'], 3)
        d.setAnimation.assert_called_once_with(True)
        d._dispatchWebCommand('/unknown')
        self.assertEqual(d.home.call_count, 2)

    def test_review_navigation(self):
        db, p = self.db, self.path
        db.IN_REVIEW = True
        first, last = db.home(p, None), db.end(p, None)
        self.assertEqual((first['id'], last['id']), (4, 3))
        self.assertEqual(db.next(p, first)['id'], 3)
        self.assertEqual(db.prior(p, last)['id'], 4)
        self.assertIsNone(db.next(p, last))
        self.assertIsNone(db.prior(p, first))
        self.assertEqual(db.get_shown_index(p, last), 2)
        self.assertEqual(db.get_num_displayed(p), 2)

    def test_updates_persist(self):
        db, p = self.db, self.path
        stamp = datetime.datetime(2025, 3, 1)
        self.assertEqual(db.update_rotation(p, 1, 90)['rotation'], 90)
        self.assertEqual(db.update_show(p, 1, 0)['show'], 0)
        self.assertEqual(db.update_last_shown_ts(p, 1, stamp)['lastShownTS'], stamp)
        row = db.get_by_id(p, 1)
        self.assertEqual((row['rotation'], row['show'], row['lastShownTS']), (90, 0, stamp))
        self.assertIsNone(db.get_by_id(p, 999))

    def test_recent_count(self):
        now = datetime.datetime.now()
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            conn.execute('update pictures set timestamp=? where id=1', (now-datetime.timedelta(hours=2),))
            conn.execute('update pictures set timestamp=? where id=2', (now+datetime.timedelta(days=1),))
            conn.execute('update pictures set timestamp=? where id in (3,4)', (now-datetime.timedelta(days=10),))
        self.assertEqual(self.db.get_num_new_past_days(self.path, 1), 1)
        self.assertEqual(self.db.get_num_new_past_days(self.path, 20), 3)

    def test_unavailable_counts(self):
        db, p = self.db, self.path
        row = db.fetchone(p, "select * from pictures where id=2")
        self.assertEqual(db.get_shown_index(p, row, ("3",)), 1)
        self.assertEqual(db.get_num_displayed(p, ("3",)), 1)
        db.assign_people(["Alice"])
        self.assertEqual(db.get_num_displayed(p, ("2",)), 0)
        db.assign_people([])
        db.IN_REVIEW = True
        self.assertEqual(db.get_num_displayed(p, ("3",)), 1)

    def test_exclusion_parameter_order_and_query_boundary(self):
        db, p = self.db, self.path
        row = db.get_by_id(p, 2)
        people = ("O'Brien", "other")
        paths = ("a' --.jpg", "b?.jpg")
        db.assign_people(people)
        with patch.object(db, 'fetchone', return_value=(3,)) as fetch:
            for review in (False, True):
                db.IN_REVIEW = review
                self.assertEqual(db.get_num_displayed(p, paths), 3)
                _, sql, params = fetch.call_args.args
                self.assertEqual(params, paths + people if review else people + paths)
                self.assertEqual(sql.count('?'), len(params))
                for value in params:
                    self.assertNotIn(value, sql)
                if not review:
                    self.assertLess(sql.index('limit 99'), sql.index('path not in'))
                self.assertEqual(db.get_shown_index(p, row, paths), 3)
                _, sql, params = fetch.call_args.args
                stamp = row['timestamp' if review else 'lastShownTS']
                self.assertEqual(params, (stamp,) + paths + people)
                self.assertEqual(sql.count('?'), len(params))

    def test_history_limit(self):
        db, p = self.db, self.path
        with db.Connection(p, copy=False, import_db=False) as conn:
            for i in range(10, 111):
                stamp = datetime.datetime(2025, 4, 1) + datetime.timedelta(minutes=i)
                conn.execute('insert into pictures(id,path,rotation,show,lastShownTS) values (?,?,?,?,?)', (i, str(i), 0, 1, stamp))
        self.assertEqual(db.get_num_displayed(p), 99)
        oldest = db.end(p, None)
        self.assertEqual(oldest['id'], 12)
        self.assertEqual(db.get_num_displayed(p, ("110",)), 98)
        self.assertEqual(db.get_num_displayed(p, ("11",)), 99)
        self.assertEqual(db.get_shown_index(p, oldest, ("110",)), 98)
        self.assertEqual(db.get_shown_index(p, oldest), 99)
        self.assertEqual(db.prior(p, oldest)['id'], 12)

    def test_history_limit_preserves_filters_and_review_count(self):
        db, p = self.db, self.path
        with db.Connection(p, copy=False, import_db=False) as conn:
            for i in range(10, 115):
                conn.execute('insert into pictures(id,path,rotation,show,lastShownTS) values (?,?,?,?,?)',
                             (i, str(i), 0, 0, datetime.datetime(2025, 4, 1)))
        self.assertEqual(db.get_num_displayed(p), 99)
        db.assign_people(['Alice'])
        self.assertEqual(db.get_num_displayed(p), 1)
        db.assign_people(['Nobody'])
        self.assertEqual(db.get_num_displayed(p), 0)
        db.assign_people([])
        db.IN_REVIEW = True
        self.assertEqual(db.get_num_displayed(p), 107)

    def test_merge_insert_and_conflict(self):
        db, p = self.db, self.path
        source = str(Path(p).with_name('import.db'))
        with db.Connection(source, copy=False, import_db=False) as conn:
            conn.execute("insert into pictures(path,rotation,show) values ('2',180,0)")
            conn.execute("insert into pictures(path,rotation,show) values ('new',90,1)")
        with db.Connection(p, copy=False, import_db=False) as conn:
            db.merge_db(conn, source, remove=False)
            self.assertTrue(Path(source).exists())
            self.assertEqual(tuple(conn.fetchone("select rotation,show from pictures where path='2'")), (180,0))
            self.assertEqual(tuple(conn.fetchone("select rotation,show from pictures where path='new'")), (90,1))
            db.merge_db(conn, source)
            self.assertFalse(Path(source).exists())
            db.merge_db(conn, source)
            self.assertEqual(conn.fetchone('select count(*) from pictures')[0], 5)

    def test_merge_failure_rolls_back_entire_batch(self):
        db, p = self.db, self.path
        source = str(Path(p).with_name('import.db'))
        with db.Connection(source, copy=False, import_db=False) as conn:
            conn.execute("insert into pictures(path,rotation,show) values ('2',180,0)")
            conn.execute("insert into pictures(path,rotation,show) values ('new',90,1)")
        with db.Connection(p, copy=False, import_db=False) as conn:
            conn.execute("create trigger reject_new before insert on pictures when new.path='new' begin select raise(abort, 'rejected'); end")
            with self.assertRaises(sqlite3.IntegrityError):
                db.merge_db(conn, source)
            self.assertTrue(Path(source).exists())
            self.assertEqual(tuple(conn.fetchone("select rotation,show from pictures where path='2'")), (0,1))
            self.assertFalse(conn.conn.in_transaction)
            conn.execute('drop trigger reject_new')
            db.merge_db(conn, source)
            self.assertFalse(Path(source).exists())
