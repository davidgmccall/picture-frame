"""SSH coordination and read-only review using disposable inventories."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_reconcile as r


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.reports={h:dict(format=1,host=h,catalog='.frame.dropbox.db',local_sha256='a'*64,
            local_rows={'all/a.jpg':{'rotation':[0,None],'show':True,'keep_text':False}},imports={}) for h in r.HOSTS}

    def data(self,host):
        return json.dumps(self.reports[host]).encode()

    def run_review(self):
        with patch.object(r,'fetch',side_effect=lambda h,p:self.data(h)):
            return r.reconcile(self.root/'review',r.DEFAULTS)

    def test_ssh_verified_bytes_and_route(self):
        data=self.data('raspad5')
        with patch.object(r.socket,'gethostname',return_value='raspad'), patch.object(r.subprocess,'run',return_value=subprocess.CompletedProcess([],0,(r.digest(data)+'  -\n').encode()+data)) as call:
            self.assertEqual(r.fetch('raspad5',r.DEFAULTS['raspad5']),data)
            args=call.call_args.args[0]; self.assertIn('dgmpi@raspad5',args); self.assertIn('sha256sum',args[-1]); self.assertNotIn('StrictHostKeyChecking=no',args)

    def test_bad_ssh_checksum(self):
        with patch.object(r.socket,'gethostname',return_value='raspad'), patch.object(r.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'wrong\n{}')):
            with self.assertRaisesRegex(ValueError,'checksum'):r.fetch('framepi5',r.DEFAULTS['framepi5'])

    def test_local_inventory_does_not_ssh(self):
        path=self.root/'inventory.json'; path.write_bytes(self.data('raspad'))
        with patch.object(r.socket,'gethostname',return_value='raspad'), patch.object(r.subprocess,'run') as call:
            self.assertEqual(r.fetch('raspad',str(path)),path.read_bytes()); call.assert_not_called()

    def test_no_clevo_connection(self):
        with patch.object(r.subprocess,'run') as call:
            with self.assertRaises(ValueError):r.fetch('clevo','/tmp/inventory.json')
            call.assert_not_called()

    def test_conflicts_and_pending_clevo(self):
        for report in self.reports.values():
            report['imports']['clevo.frame.import.db']={'sha256':'b'*64,'rows':{'all/a.jpg':{'rotation':[90,0],'show':False,'keep_text':True}}}
        summary=self.run_review(); self.assertEqual(summary['conflicts'],2); self.assertEqual(summary['keep_text_union'],1)
        choices=json.loads((self.root/'review'/'decisions.json').read_text())['decisions']
        self.assertTrue(all(c['selected'] is None for c in choices)); self.assertEqual(summary['replacement_hosts'],['clevo'])

    def test_missing_paths_no_automatic_insertion(self):
        self.reports['raspad5']['local_rows']['all/b.jpg']={'rotation':[0,None],'show':True,'keep_text':False}
        summary=self.run_review(); self.assertEqual(summary['missing_paths'],1); self.assertEqual(summary['missing_by_host'],{'raspad':1,'framepi5':1})

    def test_different_import_hashes_stop(self):
        self.reports['framepi5']['imports']['a.import.db']={'sha256':'b'*64,'rows':{}}
        with self.assertRaisesRegex(ValueError,'inventories differ'):self.run_review()
        self.assertFalse((self.root/'review'/'summary.json').exists())

    def test_same_hash_different_rows_stop(self):
        for report in self.reports.values():report['imports']['a.import.db']={'sha256':'b'*64,'rows':{}}
        self.reports['raspad5']['imports']['a.import.db']['rows']['all/a.jpg']={'keep_text':True}
        with self.assertRaisesRegex(ValueError,'inconsistent extracted'):self.run_review()

    def test_invalid_identity_and_rows(self):
        with self.assertRaises(ValueError):r.decode(self.data('raspad'),'raspad5')
        self.reports['raspad']['local_rows']['all/a.jpg']['show']=1
        with self.assertRaises(ValueError):r.decode(self.data('raspad'),'raspad')

    def test_private_directory_and_repeat_refusal(self):
        self.run_review(); self.assertEqual((self.root/'review').stat().st_mode & 0o777,0o700)
        with self.assertRaises(FileExistsError):self.run_review()

    def test_reject_invalid_rows_import_descriptions_and_roster(self):
        for rows, error in (
            ([], 'Invalid inventory rows'),
            ({'Camera Uploads/a.jpg': {'keep_text':True}}, 'Invalid inventory path'),
            ({'a.jpg': []}, 'Invalid inventory path'),
            ({'a.jpg': {'unexpected':True}}, 'Unexpected inventory fields'),
            ({'a.jpg': {'keep_text':1}}, 'Invalid keep flag'),
            ({'a.jpg': {'keep_text':False}}, 'Empty keep-only row'),
        ):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, error):
                r.read_rows(rows)
        report = self.reports['raspad']
        for name, digest in (('../a.import.db', 'a'*64), ('a.db', 'a'*64), ('a.import.db', 'invalid')):
            report['imports'] = {name:{'sha256':digest,'rows':{}}}
            with self.subTest(name=name, digest=digest), self.assertRaisesRegex(ValueError, 'Invalid legacy import description'):
                r.decode(self.data('raspad'), 'raspad')
        with patch.object(r, 'fetch') as fetch:
            with self.assertRaisesRegex(ValueError, 'Exactly three'):
                r.reconcile(self.root/'review', {'raspad':r.DEFAULTS['raspad']})
            fetch.assert_not_called()
        self.assertFalse((self.root/'review').exists())
