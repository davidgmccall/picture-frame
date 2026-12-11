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

    def test_selected_file_disappears_after_observation(self):
        with patch.object(d.live, 'photo_state', return_value='present'):
            self.assertEqual(d.selected_files(self.photos, ['all/gone.jpg']), [])

    def test_reverse_camera_alias(self):
        alias = self.photos/'Camera Uploads'
        alias.mkdir()
        file = alias/'reverse.jpg'
        file.write_bytes(b'photo')
        self.assertEqual(d.selected_files(self.photos, ['CameraUploads/reverse.jpg']), [str(file)])

    def frame_ini(self):
        (self.root/'picture-frame.ini').write_text(f'[raspad]\nLOCAL_DIR={self.photos}\n')

    def test_scan_local_uses_only_missing_rows(self):
        import sys
        self.frame_ini()
        folder = self.root/'scan'; folder.mkdir()
        with closing(sqlite3.connect(self.catalog)) as conn:
            conn.execute('INSERT INTO pictures VALUES (?,0,NULL,1)', ('all/photo.jpg',)); conn.commit()
        identity = (123, 'frame')
        config = dict(FRAME_DB=str(self.catalog), LOCAL_DIR=str(self.photos))
        db = types.SimpleNamespace(__file__=str(self.root/'picturesDB5.py'), HOSTNAME='raspad', DATABASE_REQUIRED=(),
                                   load_config=Mock(return_value={'raspad':config}))
        @contextmanager
        def lock(path):
            self.assertEqual(path, str(self.catalog)); yield True
        db.scanner_process_lock = lock
        def scan(scanner, settings, paths, catalog, photos):
            import sys
            self.assertIs(scanner, db); self.assertEqual(paths, ['all/missing.jpg'])
            self.assertEqual(catalog, self.catalog); self.assertEqual(photos, self.photos)
            print('private stdout'); print('private stderr', file=sys.stderr)
            with closing(sqlite3.connect(catalog)) as conn:
                conn.execute('INSERT INTO pictures VALUES (?,0,NULL,1)', (paths[0],)); conn.commit()
            return dict(selected=1, processed=1)
        with patch.dict(sys.modules, {'picturesDB5':db}), \
             patch.object(d.edit, 'context', return_value=(self.root,self.catalog,{},identity)), \
             patch.object(d.s.c, 'fence_required') as fence, \
             patch.object(d.s, 'frame_process', return_value=identity), \
             patch.object(d, 'scan_selected', side_effect=scan), \
             patch.object(d.s.c, 'durable_json') as durable:
            result = d.scan_local({'host':'raspad'}, ['all/photo.jpg','all/missing.jpg'], folder)
            self.assertEqual(fence.call_count, 2)
            self.assertEqual(result['remaining_missing'], 0)
            self.assertEqual(result['processed'], 1)
            self.assertEqual(durable.call_args_list[0].args[1]['missing'], ['all/missing.jpg'])
            self.assertEqual(durable.call_args_list[-1].args, (folder/'scan-result.json',result))
            self.assertEqual((folder/'scanner-private.log').read_text(), 'private stdout\nprivate stderr\n')
            with closing(sqlite3.connect(folder/'before-index.db')) as conn:
                self.assertEqual(conn.execute('SELECT path FROM pictures').fetchall(), [('all/photo.jpg',)])

    def test_scan_local_refuses_unauthorized_host(self):
        with patch.object(d.edit, 'context', return_value=(self.root,self.catalog,{},None)):
            with self.assertRaisesRegex(ValueError, 'Only raspad'):
                d.scan_local({'host':'framepi5'}, [], self.root)

    def test_audit_retains_expected_messages_and_rejects_bad_evidence(self):
        original = self.originals(); expected = dict(original)
        report = {mid:dict(state='delivered') for mid in original}
        summary = dict(original_count=22, states={'delivered':22}, other_message_files={'raspad':0})
        def read(path):
            return original if path.name == 'messages.json' else report
        with patch.object(d.live, 'coordinate', return_value=summary) as coordinate, \
             patch.object(d.s.a, 'private_json', side_effect=read):
            self.assertEqual(d.audit({}, self.root, original, expected), (summary, original, report))
            self.assertEqual(coordinate.call_args.kwargs['call'], d.edit.read_retry)
            for update, error in [({'original_count':21}, 'Inconsistent audit'),
                                  ({'states':{'receipt_mismatch':1}}, 'Inconsistent audit'),
                                  ({'other_message_files':{'raspad':1}}, 'Unknown message')]:
                with patch.object(d.live, 'coordinate', return_value=dict(summary, **update)):
                    with self.assertRaisesRegex(ValueError, error):
                        d.audit({}, self.root, original, expected)

    def test_photo_evidence_present_and_missing(self):
        import hashlib
        self.frame_ini()
        with closing(sqlite3.connect(self.catalog)) as conn:
            conn.execute('INSERT INTO pictures VALUES (?,0,NULL,1)', ('all/photo.jpg',)); conn.commit()
        with patch.object(d.edit, 'context', return_value=(self.root,self.catalog,{},None)):
            present = d.photo_evidence({'host':'raspad'}, 'all/photo.jpg')
            self.assertEqual(present['photo_file'], 'present')
            self.assertTrue(present['catalog_path_present'])
            self.assertEqual(present['size'], 5)
            self.assertEqual(present['sha256'], hashlib.sha256(b'photo').hexdigest())
            missing = d.photo_evidence({'host':'raspad'}, 'all/missing.jpg')
            self.assertEqual(missing['photo_file'], 'missing')
            self.assertFalse(missing['catalog_path_present'])
            self.assertNotIn('sha256',missing)

    def test_photo_rpc_local_and_remote(self):
        import hashlib,json
        q = {'host':'raspad','checkout':str(self.root),'source_sha256':{}}
        evidence = {'host':'raspad','photo_file':'missing'}
        raw = json.dumps(evidence).encode()
        wire = hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw
        with patch.object(d.socket, 'gethostname', return_value='raspad'), \
             patch.object(d, 'photo_evidence', return_value=evidence) as local, \
             patch.object(d.subprocess, 'run') as remote:
            self.assertEqual(d.photo_rpc(q,'all/photo.jpg'), evidence)
            local.assert_called_once_with(q,'all/photo.jpg'); remote.assert_not_called()
        with patch.object(d.socket, 'gethostname', return_value='clevo'), \
             patch.object(d.subprocess, 'run', return_value=types.SimpleNamespace(stdout=wire)) as remote:
            self.assertEqual(d.photo_rpc(q,'all/photo.jpg'), evidence)
            self.assertIn('dgmpi@raspad', remote.call_args.args[0]); self.assertTrue(remote.call_args.kwargs['check'])
            remote.return_value.stdout = b'bad\n'+raw
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                d.photo_rpc(q,'all/photo.jpg')
            with self.assertRaisesRegex(ValueError, 'Wrong host'):
                d.photo_rpc(dict(q,host='unknown'),'all/photo.jpg')
            raw = b'{"host":"raspad5"}'
            remote.return_value.stdout = hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw
            with self.assertRaisesRegex(ValueError, 'Wrong photo observation host'):
                d.photo_rpc(q,'all/photo.jpg')

    def test_run_index_wait_and_verify_only(self):
        orig = self.originals(); targets = d.original_targets(orig)
        mid = next(iter(targets['raspad']))
        delivered = {message_id:dict(state='delivered') for message_id in orig}
        report = dict(delivered); report[mid] = dict(state='deferred_missing_catalog_present')
        summary = {'original_count':22}; evidence = {'photo_file':'missing'}
        requests = {h:{'host':h} for h in d.HOSTS}
        for mode, initial_report, counts, expected_scans, clock in [
            ('--index',report,[20,20,21],1,[0,1]),
            ('--index',delivered,[21,21],0,[0]),
            ('--verify',report,[20,20],0,[0,361]),
        ]:
            with self.subTest(mode=mode, counts=counts), \
                 patch.object(d,'audit',return_value=(summary,{},initial_report)), \
                 patch.object(d,'outcome',side_effect=[dict(raspad_delivered=c) for c in counts]), \
                 patch.object(d,'scan_local',return_value={'selected':1}) as scanner, \
                 patch.object(d.time,'monotonic',side_effect=clock), \
                 patch.object(d.time,'sleep') as sleep, \
                 patch.object(d,'photo_rpc',return_value=evidence) as photo, \
                 patch.object(d.s.c,'durable_json') as durable:
                result = d.run(requests,self.root,orig,orig,mode)
                self.assertEqual(scanner.call_count,expected_scans)
                if expected_scans:
                    scanner.assert_called_once_with(requests['raspad'],[targets['raspad'][mid]],self.root)
                    sleep.assert_called_once_with(15)
                else: sleep.assert_not_called()
                self.assertEqual(result['all_raspad_delivered'], counts[-1]==21)
                self.assertEqual(photo.call_count,len(d.HOSTS))
                durable.assert_called_once_with(self.root/'summary.json',result)

    def test_scan_local_refuses_active_scanner(self):
        import sys
        self.frame_ini()
        config = dict(FRAME_DB=str(self.catalog), LOCAL_DIR=str(self.photos))
        @contextmanager
        def lock(path):
            yield False
        db = types.SimpleNamespace(__file__=str(self.root/'picturesDB5.py'), HOSTNAME='raspad', DATABASE_REQUIRED=(),
                                   load_config=Mock(return_value={'raspad':config}), scanner_process_lock=lock)
        with patch.dict(sys.modules, {'picturesDB5':db}), \
             patch.object(d.edit, 'context', return_value=(self.root,self.catalog,{},None)), \
             patch.object(d, 'snapshot_before') as backup, \
             patch.object(d, 'scan_selected') as scan:
            with self.assertRaisesRegex(ValueError, 'Another scanner is active'):
                d.scan_local({'host':'raspad'}, ['all/photo.jpg'], self.root)
            backup.assert_not_called(); scan.assert_not_called()

    def test_photo_evidence_rejects_mutation_during_hash(self):
        self.frame_ini()
        def mutate(path):
            path.write_bytes(b'changed photo')
            return 'unused'
        with patch.object(d.edit, 'context', return_value=(self.root,self.catalog,{},None)), \
             patch.object(d.s.m, 'sha', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'Photo changed while hashing'):
                d.photo_evidence({'host':'raspad'}, 'all/photo.jpg')
