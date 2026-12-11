"""Configuration and durable registry checks; no network or production data."""
import configparser
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from pictureframe import sync_registry as registry


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'frame.db'
        self.conn = sqlite3.connect(self.path, timeout=0.1)
        self.addCleanup(self.conn.close)
        self.hosts = [('raspad', 'frame.db'), ('raspad5', 'other.db'), ('framepi5', 'frame.db')]
        self.base = dict(SYNC_ENABLED=True, SYNC_HOSTS=self.hosts,
                         SYNC_TRANSFER_DIR='/not-mounted/Dropbox/sync')

    def settings(self, **overrides):
        return registry.load_settings(dict(self.base, **overrides), hostname='raspad', catalog='frame.db')

    def test_legacy_default_no_changes(self):
        settings = registry.load_settings({}, hostname='raspad', catalog='frame.db')
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.hosts, ())
        with self.assertRaises(ValueError):
            registry.reconcile(self.conn, settings)
        self.assertEqual(self.conn.execute('SELECT name FROM sqlite_master').fetchall(), [])

    def test_typed_and_plain_ini_equivalent(self):
        parser = configparser.ConfigParser()
        parser.read_string('[DEFAULT]\nSYNC_ENABLED = True\nSYNC_HOSTS = '+repr(self.hosts)+
                           '\nSYNC_TRANSFER_DIR = /not-mounted/Dropbox/sync\n[raspad]\nSYNC_RETRY_SECONDS = 30\n')
        self.assertEqual(registry.load_settings(parser['raspad'], hostname='raspad', catalog='frame.db'), self.settings())

    def test_invalid_config(self):
        for overrides in (dict(SYNC_ENABLED='maybe'), dict(SYNC_HOSTS='['),
                          dict(SYNC_HOSTS=[('raspad','frame.db')]), dict(SYNC_HOSTS=self.hosts+[self.hosts[0]]),
                          dict(SYNC_HOSTS=[('raspad','bad.db'), self.hosts[1]]),
                          dict(SYNC_HOSTS=self.hosts+[('../bad','x.db')]),
                          dict(SYNC_HOSTS=self.hosts+[('new','../x.db')]),
                          dict(SYNC_TRANSFER_DIR=None), dict(SYNC_TRANSFER_DIR='relative'),
                          dict(SYNC_RETRY_SECONDS=0), dict(SYNC_BATCH_SIZE=True)):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.settings(**overrides)

    def test_offline_hosts_and_missing_transfer_directory(self):
        settings = self.settings()
        self.assertEqual(registry.reconcile(self.conn, settings), {'framepi5':'frame.db', 'raspad5':'other.db'})
        self.assertEqual(registry.recipients(self.conn, settings), registry.reconcile(self.conn, settings))

    def test_removed_hosts_retained_after_reopen(self):
        registry.reconcile(self.conn, self.settings())
        reduced = self.settings(SYNC_HOSTS=self.hosts[:2])
        with closing(sqlite3.connect(self.path)) as other:
            self.assertEqual(registry.reconcile(other, reduced), {'framepi5':'frame.db','raspad5':'other.db'})

    def test_add_peer_without_discovering_backups(self):
        registry.reconcile(self.conn, self.settings())
        result = registry.reconcile(self.conn, self.settings(SYNC_HOSTS=self.hosts+[('clevo','frame.db')]))
        self.assertIn('clevo', result)
        self.assertEqual(len(result), 3)

    def test_route_change_rejected_atomically(self):
        registry.reconcile(self.conn, self.settings())
        modified = self.settings(SYNC_HOSTS=[self.hosts[0], ('raspad5','changed.db'), self.hosts[2], ('aaa','frame.db')])
        with self.assertRaisesRegex(ValueError, 'route changed'):
            registry.reconcile(self.conn, modified)
        self.assertEqual(registry.recipients(self.conn, self.settings()), {'framepi5':'frame.db','raspad5':'other.db'})

    def test_wrong_identity_rejected(self):
        registry.reconcile(self.conn, self.settings())
        other = registry.load_settings(self.base, hostname='framepi5', catalog='frame.db')
        with self.assertRaisesRegex(ValueError, 'another host'):
            registry.reconcile(self.conn, other)
        with self.assertRaisesRegex(ValueError, 'another host'):
            registry.recipients(self.conn, other)
        wrong = registry.load_settings(dict(self.base, SYNC_HOSTS=[('raspad','x.db'),self.hosts[1]]), hostname='raspad', catalog='x.db')
        with self.assertRaisesRegex(ValueError, 'catalog does not match'):
            registry.reconcile(self.conn, wrong)

    def test_existing_transaction_not_committed(self):
        self.conn.execute('BEGIN IMMEDIATE')
        with self.assertRaises(ValueError):
            registry.reconcile(self.conn, self.settings())
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()

    def test_busy_writer_then_recovery(self):
        with closing(sqlite3.connect(self.path, timeout=0.1)) as other:
            other.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError):
                registry.reconcile(self.conn, self.settings())
            other.rollback()
        self.assertEqual(len(registry.reconcile(self.conn, self.settings())), 2)

    def test_no_registry_fails_closed(self):
        with self.assertRaises(sqlite3.OperationalError):
            registry.recipients(self.conn, self.settings())
        with closing(sqlite3.connect(':memory:')) as memory:
            with self.assertRaises(ValueError):
                registry.reconcile(memory, self.settings())

    def test_string_disabled_and_nonboolean_rejected(self):
        settings = self.settings(SYNC_ENABLED='off')
        self.assertFalse(settings.enabled)
        with self.assertRaisesRegex(ValueError, 'Invalid SYNC_ENABLED'):
            self.settings(SYNC_ENABLED=1)

    def test_roster_container_and_entry_validation(self):
        for roster in ({'raspad': 'frame.db'}, ['raspad'], [('raspad',)]):
            with self.subTest(roster=roster), self.assertRaisesRegex(ValueError, 'SYNC_HOSTS'):
                self.settings(SYNC_HOSTS=roster)
