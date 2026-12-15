"""Exercise maintenance refusal paths against private, disposable fixtures."""
from contextlib import closing, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch
import subprocess

import test_automatic_missing_cleanup as auto_tests
import test_backup_retention as retention_tests
from pictureframe import backup_retention as r

auto = auto_tests.auto


class AutomaticFailures(unittest.TestCase):
    def setUp(self):
        f = auto_tests.Tests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f

    def test_invalid_observation_state(self):
        f = self.f
        f.run_cycle()
        p = f.folder/'observations.json'
        valid = auto.load(f.folder)
        for value in ([], dict(valid, version=2), dict(valid, checked='bad'), dict(valid, entries=None)):
            with self.subTest(value=value):
                p.write_text(json.dumps(value))
                with self.assertRaisesRegex(ValueError, 'Invalid observation state'):
                    auto.load(f.folder)
        p.write_text(json.dumps(valid))
        p.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'Unsafe observation state'):
            auto.load(f.folder)
        p.chmod(0o600)
        self.assertEqual(auto.load(f.folder), valid)

    def test_invalid_observation_entries(self):
        f = self.f
        f.run_cycle()
        p = f.folder/'observations.json'
        valid = auto.load(f.folder)
        for changes in (dict(samples=0), dict(last=valid['checked']+1), dict(fingerprint='x'), dict(key=[1]), dict(first='bad')):
            v = deepcopy(valid)
            v['entries'][0].update(changes)
            p.write_text(json.dumps(v))
            with self.assertRaisesRegex(ValueError, 'Invalid observation entry'):
                auto.load(f.folder)
        for entries in ([valid['entries'][0]]*2, [dict(valid['entries'][0], key=[i,f'all/{i}.jpg',1]) for i in range(21)]):
            p.write_text(json.dumps(dict(valid, entries=entries)))
            with self.assertRaisesRegex(ValueError, 'Invalid observation count'):
                auto.load(f.folder)

    def test_missing_fingerprint_row(self):
        with closing(sqlite3.connect(self.f.db)) as c:
            with self.assertRaisesRegex(ValueError, 'Catalog row changed'):
                auto.fingerprint(c, (99999,'all/missing.jpg',1))

    def evidence(self):
        f = self.f
        with closing(sqlite3.connect(f.db)) as c:
            rows = c.execute('SELECT id,path,show FROM pictures ORDER BY id').fetchall()
        ex = [dict(id=1,path='all/gone.jpg',show=1,classification='remote_absent_candidate',local_state='missing',namespace='Pictures')]
        return rows, {'present':len(rows)-1,'remote_absent_candidate':1}, ex, deepcopy(f.inv)

    def eligible(self, rows, counts, ex, inv):
        return auto.eligible(self.f.root,self.f.drop,rows,counts,ex,inv)

    def test_incomplete_or_inconsistent_inventory(self):
        rows, counts, ex, inv = self.evidence()
        self.assertEqual(self.eligible(rows,counts,ex,inv),[(1,'all/gone.jpg',1)])
        for bad in ({}, dict(inv, **{'Camera Uploads':{}})):
            self.assertIsNone(self.eligible(rows,counts,ex,bad))
        for exceptions in ([dict(ex[0],id=99999)], ex*2):
            self.assertIsNone(self.eligible(rows,counts,exceptions,inv))
        self.assertIsNone(self.eligible(rows,{'unknown':len(rows)},ex,inv))
        self.assertIsNone(self.eligible(rows,{'present':1},ex,inv))
        self.assertIsNone(self.eligible([],{},[],inv))

    def test_invalid_accessible_path_mapping(self):
        rows, counts, ex, inv = self.evidence()
        index = next(i for i,row in enumerate(rows) if row[1]=='all/keep.jpg')
        for path in ('../escape.jpg','all','unmapped/keep.jpg'):
            modified = list(rows)
            modified[index] = (rows[index][0],path,1)
            self.assertIsNone(self.eligible(modified,counts,ex,inv))
        original = auto.audit.anchor_mapping
        with patch.object(auto.audit,'anchor_mapping',side_effect=lambda root,drop,n: None if n=='all' else original(root,drop,n)):
            self.assertIsNone(self.eligible(rows,counts,ex,inv))

    def test_mismatched_accessible_file_and_stat_race(self):
        rows, counts, ex, inv = self.evidence()
        inv['Pictures']['all/keep.jpg']=('all/keep.jpg',999)
        self.assertIsNone(self.eligible(rows,counts,ex,inv))
        inv['Pictures']['all/keep.jpg']=('all/KEEP.jpg',4)
        self.assertIsNone(self.eligible(rows,counts,ex,inv))
        inv['Pictures']['all/keep.jpg']=('all/keep.jpg',4)
        original = auto.audit.probe
        with patch.object(auto.audit,'probe',side_effect=lambda root,path:'missing' if path=='all/keep.jpg' else original(root,path)):
            self.assertIsNone(self.eligible(rows,counts,ex,inv))
        def disappear(root,path):
            result=original(root,path)
            if path=='all/keep.jpg': (root/path).unlink()
            return result
        with patch.object(auto.audit,'probe',side_effect=disappear):
            self.assertIsNone(self.eligible(rows,counts,ex,inv))

    def test_runtime_unavailable(self):
        f=self.f
        f.runtime.rmdir()
        with self.assertRaisesRegex(ValueError,'Detection runtime unavailable'):
            f.run_cycle()
        actual=f.base/'real-runtime'; actual.mkdir()
        f.runtime.symlink_to(actual)
        with self.assertRaisesRegex(ValueError,'Detection runtime unavailable'):
            f.run_cycle()

    def test_identity_change_resets_observation(self):
        f=self.f
        f.run_cycle()
        initial=auto.identity(f.root,f.drop,f.db)
        with patch.object(auto,'identity',side_effect=[initial,['changed']]):
            with self.assertRaisesRegex(ValueError,'Catalog or storage identity changed'):
                f.run_cycle(1)
        self.assertEqual(auto.load(f.folder)['entries'],[])
        f.run_cycle()
        before=(f.folder/'observations.json').read_bytes()
        with patch.object(auto.scheduled,'run',side_effect=OSError('offline')):
            with self.assertRaises(OSError): f.run_cycle(observe_only=True)
        self.assertEqual((f.folder/'observations.json').read_bytes(),before)

    def test_guard_rejects_changed_identity(self):
        f=self.f; f.mature()
        initial=auto.identity(f.root,f.drop,f.db)
        with patch.object(auto,'identity',side_effect=[initial,initial,['changed']]):
            with self.assertRaisesRegex(ValueError,'Storage identity changed'): f.run_cycle(1)
        self.assertEqual(f.query('SELECT id FROM pictures WHERE id=1'),[(1,)])
        self.assertEqual(auto.load(f.folder)['entries'],[])

    def test_guard_rejects_changed_fingerprint(self):
        f=self.f; f.mature(); original=auto.fingerprint; calls=0
        def fingerprint(conn,key):
            nonlocal calls
            calls+=1
            result=original(conn,key)
            return result if calls==1 else '0'*64
        with patch.object(auto,'fingerprint',side_effect=fingerprint):
            with self.assertRaisesRegex(ValueError,'Fresh evidence differs'): f.run_cycle(1)
        self.assertEqual(f.query('SELECT id FROM pictures WHERE id=1'),[(1,)])
        self.assertEqual(auto.load(f.folder)['entries'],[])

    def test_guard_rejects_remote_shrink(self):
        f=self.f
        # Extra remote-only files can disappear without any local catalog mismatch.
        for i in range(100): f.inv['Camera Uploads'][f'extra-{i}.jpg']=(f'extra-{i}.jpg',1)
        f.mature(); calls=0
        def fetch(n,p):
            nonlocal calls
            calls+=1
            if calls>2 and n=='Camera Uploads': return {'moved.jpg':('moved.jpg',1)}
            return f.inv[n]
        f.fetch.side_effect=fetch
        with self.assertRaisesRegex(ValueError,'Remote listing shrank'): f.run_cycle(1)
        self.assertEqual(f.query('SELECT id FROM pictures WHERE id=1'),[(1,)])
        self.assertEqual(auto.load(f.folder)['entries'],[])

    def test_cli(self):
        f=self.f
        original=os.umask(0o077); self.addCleanup(os.umask,original)
        with patch.object(sys,'argv',['automatic_missing_cleanup','--observe-only']), patch.object(subprocess,'check_output',return_value='other\n'):
            with self.assertRaisesRegex(SystemExit,'clevo only'): auto.main()
        with patch.object(sys,'argv',['automatic_missing_cleanup','--observe-only']), patch.object(subprocess,'check_output',return_value='clevo\n'), patch.object(Path,'home',return_value=f.base), patch.dict(os.environ,{'XDG_STATE_HOME':str(f.base/'state')}):
            with patch.object(auto,'run',return_value={}) as call: auto.main()
            self.assertTrue(call.call_args.kwargs['observe_only'])
            with patch.object(auto,'run',side_effect=BlockingIOError):
                with self.assertRaises(SystemExit) as exc: auto.main()
                self.assertEqual(exc.exception.code,75)


class RetentionFailures(unittest.TestCase):
    def setUp(self):
        f=retention_tests.RetentionTests()
        self.addCleanup(f.doCleanups); f.setUp(); self.f=f

    def test_inventory_and_record_limits(self):
        f=self.f
        p=f.backup()
        with patch.object(r,'MAX_ENTRIES',0):
            with self.assertRaisesRegex(ValueError,'inventory too large'): r.children(f.auto,'cleanup-.*')
        with self.assertRaisesRegex(ValueError,'Oversized'): r.read(p,limit=1)
        self.assertIsNone(r.completed_backup(f.auto,'cleanup'))
        candidate=r.completed_backup(p.parent,'cleanup')
        p.unlink(); self.assertFalse(r.verify(candidate))
        self.assertEqual(r.backups([p.parent],'cleanup',f.now,False)['completed'],0)

    def test_cleanup_receipt_inconsistency(self):
        f=self.f; p=f.backup(); result=p.parent/'result.json'; good=r.read(result)
        for changes in (dict(deleted=0),dict(deleted='1'),dict(deleted=2),dict(after_count=8),dict(approved=[])):
            f.js(result,dict(good,**changes)); self.assertIsNone(r.completed_backup(p.parent,'cleanup'))
        f.js(result,good); self.assertIsNotNone(r.completed_backup(p.parent,'cleanup'))

    def test_relocation_receipt_inconsistency(self):
        f=self.f; p=f.backup('relocation'); result=p.parent/'result.json'; good=r.read(result)
        for changes in (dict(classification='deferred'),dict(applied=False),dict(id=99)):
            f.js(result,dict(good,**changes)); self.assertIsNone(r.completed_backup(p.parent,'relocation'))
        f.js(result,good); self.assertIsNotNone(r.completed_backup(p.parent,'relocation'))

    def test_backup_changes_before_prune(self):
        f=self.f; p=f.seed()[0]; original=r.completed_backup; seen=0
        def changed(folder,kind):
            nonlocal seen
            result=original(folder,kind)
            if folder==p.parent:
                seen+=1
                if seen==2: return None
            return result
        with patch.object(r,'completed_backup',side_effect=changed):
            with self.assertRaisesRegex(ValueError,'Backup changed'): f.go(True)
        self.assertTrue(p.exists())
        self.assertFalse((p.parent/'retention-pruned.json').exists())

    def test_recovery_state_missing_or_invalid(self):
        f=self.f; d=f.state/'detection-recovery'/('a'*24); d.mkdir(parents=True,mode=0o700); d.parent.chmod(0o700)
        self.assertEqual(r.current_runs(f.state),set())
        f.js(d/'state.json',dict(version=2,last_run={}))
        with self.assertRaisesRegex(ValueError,'Unknown recovery state'): f.go(True)
        self.assertFalse((f.folder/'latest.json').exists())

    def test_workspace_mapping_and_nested_logs(self):
        f=self.f
        with self.assertRaisesRegex(ValueError,'Unexpected recovery workspace'):
            r.mark(f.runtime,dict(complete=True,inventory_scope='full',run=str(f.state/'run-invalid')),f.now)
        ds=[f.workspace(i) for i in range(21)]; p=ds[0]
        for d in (p/'index',p/'index/batch-01',p/'dimensions'): d.mkdir(mode=0o700)
        files,dirs=r.log_tree(p); self.assertEqual(len(dirs),3)
        self.assertEqual(f.go(True)['workspaces']['removed'],1); self.assertFalse(p.exists())

    def test_workspace_changes_before_prune(self):
        f=self.f; p=[f.workspace(i) for i in range(21)][0]; original=r.log_tree; seen=0
        def changed(path):
            nonlocal seen
            if path==p:
                seen+=1
                if seen==2: f.put(p/'backup.db',b'new evidence')
            return original(path)
        with patch.object(r,'log_tree',side_effect=changed):
            with self.assertRaisesRegex(ValueError,'Workspace changed'): f.go(True)
        self.assertTrue((p/'backup.db').exists()); self.assertTrue((p/'catchup.log').exists())

    def test_next_daily_cycle_and_invalid_ledger(self):
        f=self.f; f.go(True); f.now+=r.DAY
        self.assertEqual(f.go(True)['checked'],f.now)
        f.js(f.folder/'latest.json',dict(version=2,checked=f.now))
        with self.assertRaisesRegex(ValueError,'Invalid retention state'): f.go(True)

    def test_cli(self):
        f=self.f; home=f.state/'home'; (home/'Pictures').mkdir(parents=True); (home/'Pictures/.frame.dropbox.db').touch()
        original=os.umask(0o077); self.addCleanup(os.umask,original)
        report=f.state/'report'; f.put(report,b'not a report\n')
        with patch.object(sys,'argv',['backup_retention']), patch.object(subprocess,'check_output',return_value='other\n'):
            with self.assertRaisesRegex(SystemExit,'clevo only'): r.main()
        with patch.object(subprocess,'check_output',return_value='clevo\n'), patch.object(Path,'home',return_value=home), patch.dict(os.environ,{'XDG_STATE_HOME':str(f.state)}), redirect_stdout(io.StringIO()):
            with patch.object(sys,'argv',['backup_retention','--apply','--recovery-report',str(report)]):
                with self.assertRaisesRegex(ValueError,'Unexpected recovery report'): r.main()
                f.put(report,b'other log\nRecovery cycle: {"complete": true}\n')
                with patch.object(r,'run',return_value={}) as call: r.main()
                self.assertEqual(call.call_args.kwargs['report'],{'complete':True})
            with patch.object(sys,'argv',['backup_retention']), patch.object(r,'run',side_effect=BlockingIOError):
                with self.assertRaises(SystemExit) as exc: r.main()
                self.assertEqual(exc.exception.code,75)


if __name__=='__main__': unittest.main()
