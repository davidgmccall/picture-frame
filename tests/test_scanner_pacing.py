"""Verify post-commit scanner pacing on the actual scanner definitions."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import call, patch

from test_scanner_transactions import ScannerTransactionTests as Fixture
setup_fixture = Fixture.setUp
scan = Fixture.scan
del Fixture


class ScannerPacingTests(unittest.TestCase):
    setUp = setup_fixture
    scan = scan

    def test_new_photo_pauses_after_commit_and_restored_timeout(self):
        def check(delay):
            self.assertEqual(delay, .008)
            self.assertFalse(self.db.conn.in_transaction)
            self.assertEqual(self.db.conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
            with closing(sqlite3.connect(self.path, timeout=0)) as other, other:
                self.assertEqual(other.execute('SELECT count(*) FROM pictures').fetchone()[0], 1)
                self.assertEqual(other.execute('SELECT count(*) FROM people').fetchone()[0], 1)
                other.execute('UPDATE pictures SET rotation=90')
        with patch.object(self.ns['time'], 'sleep', side_effect=check) as sleep:
            self.scan(['Alice'])
        sleep.assert_called_once_with(.008)
        self.assertEqual(self.db.fetchone('SELECT rotation FROM pictures')[0], 90)

    def test_changed_tags_pause_but_unchanged_and_empty_tags_do_not(self):
        self.scan(['Alice'])
        with patch.object(self.ns['time'], 'sleep') as sleep:
            self.scan(['Alice']); self.scan([]); self.scan(['Alice', 'Alice'])
            sleep.assert_not_called()
            self.scan(['Bob'])
            sleep.assert_called_once_with(.008)
        self.assertEqual(self.db.fetchone('SELECT name FROM person JOIN people ON person.id=person_id')[0], 'Bob')

    def test_rolled_back_changes_do_not_pause(self):
        self.db.execute("CREATE TRIGGER reject_people BEFORE INSERT ON people BEGIN SELECT RAISE(ABORT,'tag failure'); END")
        with patch.object(self.ns['time'], 'sleep') as sleep:
            with self.assertRaises(sqlite3.IntegrityError):
                self.scan(['Alice'])
            sleep.assert_not_called()
        self.assertFalse(self.db.conn.in_transaction)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0], 0)

    def test_retry_backoff_is_separate_from_single_postcommit_pause(self):
        self.db.conn.execute('PRAGMA busy_timeout=0')
        with closing(sqlite3.connect(self.path, timeout=0)) as reader:
            reader.execute('BEGIN'); reader.execute('SELECT count(*) FROM pictures').fetchone()
            def release(delay):
                self.assertFalse(self.db.conn.in_transaction)
                if delay == .05:
                    self.assertEqual(reader.execute('SELECT count(*) FROM pictures').fetchone()[0], 0)
                    reader.rollback()
                else:
                    self.assertEqual(reader.execute('SELECT count(*) FROM pictures').fetchone()[0], 1)
            with patch.object(self.ns['time'], 'sleep', side_effect=release) as sleep:
                self.scan(['Alice'])
            self.assertEqual(sleep.call_args_list, [call(.05), call(.008)])
        self.assertIn('ROLLBACK', self.trace)

    def test_race_with_already_committed_identical_change_does_not_pause(self):
        self.scan(['Alice'])
        original = self.db.fetchall
        def race(*args):
            rows = original(*args)
            with closing(sqlite3.connect(self.path)) as other, other:
                other.execute("UPDATE person SET name='Bob'")
            return rows
        with patch.object(self.db, 'fetchall', side_effect=race), patch.object(self.ns['time'], 'sleep') as sleep:
            self.scan(['Bob'])
            sleep.assert_not_called()
        self.assertEqual(self.db.fetchone('SELECT name FROM person')[0], 'Bob')

    def test_comparison_override_disables_only_postcommit_pause(self):
        with patch.object(self.ns['time'], 'sleep') as sleep:
            self.store(self.db, 'photo.jpg', self.stamp, ['Alice'], self.old, write_pause=0)
            sleep.assert_not_called()
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0], 1)
        self.assertFalse(self.db.conn.in_transaction)


if __name__ == '__main__':
    unittest.main(verbosity=2)
