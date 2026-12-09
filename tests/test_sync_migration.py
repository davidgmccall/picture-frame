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
