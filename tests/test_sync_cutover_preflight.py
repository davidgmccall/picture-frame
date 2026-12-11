import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pictureframe import sync_cutover_preflight as p, sync_migration as m, sync_reconcile as r


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.catalog=self.root/'.frame.dropbox.db'
        self.transfer=self.root/'transfer'; self.transfer.mkdir()
        self.photos=self.root/'photos'; self.photos.mkdir()
        self.output=self.root/'output'; self.state=self.root/'state'
        self.source=self.root/'source.py'; self.source.write_text('x=1\n')
        self.path='a.jpg'
        with closing(sqlite3.connect(self.catalog)) as c:
            c.execute('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,lastShownTS INTEGER)')
            c.execute('CREATE TABLE text_keeps(path TEXT PRIMARY KEY)')
            c.execute('INSERT INTO pictures VALUES(?,0,NULL,1,10)',(self.path,)); c.commit()
        self.old={'host':'raspad','catalog':self.catalog.name,'local_rows':m.metadata(self.catalog),'imports':{}}
        self.image={'status':'ok','sha256':'a'*64,'tag_state':'valid','exif':1,'size':[5,5]}
        self.request={'host':'raspad','checkout':str(self.root),'output':str(self.output),'report':self.old,
                      'evidence':{'host':'raspad','photos':{self.path:self.image}},'plan_sha256':'b'*64,
                      'source_sha256':{'source.py':m.sha(self.source)}}
        original=m.sync_worker.filesystem_type
        self.start_patch(patch.object(m.sync_worker,'filesystem_type',side_effect=lambda path:'fuse.rclone' if Path(path)==self.transfer else original(path)))
        self.start_patch(patch.object(p.socket,'gethostname',return_value='raspad'))
        self.start_patch(patch.object(p.gate,'_state_dir',return_value=self.state))
        self.photo=self.start_patch(patch.object(p.a,'photo',return_value=self.image))
        self.start_patch(patch.object(p,'process_counts',return_value={'picture-frame.py':1}))
    def start_patch(self,patcher):
        self.addCleanup(patcher.stop); return patcher.start()
    def run_host(self):
        return p.validate_host(self.request,resolve_config=lambda *_:(self.catalog,self.transfer,self.photos))
    def update(self,sql):
        with closing(sqlite3.connect(self.catalog)) as c:
            c.execute(sql); c.commit()
    def test_match_and_no_live_write(self):
        before=m.sha(self.catalog); result=self.run_host()
        self.assertTrue(result['preflight_matches']); self.assertFalse(result['activation_ready'])
        self.assertEqual(m.sha(self.catalog),before); self.assertFalse(self.state.exists())
        self.assertEqual(m.sha(self.output/'capture/local.db'),result['fresh_backup_sha256'])
        self.assertEqual(result['process_counts'],{'picture-frame.py':1})
    def test_timestamp_change_allowed(self):
        self.update('UPDATE pictures SET lastShownTS=50'); self.assertTrue(self.run_host()['preflight_matches'])
    def test_metadata_change_stops(self):
        self.update('UPDATE pictures SET show=0'); result=self.run_host()
        self.assertFalse(result['preflight_matches']); self.assertEqual(result['metadata_delta']['changed'],1)
    def test_new_photo_stops(self):
        self.update("INSERT INTO pictures VALUES('b.jpg',0,NULL,1,0)")
        self.assertEqual(self.run_host()['metadata_delta']['added'],1)
    def test_image_change_stops(self):
        self.photo.return_value=dict(self.image,sha256='c'*64)
        self.assertFalse(self.run_host()['preflight_matches'])
    def test_change_during_audit_stops(self):
        def change(*args):
            self.update('UPDATE pictures SET rotation=90'); return self.image
        self.photo.side_effect=change
        self.assertEqual(self.run_host()['during_preflight_delta']['changed'],1)
    def test_new_import_stops(self):
        (self.transfer/'clevo.frame.import.db').write_bytes(self.catalog.read_bytes())
        result=self.run_host(); self.assertFalse(result['preflight_matches']); self.assertEqual(result['import_delta']['added'],1)
    def test_existing_marker_stops(self):
        self.state.mkdir(); (self.state/'blocked').write_text('')
        with self.assertRaisesRegex(ValueError,'fence already active'):self.run_host()
        self.assertFalse(self.output.exists())
    def test_wal_stops(self):
        self.update('PRAGMA journal_mode=WAL')
        with self.assertRaisesRegex(ValueError,'DELETE mode'):self.run_host()
    def test_source_mismatch_stops(self):
        self.source.write_text('x=2\n')
        with self.assertRaisesRegex(ValueError,'source mismatch'):self.run_host()
        self.assertFalse(self.output.exists())
    def test_repeat_refuses(self):
        self.run_host()
        with self.assertRaises(FileExistsError):self.run_host()
    def test_ssh_route_and_checksum(self):
        request=dict(self.request,host='raspad5')
        result={'host':'raspad5','plan_sha256':request['plan_sha256'],'source_sha256':request['source_sha256']}
        raw=json.dumps(result).encode()
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw)) as proc:
            self.assertEqual(p.fetch(request),result)
            self.assertIn('dgmpi@raspad5',proc.call_args.args[0]); self.assertNotIn(str(self.catalog),str(proc.call_args.args[0]))
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'bad\n'+raw)):
            with self.assertRaisesRegex(ValueError,'checksum'):p.fetch(request)
        with self.assertRaisesRegex(ValueError,'Unexpected host'):p.fetch(dict(request,host='clevo'))

    def test_config_requires_consistent_disabled_settings(self):
        def write(name, enabled='false', local=None):
            (self.root/name).write_text(
                f'[DEFAULT]\nFRAME_DB={self.catalog}\nIMPORT_DIR={self.transfer}\n'
                f'LOCAL_DIR={local or self.photos}\nSYNC_ENABLED={enabled}\n')
        with patch.dict(p.os.environ):
            with self.assertRaisesRegex(ValueError,'Missing configuration'):
                p.config(self.root,'raspad')
            write('picture-frame.ini', 'true')
            with self.assertRaisesRegex(ValueError,'remain disabled'):
                p.config(self.root,'raspad')
            write('picture-frame.ini'); write('picturesDB5.ini',local=self.transfer)
            with self.assertRaisesRegex(ValueError,'disagree'):
                p.config(self.root,'raspad')
            write('picturesDB5.ini')
            self.assertEqual(p.config(self.root,'raspad'),(self.catalog,self.transfer,self.photos))

    def test_wrong_host_and_identity(self):
        for host in ('unknown','raspad5'):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError,'Wrong host'):
                p.validate_host(dict(self.request,host=host))
        for field,value in (('report',dict(self.old,catalog='wrong.db')),
                            ('evidence',dict(self.request['evidence'],host='raspad5'))):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,'identity mismatch'):
                p.validate_host(dict(self.request,**{field:value}),resolve_config=lambda *_:(self.catalog,self.transfer,self.photos))
        self.assertFalse(self.output.exists())

    def test_missing_source_stops(self):
        self.source.unlink()
        with self.assertRaisesRegex(ValueError,'source mismatch'): self.run_host()

    def test_mount_change_stops(self):
        self.photo.side_effect=lambda *_: self.change_mount()
        with self.assertRaisesRegex(ValueError,'Transfer mount changed'): self.run_host()

    def change_mount(self):
        m.sync_worker.filesystem_type.side_effect=lambda _: 'ext4'
        return self.image

    def test_import_manifest_changes_stops(self):
        def change(*_):
            (self.transfer/'clevo.frame.import.db').write_bytes(self.catalog.read_bytes())
            return self.image
        self.photo.side_effect=change
        with self.assertRaisesRegex(ValueError,'Import manifest changed'): self.run_host()

    def test_import_content_changes_stops(self):
        imported=self.transfer/'clevo.frame.import.db'
        imported.write_bytes(self.catalog.read_bytes())
        def change(*_):
            imported.write_bytes(b'changed')
            return self.image
        self.photo.side_effect=change
        with self.assertRaisesRegex(ValueError,'Import changed during preflight'): self.run_host()

    def test_stable_import_and_removed_photo(self):
        imported=self.transfer/'clevo.frame.import.db'
        imported.write_bytes(self.catalog.read_bytes())
        self.old['imports'][imported.name]={'sha256':m.sha(imported),'rows':self.old['local_rows']}
        self.update('DELETE FROM pictures')
        result=self.run_host()
        self.assertEqual(result['metadata_delta']['removed'],1)
        self.assertEqual(result['legacy_import_sha256'],{imported.name:m.sha(imported)})

    def test_local_fetch(self):
        with patch.object(p,'validate_host',return_value={'ok':True}) as validate:
            self.assertEqual(p.fetch(self.request),{'ok':True})
            validate.assert_called_once_with(self.request)

    def test_remote_identity_and_missing_header(self):
        request=dict(self.request,host='raspad5')
        result={k:request[k] for k in ('host','plan_sha256','source_sha256')}
        for field in result:
            raw=json.dumps(dict(result,**{field:'wrong'})).encode()
            with self.subTest(field=field), patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw)):
                with self.assertRaisesRegex(ValueError,'identity mismatch'): p.fetch(request)
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'no newline')):
            with self.assertRaisesRegex(ValueError,'checksum mismatch'): p.fetch(request)

    def test_run_summary_and_route_checks(self):
        from pictureframe import sync_migration_plan as mp
        reports={host:{} for host in r.HOSTS}
        evidence={host:{} for host in r.HOSTS}
        plan={'review_sha256':'review','evidence_sha256':'evidence'}
        digest='plan'
        def run(output):
            return p.run(self.root,'review','audit','plan',output,digest=digest,source_files=['source.py'])
        with patch.object(p.b,'load',return_value=(plan,reports,None)), patch.object(mp,'load_evidence',return_value=(None,{},evidence,None,None)) as load, patch.object(p,'fetch') as fetch:
            with self.assertRaisesRegex(ValueError,'Evidence inventory mismatch'): run(self.output)
            fetch.assert_not_called()
            load.return_value=(None,reports,evidence,None,None)
            def result(req):
                return {'host':req['host'],'plan_sha256':digest,'source_sha256':req['source_sha256'],'preflight_matches':True}
            fetch.side_effect=result
            self.assertTrue(run(self.output)['preflight_matches'])
            self.assertEqual(len(fetch.call_args_list),3)
            self.assertFalse(json.loads((self.output/'summary.json').read_text())['activation_ready'])
            def mixed(req):
                res=result(req)
                if req['host']=='raspad': res['preflight_matches']=False
                elif req['host']=='raspad5': res['host']='wrong'
                else: res['plan_sha256']='wrong'
                return res
            fetch.side_effect=mixed
            summary=run(self.root/'mixed')
            self.assertFalse(summary['preflight_matches'])
            self.assertEqual(summary['hosts']['raspad5']['error'],'ValueError')
            self.assertEqual(summary['hosts']['framepi5']['error'],'ValueError')


class ProcessInventoryTests(unittest.TestCase):
    def test_process_inventory_ignores_unreadable_and_own_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ('not-pid','1','2','3','4'):
                (root/name).mkdir()
            (root/'1/cmdline').write_bytes(b'python\x00/dir/picture-frame.py\x00picture-frame.py\x00')
            (root/'2/cmdline').write_bytes(b'/bin/bash\x00sync_framepi5.bash\x00picturesDB5.py\x00')
            (root/'3/cmdline').write_bytes(b'picturesDB5.py\x00')
            with patch.object(p,'Path',return_value=root), patch.object(p.os,'getpid',return_value=3):
                self.assertEqual(p.process_counts(),{'picture-frame.py':1,'picturesDB5.py':1,'sync_framepi5.bash':1})
