from contextlib import contextmanager,closing
import ast
from pathlib import Path
import sqlite3,tempfile,types,unittest
from unittest.mock import patch,Mock
from pictureframe import sync_deferred_index as d

class DeferredIndexTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.photos=self.root/'photos';self.photos.mkdir();(self.photos/'all').mkdir();(self.photos/'CameraUploads').mkdir()
        self.file=self.photos/'all/photo.jpg';self.file.write_bytes(b'photo')
        self.catalog=self.root/'frame.db'
        with closing(sqlite3.connect(self.catalog)) as conn:
            conn.executescript('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER); CREATE TABLE text_keeps(path TEXT PRIMARY KEY); CREATE TABLE sync_message_receipts(recipient TEXT,catalog TEXT,message_id TEXT,sha256 TEXT,sender TEXT,created_ns INTEGER, PRIMARY KEY(recipient,catalog,message_id));');conn.commit()
    def message(self,sender,dest,path,clock=1):
        raw=d.sm.new_message(sender=sender,recipient=dest,catalog='frame.db',path=path,changes={'show':False},logical_clock=clock,event_id='11111111411141118111111111111111')
        return d.sm.decode_message(raw)['id'],dict(data=raw.decode('ascii'),attempts=0,acknowledged=False)
    def originals(self):
        return dict([self.message('framepi5','raspad',f'all/{i}.jpg') for i in range(21)]+[self.message('raspad','framepi5','all/photo.jpg')])
    def test_original_routes(self):
        targets=d.original_targets(self.originals());self.assertEqual(len(targets['raspad']),21);self.assertEqual(len(targets['framepi5']),1)
    def test_wrong_route_rejected(self):
        entries=self.originals();mid=next(iter(entries));entries.pop(mid);entries.update([self.message('raspad5','raspad','all/wrong.jpg')]);self.assertRaises(ValueError,d.original_targets,entries)
    def test_selected_only_present(self):
        self.assertEqual(d.selected_files(self.photos,['all/missing.jpg','all/photo.jpg','all/photo.jpg']),[str(self.file)])
    def test_alias_and_ambiguity(self):
        f=self.photos/'CameraUploads/a.jpg';f.write_bytes(b'x');self.assertEqual(d.selected_files(self.photos,['Camera Uploads/a.jpg']),[str(f)])
        (self.photos/'Camera Uploads').mkdir();(self.photos/'Camera Uploads/a.jpg').write_bytes(b'y');self.assertRaises(ValueError,d.selected_files,self.photos,['Camera Uploads/a.jpg'])
    def test_traversal_and_outside_symlink(self):
        self.assertRaises(ValueError,d.selected_files,self.photos,['../frame.db']);(self.photos/'all/outside.jpg').symlink_to(self.catalog);self.assertRaises(ValueError,d.selected_files,self.photos,['all/outside.jpg'])
    def test_backup_consistent_and_private(self):
        folder=self.root/'backup';folder.mkdir(mode=0o700);result=d.snapshot_before(self.catalog,folder);self.assertEqual(d.s.m.sha(Path(result['path'])),result['sha256']);self.assertEqual(Path(result['path']).stat().st_mode&0o777,0o600);self.assertRaises(ValueError,d.snapshot_before,self.catalog,folder)
    def test_scanner_contract_and_deferred_receipt(self):
        mid,row=self.message('framepi5','raspad','all/photo.jpg');raw=row['data'].encode();
        with closing(sqlite3.connect(self.catalog)) as conn:self.assertEqual(d.sc.consume_message(conn,raw,recipient='raspad',catalog='frame.db'),d.sc.DEFERRED)
        calls=[];db=types.SimpleNamespace(IMPORT_DIR='legacy',logger=None,find_files=lambda *_:(),file_to_dict=lambda p:{},log_exception=lambda *a:None,_person_name_rules=lambda _:[],photo_scanner=types.SimpleNamespace(load_legacy_settings=lambda *a:{},compile_scan_pattern=lambda a:None))
        @contextmanager
        def connection(path,**kwargs):
            calls.append(kwargs)
            with closing(sqlite3.connect(path)) as conn:yield conn;conn.commit()
        db.Connection=connection
        def scan(local_dir,pattern,old_json,connect,rules):
            self.assertIsNone(db.IMPORT_DIR);files=list(db.find_files(local_dir,'*'));self.assertEqual(files,[str(self.file)])
            for filename in files:
                with connect() as conn:conn.execute('INSERT OR IGNORE INTO pictures VALUES (?,0,NULL,1)',(filename.removeprefix(local_dir),))
            return len(files)
        db._scan_files=scan
        result=d.scan_selected(db,dict(DB_LOAD_OLD_JSON=False,FRAME_FILE=None,EXCLUDE_FILE=None,SCAN_EXTS=['jpg']),['all/photo.jpg','all/missing.jpg'],self.catalog,self.photos)
        self.assertEqual(result,dict(selected=1,processed=1));self.assertEqual(calls,[dict(copy=False,import_db=False,timeout=.25)]);self.assertEqual(db.IMPORT_DIR,'legacy')
        with closing(sqlite3.connect(self.catalog)) as conn:
            self.assertEqual(d.sc.consume_message(conn,raw,recipient='raspad',catalog='frame.db'),d.sc.APPLIED);self.assertEqual(conn.execute('SELECT show FROM pictures').fetchone()[0],0);self.assertEqual(d.sc.consume_message(conn,raw,recipient='raspad',catalog='frame.db'),d.sc.DUPLICATE)
    def test_empty_selection_never_opens_scanner(self):
        self.assertEqual(d.scan_selected(None,{},['all/missing.jpg'],self.catalog,self.photos),dict(selected=0,processed=0))
    def test_delivery_outcome(self):
        orig=self.originals();expected=dict(orig);report={mid:dict(state='delivered') for mid in orig};entries=dict(orig)
        for clock in (2,3):
            for dest in ('raspad5','framepi5','clevo'):
                mid,row=self.message('raspad',dest,'all/test.jpg',clock);expected[mid]=row;entries[mid]=dict(row,acknowledged=dest!='clevo');report[mid]=dict(state='offline_pending_published' if dest=='clevo' else 'delivered')
        mid=next(iter(d.original_targets(orig)['framepi5']));report[mid]['state']='deferred_missing_catalog_missing';out=d.outcome(orig,expected,entries,report);self.assertEqual(out['raspad_delivered'],21);self.assertEqual(out['clevo_pending'],2)
        report[next(iter(d.original_targets(orig)['raspad']))]['state']='recipient_processing_pending';self.assertEqual(d.outcome(orig,expected,entries,report)['raspad_delivered'],20)
    def test_actual_scanner_contract(self):
        source=(Path(d.__file__).resolve().parents[1]/'picturesDB5.py').read_text();tree=ast.parse(source)
        funcs={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
        for name in ('scanner_process_lock','_scan_files','_store_scanned_picture'):self.assertIn(name,funcs)
        scan=funcs['_scan_files'];self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='find_files' for n in ast.walk(scan)))
        self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='_store_scanned_picture' for n in ast.walk(scan)))
        self.assertTrue(any(isinstance(n,ast.Constant) and isinstance(n.value,str) and 'insert or ignore into pictures' in n.value.lower() for n in ast.walk(funcs['_store_scanned_picture'])))
