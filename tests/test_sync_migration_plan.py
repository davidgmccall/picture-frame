import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_migration_plan as p, sync_reconcile as r, sync_orientation_audit as a, sync_migration as m


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name); self.review=self.root/'review'; self.audit=self.root/'audit'; self.output=self.root/'plan'
        self.path='all/private.jpg'; self.other='all/missing.jpg'
        self.reports={h:dict(format=1,host=h,catalog='.frame.dropbox.db',local_sha256='a'*64,local_rows={self.path:{'rotation':[0,None],'show':True,'keep_text':False}},imports={}) for h in r.HOSTS}
        self.reports['raspad']['local_rows'][self.path]['rotation']=[-90,None]
        self.reports['raspad5']['local_rows'][self.other]={'rotation':[0,None],'show':False,'keep_text':True}
        self.refresh()

    def refresh(self):
        with patch.object(r,'fetch',side_effect=lambda h,path:json.dumps(self.reports[h]).encode()):
            r.reconcile(self.review,r.DEFAULTS)
        def evidence(req):
            return {'host':req['host'],'inventory_sha256':req['inventory_sha256'],'snapshot_sha256':'a'*64,'photos':{path:{'status':'ok','exif':6,'tag_state':'valid','sha256':'b'*64,'size':[12,7]} for path in req['paths']}}
        with patch.object(a,'fetch',side_effect=evidence):
            self.summary=a.analyze(self.root,self.review,self.audit)
        self.kw={'expected_review':self.summary['review_sha256'],'expected_evidence':self.summary['evidence_sha256']}

    def build(self):
        return p.build(self.review,self.audit,self.output,**self.kw)

    def conflict(self):
        return json.loads((self.review/'review.json').read_bytes())['conflicts'][0]

    def evidence(self):
        return {h:json.loads((self.audit/(h+'-evidence.json')).read_bytes()) for h in r.HOSTS}

    def test_plan_preserves_explicit_and_deferred(self):
        result=self.build(); plan=json.loads((self.output/'plan.json').read_bytes())
        self.assertEqual(plan['baseline'][self.path]['rotation'],[-90,None]); self.assertEqual(plan['changes']['raspad'],{})
        for h in ('raspad5','framepi5'):
            self.assertEqual(plan['changes'][h][self.path]['desired'],{'rotation':[-90,None]})
        self.assertIn(self.other,plan['deferred']['raspad']); self.assertNotIn(self.other,plan['changes']['raspad'])
        self.assertTrue(plan['baseline'][self.other]['keep_text']); self.assertFalse(result['executable']); self.assertFalse(result['production_modified'])
        self.assertEqual(result['plan_sha256'],m.sha(self.output/'plan.json')); self.assertNotIn(self.path,json.dumps(result))

    def test_private_no_overwrite(self):
        self.build(); before=(self.output/'plan.json').read_bytes()
        with self.assertRaises(FileExistsError): self.build()
        self.assertEqual((self.output/'plan.json').read_bytes(),before); self.assertEqual(self.output.stat().st_mode&0o777,0o700)

    def test_wrong_review_hash(self):
        self.kw['expected_review']='0'*64
        with self.assertRaisesRegex(ValueError,'Unapproved'):self.build()
        self.assertFalse(self.output.exists())

    def test_evidence_tamper(self):
        file=self.audit/'raspad-evidence.json'; file.write_bytes(file.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'Unapproved photo'):self.build()

    def test_summary_tamper(self):
        file=self.audit/'summary.json'; data=json.loads(file.read_bytes()); data['approved']=1; file.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'recomputed'):self.build()

    def test_details_tamper(self):
        (self.audit/'orientation-details.json').write_text('[]')
        with self.assertRaisesRegex(ValueError,'recomputed'):self.build()

    def test_import_disagreement_stops(self):
        conflict=self.conflict(); conflict['options'].append({'value':[90,None],'sources':['import:clevo.frame.import.db']})
        with self.assertRaisesRegex(ValueError,'No safe'):p.choose(conflict,self.evidence())

    def test_import_equivalent_allowed(self):
        conflict=self.conflict(); conflict['options'].append({'value':[270,None],'sources':['import:clevo.frame.import.db']})
        self.assertEqual(p.choose(conflict,self.evidence()),[-90,None])

    def test_image_change_stops(self):
        evidence=self.evidence(); evidence['raspad5']['photos'][self.path]['sha256']='c'*64
        with self.assertRaisesRegex(ValueError,'differs'):p.choose(self.conflict(),evidence)

    def test_nonrotation_or_missing_host_stops(self):
        conflict=self.conflict(); conflict['field']='show'
        with self.assertRaisesRegex(ValueError,'Nonrotation'):p.choose(conflict,self.evidence())
        conflict=self.conflict(); conflict['options'][0]['sources']=[s for s in conflict['options'][0]['sources'] if s!='host:raspad']
        for opt in conflict['options']:opt['sources']=[s for s in opt['sources'] if s!='host:raspad']
        with self.assertRaisesRegex(ValueError,'Incomplete'):p.choose(conflict,self.evidence())

    def catalog(self):
        db=self.root/'.frame.dropbox.db'
        with closing(sqlite3.connect(db)) as c, c:
            c.execute('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,lastShownTS INTEGER)')
            c.execute('INSERT INTO pictures VALUES(?, -90,NULL,1,0)',(self.path,))
        inv=self.review/'raspad.json'
        return db,inv,{'host':'raspad','expected_inventory':m.sha(inv)}

    def test_stale_guard_ignores_slideshow_timestamp(self):
        db,inv,kw=self.catalog(); before=m.sha(db); self.assertEqual(p.check_catalog(db,inv,**kw),1); self.assertEqual(m.sha(db),before)
        with closing(sqlite3.connect(db)) as c, c:c.execute('UPDATE pictures SET lastShownTS=99')
        self.assertEqual(p.check_catalog(db,inv,**kw),1)

    def test_stale_guard_rejects_metadata_and_history(self):
        db,inv,kw=self.catalog()
        with closing(sqlite3.connect(db)) as c, c:c.execute('UPDATE pictures SET rotation=90')
        with self.assertRaisesRegex(ValueError,'metadata changed'):p.check_catalog(db,inv,**kw)
        with closing(sqlite3.connect(db)) as c, c:c.execute('CREATE TABLE sync_fake(x)')
        with self.assertRaisesRegex(ValueError,'history'):p.check_catalog(db,inv,**kw)


    def test_hash_approved_but_inconsistent_evidence_rejected(self):
        file = self.audit/'raspad-evidence.json'
        original = json.loads(file.read_bytes())
        for key, value in (('host', 'other'), ('inventory_sha256', '0'*64),
                           ('snapshot_sha256', '0'*64), ('photos', {})):
            with self.subTest(key=key):
                data = dict(original, **{key: value})
                file.write_text(json.dumps(data))
                self.kw['expected_evidence']['raspad'] = m.sha(file)
                with self.assertRaisesRegex(ValueError, 'Evidence does not match'):
                    self.build()
                self.assertFalse(self.output.exists())

    def test_hash_approved_invalid_image_evidence_rejected(self):
        file = self.audit/'raspad-evidence.json'
        original = file.read_bytes()
        for changes in ({'sha256': 'bad'}, {'tag_state': 'unknown'}, {'exif': True}, {'exif': 99}):
            with self.subTest(changes=changes):
                data = json.loads(original)
                data['photos'][self.path].update(changes)
                file.write_text(json.dumps(data))
                self.kw['expected_evidence']['raspad'] = m.sha(file)
                with self.assertRaisesRegex(ValueError, 'Invalid image evidence'):
                    self.build()
                self.assertFalse(self.output.exists())

    def test_catalog_guard_rejects_digest_and_identity(self):
        db, inv, kw = self.catalog()
        with self.assertRaisesRegex(ValueError, 'Inventory digest differs'):
            p.check_catalog(db, inv, **(kw | {'expected_inventory': '0'*64}))
        other = db.with_name('other.db')
        db.rename(other)
        with self.assertRaisesRegex(ValueError, 'Catalog identity differs'):
            p.check_catalog(other, inv, **kw)
