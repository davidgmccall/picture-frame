"""Failure paths for receipt evidence, transaction rollback and organizer recovery."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import socket
import shutil
import warnings
import sqlite3
import sys
import unittest
from unittest.mock import Mock, patch

from pictureframe import relocation_receipt as receipt, relocation_reconcile as rec
from pictureframe import relocation_automatic as auto, missing_file_cleanup as cleanup
from test_relocation_receipt import ReceiptTests as ReceiptFixture
from test_relocation_reconcile import Tests as ReconcileFixture
from test_relocation_automatic import AutomaticTests as AutomaticFixture

def run_cli(module, *, run_name):
    # runpy warns because fixtures already imported the module. Execute a fresh
    # __main__ namespace, with the isolated fixture HOME and CLI arguments.
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore',message=r".*found in sys.modules after import of package.*",category=RuntimeWarning)
        return runpy.run_module(module,run_name=run_name)

# Reuse the existing fixtures, not their test methods.
class ReceiptFailures(unittest.TestCase):
    setUp=ReceiptFixture.setUp
    sql=ReceiptFixture.sql
    prep=ReceiptFixture.prep
    verify=ReceiptFixture.verify
    move=ReceiptFixture.move

    def test_unsupported_path_and_same_location(self):
        with self.assertRaisesRegex(ValueError,'Unsupported relocation'):
            receipt.mapped(self.root,self.dropbox,'all/a.jpg',True)
        with self.assertRaisesRegex(ValueError,'same location'):
            receipt.rows(self.db,self.source,'Camera Uploads/a.jpg')

    def test_anchor_changes_between_mapping_and_open(self):
        real=receipt.mapped
        def wrong(*args):
            names,anchor=real(*args); return names,[-1,-1]
        with patch.object(receipt,'mapped',side_effect=wrong), self.assertRaisesRegex(ValueError,'Storage mapping changed'):
            receipt.digest(self.root,self.dropbox,self.source,True)

    def test_nonregular_after_probe(self):
        file=self.root/self.source; file.unlink(); os.mkfifo(file)
        with patch.object(receipt.audit,'probe',return_value='present'), self.assertRaisesRegex(ValueError,'Not a regular file'):
            receipt.digest(self.root,self.dropbox,self.source,True)

    def test_replaced_file_during_hash(self):
        # Replace the path after the open-file stamp check.
        real_mapped=receipt.mapped; calls=0
        def mapped(*args):
            nonlocal calls
            calls+=1
            if calls==2:
                other=self.base/'replacement'; other.write_bytes(b'new content'); other.replace(self.root/self.source)
            return real_mapped(*args)
        with patch.object(receipt,'mapped',side_effect=mapped), self.assertRaisesRegex(ValueError,'File or mapping changed'):
            receipt.digest(self.root,self.dropbox,self.source,True)

    def test_catalog_identity_race(self):
        with patch.object(receipt,'identity',side_effect=[[1,2],[1,3]]), self.assertRaisesRegex(ValueError,'Catalog replaced'):
            receipt.rows(self.db,self.source,self.destination)

    def test_alias_mismatch_prepare_and_verify(self):
        self.sql('UPDATE pictures SET path=?',('Camera Uploads/a.jpg',))
        original=receipt.mapped
        def wrong(root,dropbox,path,source):
            names,anchor=original(root,dropbox,path,source)
            return names,([-1,-1] if path=='Camera Uploads/a.jpg' else anchor)
        with patch.object(receipt,'mapped',side_effect=wrong), self.assertRaisesRegex(ValueError,'Catalog alias differs'):
            self.prep()
        record=self.prep(); self.move()
        with patch.object(receipt,'mapped',side_effect=wrong), self.assertRaisesRegex(ValueError,'Catalog alias differs'):
            self.verify(record)

    def test_catalog_changes_during_preparation(self):
        real=receipt.digest
        def changed(*args):
            value=real(*args); self.sql('UPDATE pictures SET id=43'); return value
        with patch.object(receipt,'digest',side_effect=changed), self.assertRaisesRegex(ValueError,'changed during preparation'):
            self.prep()

    def test_destination_alias_mismatch(self):
        self.destination='CameraUploads/2026/2026-12/a.jpg'; (self.root/self.destination).parent.mkdir(parents=True)
        record=self.prep(); self.move(); alias=self.destination.replace('CameraUploads','Camera Uploads')
        self.sql('INSERT INTO pictures VALUES(43,?,1)',(alias,)); original=receipt.mapped
        def wrong(root,dropbox,path,source):
            names,anchor=original(root,dropbox,path,source); return names,([-1,-1] if path==alias else anchor)
        with patch.object(receipt,'mapped',side_effect=wrong), self.assertRaisesRegex(ValueError,'Destination catalog alias differs'):
            self.verify(record)

    def test_source_returns_during_verification(self):
        record=self.prep(); self.move(); real=receipt.digest
        def changed(*args):
            value=real(*args); (self.root/self.source).write_bytes(b'photo-content'); return value
        with patch.object(receipt,'digest',side_effect=changed), self.assertRaisesRegex(ValueError,'changed during verification'):
            self.verify(record)

    def test_insecure_parent(self):
        folder=self.base/'public'; folder.mkdir(); folder.chmod(0o755)
        with self.assertRaisesRegex(ValueError,'private directory'):
            receipt.write_receipt(folder/'receipt.json',self.prep())

    def test_organizer_source_unsafe_and_indexed_destination(self):
        dest='CameraUploads/2026/2026-12/a.jpg'; path=self.base/'receipt.json'
        args=(self.root,self.dropbox,self.db,self.source,dest,path)
        (self.root/self.source).unlink()
        with self.assertRaisesRegex(ValueError,'Source or destination is unsafe'): receipt.organizer_prepare(*args)
        (self.root/self.source).write_bytes(b'photo-content'); self.sql('INSERT INTO pictures VALUES(43,?,1)',(dest,))
        with self.assertRaisesRegex(ValueError,'Destination already indexed'): receipt.organizer_prepare(*args)
        self.assertFalse(path.exists())

    def test_cli_prepare_verify_and_organizer(self):
        self.db.rename(self.root/'.frame.dropbox.db'); self.db=self.root/'.frame.dropbox.db'
        path=self.base/'receipt.json'; second=self.base/'organizer.json'
        dest='CameraUploads/2026/2026-12/a.jpg'
        old=os.umask(0o077); self.addCleanup(os.umask,old)
        with patch('pathlib.Path.home',return_value=self.base), redirect_stdout(io.StringIO()) as out:
            for args in (['prepare',self.source,self.destination,str(path)],['organizer-prepare',self.source,dest,str(second)]):
                with patch.object(sys,'argv',['receipt',*args]): run_cli(receipt.__name__,run_name='__main__')
            self.move()
            with patch.object(sys,'argv',['receipt','verify',str(path)]): run_cli(receipt.__name__,run_name='__main__')
        self.assertEqual(out.getvalue().count('PASS: relocation evidence only'),3)
        self.assertEqual(receipt.read_receipt(second)['destination'],dest)

class ReconcileFailures(unittest.TestCase):
    setUp=ReconcileFixture.setUp
    run_rec=ReconcileFixture.run_rec
    edit=ReconcileFixture.edit
    query=ReconcileFixture.query

    def unchanged(self):
        self.assertEqual(self.query('SELECT path FROM pictures WHERE id=42'),[(self.src,)])
        self.assertEqual(self.query('SELECT path FROM text_keeps'),[(self.src,)])

    def test_invalid_bounds(self):
        for value in ('not json','[0,0,1,1e999]',object()):
            with self.subTest(value=value): self.assertFalse(rec.valid_bounds(value))

    def test_runtime_missing(self):
        self.runtime.rmdir()
        with self.assertRaisesRegex(ValueError,'runtime unavailable'): self.run_rec()
        self.unchanged()

    def test_unknown_columns(self):
        self.edit('ALTER TABLE pictures ADD COLUMN unexpected TEXT')
        with self.assertRaisesRegex(ValueError,'Unexpected pictures columns'): self.run_rec()
        self.unchanged()

    def test_unknown_keep_columns(self):
        self.edit('ALTER TABLE text_keeps ADD COLUMN unexpected TEXT')
        with self.assertRaisesRegex(ValueError,'Unexpected text_keeps columns'): self.run_rec()
        self.unchanged()

    def test_changed_destination_between_verify_and_digest(self):
        real=receipt.verify
        def changed(*args):
            value=real(*args); (self.root/self.dst).write_bytes(b'changed'); return value
        with patch.object(receipt,'verify',side_effect=changed),self.assertRaisesRegex(ValueError,'Destination changed$'): self.run_rec()
        self.unchanged()

    def test_backup_mismatch(self):
        real=cleanup.snapshot; calls=0
        def wrong(conn):
            nonlocal calls
            calls+=1; value=real(conn)
            if calls==2: value['people']=[]
            return value
        with patch.object(cleanup,'snapshot',side_effect=wrong), self.assertRaisesRegex(ValueError,'Backup differs'): self.run_rec()
        self.unchanged()

    def test_evidence_changed(self):
        real=receipt.verify; calls=0
        def changed(*args):
            nonlocal calls
            calls+=1; result=real(*args)
            if calls==2: result['catalog']['destination_rows']=[[43,self.dst]]
            return result
        with patch.object(receipt,'verify',side_effect=changed),self.assertRaisesRegex(ValueError,'Evidence changed'): self.run_rec()
        self.unchanged()

    def test_stamp_changed_during_backup(self):
        real=cleanup.write_report
        def write(path,value):
            real(path,value)
            if path.name=='intent.json':
                p=self.root/self.dst; s=p.stat(); os.utime(p,ns=(s.st_atime_ns,s.st_mtime_ns+1000000000))
        with patch.object(cleanup,'write_report',side_effect=write),self.assertRaisesRegex(ValueError,'Destination changed during backup'): self.run_rec()
        self.unchanged()

    def test_update_rowcount_guards(self):
        real=sqlite3.connect
        for prefix,error in [('UPDATE pictures','Original row changed'),('UPDATE text_keeps','Text keep changed')]:
            class Proxy:
                def __init__(self,conn): self.conn=conn
                def __getattr__(self,name): return getattr(self.conn,name)
                def execute(self,sql,*args):
                    result=self.conn.execute(sql,*args)
                    return Mock(rowcount=0) if sql.startswith(prefix) else result
            def connect(*args,**kwargs):
                c=real(*args,**kwargs); return Proxy(c) if '?mode=rw' in str(args[0]) else c
            with self.subTest(prefix=prefix),patch.object(rec.sqlite3,'connect',side_effect=connect),self.assertRaisesRegex(ValueError,error): self.run_rec()
            self.unchanged()

    def test_storage_changes_before_commit(self):
        real=cleanup.snapshot; calls=0
        def changed(conn):
            nonlocal calls
            calls+=1; value=real(conn)
            if calls==3: (self.root/self.src).write_bytes(b'returned')
            return value
        with patch.object(cleanup,'snapshot',side_effect=changed),self.assertRaisesRegex(ValueError,'Storage changed before commit'): self.run_rec()
        self.unchanged()

    def test_commit_result_failure_preserves_intent(self):
        real=cleanup.write_report
        def write(path,value):
            if path.name=='result.json': raise OSError('disk full')
            real(path,value)
        with patch.object(cleanup,'write_report',side_effect=write), self.assertRaisesRegex(OSError,'disk full'): self.run_rec()
        self.assertEqual(self.query('SELECT path FROM pictures WHERE id=42'),[(self.dst,)])
        intent=json.loads((self.base/'out1/intent.json').read_text()); self.assertFalse(intent['applied'])
        self.assertEqual(cleanup.sha256(Path(intent['backup']['path'])),intent['backup']['sha256'])

    def test_cli_preview_refusal_and_apply(self):
        self.db.rename(self.root/'.frame.dropbox.db'); self.db=self.root/'.frame.dropbox.db'
        self.record['catalog']=str(self.db); path=self.base/'receipt.json'; receipt.write_receipt(path,self.record)
        state=self.base/'state'; self.runtime.rename(self.base/'saved-runtime'); runtime=state/'picture-frame/detection-runtime'; runtime.mkdir(parents=True)
        old=os.umask(0o077); self.addCleanup(os.umask,old)
        with patch('pathlib.Path.home',return_value=self.base),patch.dict(os.environ,{'XDG_STATE_HOME':str(state)}),redirect_stdout(io.StringIO()):
            with patch.object(socket,'gethostname',return_value='other'),patch.object(sys,'argv',['reconcile',str(path),str(self.base/'wrong')]),self.assertRaisesRegex(SystemExit,'clevo only'): run_cli(rec.__name__,run_name='__main__')
            with patch.object(socket,'gethostname',return_value='clevo.local'):
                with patch.object(sys,'argv',['reconcile',str(path),str(self.base/'preview')]): run_cli(rec.__name__,run_name='__main__')
                self.edit('INSERT INTO pictures(id,path,rotation,show) VALUES(43,?,0,1)',(self.dst,))
                with patch.object(sys,'argv',['reconcile',str(path),str(self.base/'conflict'),'--apply']), self.assertRaises(SystemExit) as exc: run_cli(rec.__name__,run_name='__main__')
                self.assertEqual(exc.exception.code,3); self.unchanged(); self.edit('DELETE FROM pictures WHERE id=43')
                with patch.object(sys,'argv',['reconcile',str(path),str(self.base/'applied'),'--apply']): run_cli(rec.__name__,run_name='__main__')
        self.assertEqual(self.query('SELECT path FROM pictures WHERE id=42'),[(self.dst,)])

class AutomaticFailures(unittest.TestCase):
    setUp=AutomaticFixture.setUp
    edit_script=AutomaticFixture.edit_script
    query=AutomaticFixture.query
    run_auto=AutomaticFixture.run_auto
    prepare_move=AutomaticFixture.prepare_move
    latest=AutomaticFixture.latest

    def test_unsafe_lock_and_state(self):
        path=self.state/'fifo'; os.mkfifo(path)
        with self.assertRaisesRegex(ValueError,'Unsafe lock'):
            with auto.coordinated_lock(path): self.fail('unsafe lock acquired')
        folder=self.state/'public'; folder.mkdir(); folder.chmod(0o755)
        with self.assertRaisesRegex(ValueError,'Unsafe state'): auto.private_dir(folder)

    def test_runtime_missing(self):
        self.runtime.rmdir()
        with self.assertRaisesRegex(ValueError,'runtime unavailable'): self.run_auto(lambda:self.fail('body ran'))

    def test_receipt_paths_and_malformed_receipt(self):
        path=self.prepare_move(); (self.state/'run-file').touch(); (self.state/'run-link').symlink_to(path.parent)
        (path.parent/'receipt-invalid.json').touch(); path.write_text('not json')
        self.assertEqual(list(auto.receipt_paths(self.state)),[path])
        with redirect_stdout(io.StringIO()) as out: self.assertEqual(self.run_auto(),0)
        self.assertIn('deferred',out.getvalue()); self.assertEqual(self.query('SELECT path FROM pictures'),[(self.src,)])

    def test_committed_recovery_refuses_wrong_identity_content_and_intents(self):
        path=self.prepare_move(); record=receipt.read_receipt(path); self.run_auto()
        attempt=next(self.state.rglob('attempt-*')); folder=attempt.parent
        args=(self.root,self.dropbox,self.db,record,folder)
        self.assertTrue(auto.already_committed(*args))
        record_bad=dict(record,root_identity=[-1,-1]); self.assertFalse(auto.already_committed(self.root,self.dropbox,self.db,record_bad,folder))
        file=self.root/self.dest; good=file.read_bytes(); file.write_bytes(b'bad')
        self.assertFalse(auto.already_committed(*args)); file.write_bytes(good)
        intent_path=attempt/'intent.json'; original=json.loads(intent_path.read_text())
        (folder/'attempt-file').touch(); (folder/'attempt-link').symlink_to(attempt)
        intent_path.write_text(json.dumps(dict(original,id=999))); self.assertFalse(auto.already_committed(*args))
        intent_path.write_text('broken'); self.assertFalse(auto.already_committed(*args))
        backup=attempt/'before-relocation.db'
        with closing(sqlite3.connect(backup)) as con,con: con.execute('UPDATE pictures SET path=? WHERE id=42',('other.jpg',))
        intent_path.write_text(json.dumps(dict(original,backup=dict(original['backup'],sha256=cleanup.sha256(backup)))))
        self.assertFalse(auto.already_committed(*args)); self.assertEqual(self.query('SELECT path FROM pictures'),[(self.dest,)])

    def test_real_child_exit_and_locks(self):
        body=self.home/'body.bash'; body.write_text('exit 7\n')
        self.assertEqual(auto.run(self.root,self.dropbox,self.db,self.runtime,self.state,body),7)
        self.assertTrue((self.root/self.src).exists())

    def test_main_wrong_host_busy_and_normal(self):
        with patch.object(auto.subprocess,'check_output',return_value='other\n'),self.assertRaisesRegex(SystemExit,'clevo only'): run_cli(auto.__name__,run_name='__main__')
        fake=self.home/'fakebin'; fake.mkdir(); host=fake/'hostname'; host.write_text('#!/bin/sh\necho clevo\n'); host.chmod(0o755)
        repo=self.home/'bin/all/picture-frame'; repo.mkdir(parents=True)
        shutil.copytree(Path(auto.__file__).parent,repo/'pictureframe',ignore=shutil.ignore_patterns('__pycache__'))
        py=self.home/'.local/python3/bin/python3'; py.parent.mkdir(parents=True); py.symlink_to(sys.executable)
        env={'HOME':str(self.home),'XDG_STATE_HOME':str(self.state.parent.parent),'PATH':str(fake)+':'+os.environ['PATH']}
        with patch.object(auto.subprocess,'check_output',return_value='clevo\n'),patch('pathlib.Path.home',return_value=self.home),patch.dict(os.environ,env),redirect_stdout(io.StringIO()) as out:
            with cleanup.lock(self.state/'organizer.lock'),self.assertRaises(SystemExit) as exc: run_cli(auto.__name__,run_name='__main__')
            self.assertEqual(exc.exception.code,0); self.assertIn('DEFER:',out.getvalue())
            # Execute the real entry point with an empty Camera Uploads directory
            # (avoid touching even the fixture source while exercising main).
            (self.root/self.src).unlink()
            with self.assertRaises(SystemExit) as exc: run_cli(auto.__name__,run_name='__main__')
            self.assertEqual(exc.exception.code,0)

del ReceiptFixture, ReconcileFixture, AutomaticFixture
