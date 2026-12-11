"""Disposable catalog and source-extracted GUI/database hook checks."""
import ast
from contextlib import closing, nullcontext
from pathlib import Path
import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from pictureframe import sync_delivery, sync_edits, sync_messages, sync_registry, sync_consumer

ROOT = Path(__file__).resolve().parents[1]


def functions(file, names, namespace, class_name=None):
    tree = ast.parse((ROOT / file).read_text())
    body = tree.body if class_name is None else next(n.body for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    selected = [n for n in body if isinstance(n, ast.FunctionDef) and n.name in names]
    if {n.name for n in selected} != set(names):
        raise AssertionError('Expected application methods missing')
    for n in selected:
        n.decorator_list = []
    module = ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[]))
    exec(compile(module, str(ROOT / file), 'exec'), namespace)
    return namespace


class EditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'frame.db'
        self.conn = sqlite3.connect(self.path, timeout=.05)
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript('''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,text_only INTEGER,text_scan_stamp TEXT,lastShownTS TEXT);
            CREATE TABLE text_keeps(path TEXT PRIMARY KEY);
            INSERT INTO pictures VALUES(1,'all/a.jpg',0,NULL,1,1,'stamp','old');
            INSERT INTO pictures VALUES(2,'all/b.jpg',0,NULL,1,0,'stamp','old');''')
        self.config = dict(SYNC_ENABLED=True, SYNC_HOSTS=[('a','frame.db'),('b','frame.db'),('offline','other.db')], SYNC_TRANSFER_DIR='/not-mounted/sync')
        self.settings = sync_registry.load_settings(self.config,hostname='a',catalog='frame.db')
        sync_registry.reconcile(self.conn,self.settings)

    def edit(self, operation, *values, pict_id=1):
        return sync_edits.edit_picture(self.conn,self.settings,pict_id,operation,*values)

    def messages(self):
        if not sync_delivery._has_table(self.conn,'sync_message_outbox'):
            return []
        return [sync_messages.decode_message(row[0]) for row in self.conn.execute('SELECT data FROM sync_message_outbox')]

    def test_disabled_and_premature_enable_gate(self):
        self.assertIsNone(sync_edits.application_settings({},'a',self.path))
        self.assertIsNone(sync_edits.application_settings({'SYNC_ENABLED':'False'},'a',self.path))
        with self.assertRaisesRegex(ValueError,'migration'):
            sync_edits.application_settings(self.config,'a',self.path)
        with patch.object(sync_edits,'_APPLICATION_ACTIVATION_READY',True):
            self.assertEqual(sync_edits.application_settings(self.config,'a',self.path),self.settings)

    def test_rotation_and_visibility_field_specific(self):
        row = self.edit('manual_rotation',0,False)
        self.assertEqual(row['rotation_mirror'],0)
        row = self.edit('show',False)
        self.assertEqual((row['rotation'],row['rotation_mirror'],row['show'],row['lastShownTS']),(0,0,0,'old'))
        msgs = self.messages()
        self.assertEqual(len(msgs),4)
        self.assertEqual({m['recipient'] for m in msgs},{'b','offline'})
        self.assertEqual(sum(m['changes']=={'show':False} for m in msgs),2)
        self.assertEqual(sum(m['changes']=={'rotation':0,'rotation_mirror':False} for m in msgs),2)

    def test_no_change_no_outbox_or_clock(self):
        self.edit('show',True)
        self.assertEqual(self.messages(),[])
        self.assertFalse(sync_delivery._has_table(self.conn,'sync_logical_clock'))
        self.edit('manual_rotation',90,True)
        self.edit('manual_rotation',90,True)
        self.assertEqual(len(self.messages()),2)

    def test_text_keep_review_only_and_idempotent(self):
        self.assertIsNone(self.edit('keep_text',pict_id=2))
        self.assertEqual(self.edit('keep_text')['path'],'all/a.jpg')
        self.assertIsNone(self.edit('keep_text'))
        self.assertEqual(len(self.messages()),2)
        self.assertTrue(all(m['changes']=={'keep_text':True} for m in self.messages()))

    def test_missing_photo_no_message(self):
        self.assertIsNone(self.edit('show',False,pict_id=999))
        self.assertEqual(self.messages(),[])

    def test_enqueue_failure_rolls_back_all(self):
        original = sync_delivery.enqueue
        def fail_second(conn,data,*,sender):
            if sync_messages.decode_message(data)['recipient']=='offline':
                raise RuntimeError('simulated failure')
            return original(conn,data,sender=sender)
        with patch.object(sync_delivery,'enqueue',side_effect=fail_second), self.assertRaises(RuntimeError):
            self.edit('show',False)
        self.assertEqual(self.conn.execute('SELECT show FROM pictures WHERE id=1').fetchone()[0],1)
        self.assertEqual(self.messages(),[])
        self.assertFalse(sync_delivery._has_table(self.conn,'sync_logical_clock'))

    def test_offline_registry_retained_after_config_removal(self):
        reduced = sync_registry.load_settings(dict(self.config,SYNC_HOSTS=[('a','frame.db'),('b','frame.db')]),hostname='a',catalog='frame.db')
        sync_registry.reconcile(self.conn,reduced)
        sync_edits.edit_picture(self.conn,reduced,1,'show',False)
        self.assertEqual({m['recipient'] for m in self.messages()},{'b','offline'})

    def test_lock_and_existing_transaction_preserved(self):
        with closing(sqlite3.connect(self.path,timeout=0)) as other:
            other.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError): self.edit('show',False)
            other.rollback()
        self.conn.execute('BEGIN IMMEDIATE')
        with self.assertRaises(ValueError): self.edit('show',False)
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.edit('show',False)
        self.assertEqual(len(self.messages()),2)

    def test_received_update_does_not_enqueue(self):
        data=sync_messages.new_message(sender='b',recipient='a',catalog='frame.db',path='all/a.jpg',changes={'show':False},logical_clock=3)
        sync_consumer.consume_message(self.conn,data,recipient='a',catalog='frame.db')
        self.assertEqual(self.messages(),[])
        self.assertEqual(self.conn.execute('SELECT show FROM pictures WHERE id=1').fetchone()[0],0)

    def db_namespace(self):
        ns=dict(sqlite3=sqlite3,pathlib=pathlib,closing=closing,_catalog_access=nullcontext,
            _is_rclone_transfer=Mock(return_value=False),_gui_catalog_context=Mock(return_value=True),
            log_exception=Mock(),_update_picture=Mock(return_value='legacy'),_run_locked=Mock(return_value='legacy-keep'))
        return functions('picturesDB5.py',{'metadata_sync_settings','_sync_metadata_edit','update_manual_rotation','update_show','keep_text_photo'},ns)

    def test_database_hooks_legacy_active_and_remote_guard(self):
        ns=self.db_namespace()
        self.assertEqual(ns['update_show'](self.path,1,False),'legacy')
        self.assertEqual(ns['update_manual_rotation'](self.path,1,90,True),'legacy')
        self.assertEqual(ns['keep_text_photo'](self.path,1),'legacy-keep')
        self.assertEqual(ns['update_manual_rotation'](self.path,1,90,True,sync_settings=self.settings)['rotation'],90)
        self.assertEqual(ns['keep_text_photo'](self.path,1,sync_settings=self.settings)['path'],'all/a.jpg')
        self.assertEqual(ns['update_show'](self.path,1,False,sync_settings=self.settings)['show'],0)
        self.assertEqual(len(self.messages()),6)
        ns['_is_rclone_transfer'].return_value=True
        with patch.object(sqlite3,'connect') as connect, self.assertRaisesRegex(ValueError,'local'):
            ns['update_show'](self.path,1,True,sync_settings=self.settings)
        connect.assert_not_called()

    def test_gui_hooks_route_and_no_legacy_publication(self):
        tree=ast.parse((ROOT/'picture-frame.py').read_text())
        names={'toggleShow','_setRotation','keepTextPhoto','_applyImageUpdate'}
        cls=next(n.name for n in tree.body if isinstance(n,ast.ClassDef) and names <= {f.name for f in n.body if isinstance(f,ast.FunctionDef)})
        db=Mock(); db.metadata_sync_settings.return_value=None
        db.update_show.return_value={'show':False}; db.update_manual_rotation.return_value={'show':True}; db.keep_text_photo.return_value={'path':'all/a.jpg'}; db.is_in_text_review.return_value=True
        ns=dict(picturesDB5=db,settings={},HOSTNAME='a',FRAME_DB=str(self.path),IMPORT_DIR='/offline',os=os,logger=Mock(),showinfo=Mock())
        functions('picture-frame.py',names,ns,cls)
        obj=SimpleNamespace(getCurrentImageData=lambda:{'id':1,'show':True},varLock=nullcontext(),showCurrentImage=Mock(),writeToWebServer=Mock(),_showTextReviewPhoto=Mock())
        obj._applyImageUpdate=lambda *a,**k:ns['_applyImageUpdate'](obj,*a,**k)
        ns['toggleShow'](obj); ns['_setRotation'](obj,90,False); ns['keepTextPhoto'](obj)
        self.assertEqual(db.update_import_dbs.call_count,3)
        db.update_show.assert_called_once_with(str(self.path),1,False)
        db.update_import_dbs.reset_mock(); db.metadata_sync_settings.return_value=self.settings
        ns['toggleShow'](obj); ns['_setRotation'](obj,90,False); ns['keepTextPhoto'](obj)
        db.update_import_dbs.assert_not_called()
        db.update_show.assert_called_with(str(self.path),1,False,sync_settings=self.settings)
        db.update_manual_rotation.assert_called_with(str(self.path),1,90,False,sync_settings=self.settings)
        db.keep_text_photo.assert_called_with(str(self.path),1,sync_settings=self.settings)
        ns['settings']['SYNC_TEXT_KEEPS']=False
        ns['keepTextPhoto'](obj)
        db.keep_text_photo.assert_called_with(str(self.path),1)
        db.update_import_dbs.assert_not_called()


    def test_invalid_edits_leave_catalog_and_outbox_unchanged(self):
        for operation, values, error in (
                ('manual_rotation', (45, False), 'Invalid rotation'),
                ('manual_rotation', (True, False), 'Invalid rotation'),
                ('keep_text', (True,), 'Unexpected keep'),
                ('unknown', (), 'Unsupported metadata')):
            with self.subTest(operation=operation, values=values):
                with self.assertRaisesRegex(ValueError, error):
                    self.edit(operation, *values)
                self.assertFalse(self.conn.in_transaction)
        disabled = sync_registry.load_settings(dict(self.config, SYNC_ENABLED=False), hostname='a', catalog='frame.db')
        with self.assertRaisesRegex(ValueError, 'disabled'):
            sync_edits.edit_picture(self.conn, disabled, 1, 'show', False)
        self.assertEqual(self.conn.execute('SELECT rotation,show FROM pictures WHERE id=1').fetchone()[:], (0, 1))
        self.assertEqual(self.messages(), [])
