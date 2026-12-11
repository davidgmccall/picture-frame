"""Read-only migration collection and conflict analysis on disposable databases."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_migration as m


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.remote=self.root/'remote'; self.remote.mkdir()
        self.live=self.root/'frame.db'; self.make(self.live)
        self.mount=patch.object(m.sync_worker,'filesystem_type',side_effect=lambda p: 'fuse.rclone' if Path(p)==self.remote else 'ext4')
        self.mount.start(); self.addCleanup(self.mount.stop)

    def make(self,p,rotation=0,show=1,keep=False,path='all/a.jpg',mirror=None):
        with closing(sqlite3.connect(p)) as c:
            c.executescript('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER); CREATE TABLE text_keeps(path TEXT PRIMARY KEY);')
            c.execute('INSERT INTO pictures VALUES(?,?,?,?)',(path,rotation,mirror,show))
            if keep:c.execute('INSERT INTO text_keeps VALUES(?)',(path,))
            c.commit()

    def capture(self,host='raspad',source=None):
        return m.collect(source or self.live,self.remote,self.root/host,host)

    def test_preserve_pending_for_clevo_and_no_writes(self):
        pending=self.remote/'clevo.frame.import.db'; self.make(pending,90,0,True)
        before=(m.sha(self.live),m.sha(pending))
        r=self.capture()
        self.assertEqual(before,(m.sha(self.live),m.sha(pending)))
        self.assertEqual(r['imports'][pending.name]['rows']['all/a.jpg']['rotation'],[90,None])
        self.assertTrue((self.root/'raspad'/'inventory.json').is_file())
        self.assertEqual((self.root/'raspad').stat().st_mode & 0o777,0o700)

    def test_all_online_hosts_and_clevo_replacement(self):
        pending=self.remote/'clevo.frame.import.db'; self.make(pending,90,0,True)
        reports=[self.capture(h) for h in ('raspad','raspad5','framepi5')]
        result=m.review(reports,migrating=('raspad','raspad5','framepi5'),replacements=('clevo',))
        self.assertEqual(result['replacements'],['clevo'])
        self.assertEqual({c['field'] for c in result['conflicts']},{'rotation','show'})
        self.assertEqual(result['uncontested'],{'all/a.jpg':{'keep_text':True}})
        self.assertIn('import:clevo.frame.import.db',str(result['conflicts']))

    def test_missing_host_rejected(self):
        with self.assertRaisesRegex(ValueError,'host inventory'):
            m.review([self.capture()],migrating=('raspad','raspad5'),replacements=('clevo',))

    def test_inconsistent_remote_inventory_rejected(self):
        a=self.capture('a'); self.make(self.remote/'b.import.db')
        b=self.capture('b')
        with self.assertRaisesRegex(ValueError,'inventories differ'):
            m.review([a,b],migrating=('a','b'),replacements=('clevo',))

    def test_missing_path_reported(self):
        other=self.root/'other.db'; self.make(other,path='all/b.jpg')
        a=self.capture('a'); b=self.capture('b',other)
        r=m.review([a,b],migrating=('a','b'),replacements=('clevo',))
        self.assertEqual(r['missing'],{'all/a.jpg':['b'],'all/b.jpg':['a']})

    def test_alias_matching_and_ambiguity(self):
        other=self.root/'other.db'; self.make(other,path='Camera Uploads/a.jpg')
        self.assertIn('CameraUploads/a.jpg',m.metadata(other))
        with closing(sqlite3.connect(other)) as c:
            c.execute("INSERT INTO pictures VALUES('CameraUploads/a.jpg',0,NULL,1)");c.commit()
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            m.metadata(other)

    def test_no_remote_sqlite(self):
        pending=self.remote/'b.import.db'; self.make(pending)
        original=sqlite3.connect
        def guarded(path,*args,**kwargs):
            self.assertNotIn(str(self.remote),str(path)); return original(path,*args,**kwargs)
        with patch.object(m.sqlite3,'connect',side_effect=guarded):
            self.capture()

    def test_sidecar_rejection_no_completed_marker(self):
        pending=self.remote/'b.import.db';self.make(pending)
        Path(str(pending)+'-wal').touch()
        with self.assertRaisesRegex(ValueError,'sidecar'):self.capture()
        self.assertFalse((self.root/'raspad'/'inventory.json').exists())
        self.assertTrue(pending.exists())

    def test_wal_header_rejected(self):
        pending=self.remote/'b.import.db';self.make(pending)
        with pending.open('r+b') as f:f.seek(18);f.write(b'\x02\x02')
        with self.assertRaisesRegex(ValueError,'standalone DELETE'):self.capture()

    def test_remote_mount_missing(self):
        with patch.object(m.sync_worker,'filesystem_type',return_value='ext4'):
            with self.assertRaisesRegex(ValueError,'rclone'):self.capture()
        self.assertFalse((self.root/'raspad').exists())

    def test_foreign_history_rejected(self):
        with closing(sqlite3.connect(self.live)) as c:
            c.execute('CREATE TABLE sync_registry_identity(hostname TEXT)');c.commit()
        with self.assertRaisesRegex(ValueError,'synchronization history'):self.capture()

    def test_local_backup_committed_wal_only(self):
        with closing(sqlite3.connect(self.live)) as c:
            c.execute('PRAGMA journal_mode=WAL');c.execute('UPDATE pictures SET rotation=90');c.commit()
            c.execute('UPDATE pictures SET rotation=180')
            r=self.capture()
            self.assertEqual(r['local_rows']['all/a.jpg']['rotation'],[90,None])
            c.rollback()

    def test_repeat_capture_refuses_overwrite(self):
        self.capture(); before=m.sha(self.root/'raspad'/'inventory.json')
        with self.assertRaises(FileExistsError):self.capture()
        self.assertEqual(before,m.sha(self.root/'raspad'/'inventory.json'))

    def test_old_schema_without_mirror_or_keeps(self):
        path=self.root/'old.db'
        with closing(sqlite3.connect(path)) as c:
            c.executescript("CREATE TABLE pictures(path TEXT,rotation INT,show INT); INSERT INTO pictures VALUES('all/a.jpg',0,1);")
        self.assertEqual(m.metadata(path),{'all/a.jpg':{'rotation':[0,None],'show':True,'keep_text':False}})

    def test_snapshot_rejects_nonlocal_and_failed_backup(self):
        from unittest.mock import MagicMock
        with self.assertRaisesRegex(ValueError, 'Local filesystem'):
            m.local(self.remote)
        original, target = MagicMock(), MagicMock()
        def backup(copy, **kwargs):
            kwargs['progress'](0, 1, 2)
        original.backup.side_effect = backup
        with patch.object(m, 'open_read', return_value=original), patch.object(m.sqlite3, 'connect', return_value=target), patch.object(m.time, 'monotonic', side_effect=[0, 16]):
            with self.assertRaisesRegex(TimeoutError, 'deadline'):
                m.snapshot_live(self.live, self.root/'copy.db')
        original.close.assert_called_once(); target.close.assert_called_once()
        original.reset_mock(); target.reset_mock()
        target.execute.return_value.fetchone.return_value = ('wal',)
        with patch.object(m, 'open_read', return_value=original), patch.object(m.sqlite3, 'connect', return_value=target), patch.object(m.time, 'monotonic', side_effect=[0, 1]):
            with self.assertRaisesRegex(ValueError, 'normalization'):
                m.snapshot_live(self.live, self.root/'copy.db')
        original.close.assert_called_once(); target.close.assert_called_once()

    def test_transfer_rejects_symlink_content_and_timestamp_changes(self):
        pending = self.remote/'a.import.db'; self.make(pending)
        target = self.root/'copy.db'
        link = self.remote/'link.import.db'; link.symlink_to(pending)
        with self.assertRaisesRegex(ValueError, 'Nonregular'):
            m.snapshot_transfer(link, target)
        with patch.object(m, 'sha', side_effect=['first', 'second']):
            with self.assertRaisesRegex(ValueError, 'content changed'):
                m.snapshot_transfer(pending, target)
        import os
        original = m.sha
        def changed(path):
            digest = original(path)
            if path == pending:
                current = pending.stat()
                os.utime(pending, ns=(current.st_atime_ns, current.st_mtime_ns+1000000000))
            return digest
        with patch.object(m, 'sha', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'Transfer changed'):
                m.snapshot_transfer(pending, target)
        self.assertEqual(original(pending), original(target))

    def test_metadata_rejects_invalid_schema_and_values(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        connection.execute.return_value.fetchall.return_value = [('broken',)]
        with patch.object(m, 'open_read', return_value=connection):
            with self.assertRaisesRegex(ValueError, 'Integrity check'):
                m.metadata(self.live)
        connection.close.assert_called_once()
        for index, (sql, error) in enumerate([
            ('CREATE TABLE unrelated(x)', 'Missing pictures'),
            ('CREATE TABLE pictures(path TEXT)', 'Missing legacy'),
            ('CREATE TABLE pictures(path,rotation,show); CREATE VIEW text_keeps AS SELECT path FROM pictures', 'Invalid text_keeps'),
            ("CREATE TABLE pictures(path,rotation,rotation_mirror,show); INSERT INTO pictures VALUES('a.jpg',45,NULL,1)", 'Unsupported legacy'),
            ("CREATE TABLE pictures(path,rotation,rotation_mirror,show); INSERT INTO pictures VALUES('a.jpg',0,2,1)", 'Unsupported legacy'),
            ("CREATE TABLE pictures(path,rotation,rotation_mirror,show); INSERT INTO pictures VALUES('a.jpg',0,NULL,2)", 'Unsupported legacy'),
        ]):
            with self.subTest(sql=sql):
                path = self.root/f'invalid-{index}.db'
                with closing(sqlite3.connect(path)) as conn:
                    conn.executescript(sql)
                with self.assertRaisesRegex(ValueError, error):
                    m.metadata(path)
        for path in (None, '', '/a.jpg', 'a/../b.jpg', 'a/./b.jpg', 'a\x00.jpg'):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'Invalid legacy'):
                m.canonical_path(path)

    def test_capture_rejects_changed_inventory(self):
        pending = self.remote/'a.import.db'; self.make(pending)
        with patch.object(m, 'import_names', side_effect=[[pending.name], []]):
            with self.assertRaisesRegex(ValueError, 'directory changed'):
                self.capture('raspad')
        self.assertFalse((self.root/'raspad'/'inventory.json').exists())
        original = m.sha
        reads = []
        def changed(path):
            digest = original(path)
            if path == pending:
                reads.append(path)
                if len(reads) == 2:
                    return '0'*64
            return digest
        with patch.object(m, 'sha', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'changed during inventory'):
                self.capture('raspad5')
        self.assertFalse((self.root/'raspad5'/'inventory.json').exists())

    def test_review_roster_keep_only_and_conflict_without_decisions(self):
        report = self.capture('raspad')
        for migrating, replacements in (((), ('clevo',)), (('raspad',), ('raspad',))):
            with self.assertRaisesRegex(ValueError, 'Invalid migration roster'):
                m.review([report], migrating=migrating, replacements=replacements)
        a = report['local_rows']; a['keep.jpg'] = {'keep_text': True}
        b = dict(report, host='raspad5', local_rows={'all/a.jpg': {'rotation':[90,None], 'show':False, 'keep_text':False}})
        result = m.review([report,b], migrating=('raspad','raspad5'), replacements=('clevo',))
        self.assertEqual(result['uncontested'], {'keep.jpg': {'keep_text':True}})
        self.assertEqual({item['field'] for item in result['conflicts']}, {'rotation','show'})
