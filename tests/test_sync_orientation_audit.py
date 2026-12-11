"""Read-only orientation evidence on temporary photographs and mock SSH."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageOps
from pictureframe import sync_orientation_audit as a, sync_reconcile as r


def image(path, tag=6):
    path.parent.mkdir(parents=True,exist_ok=True)
    with Image.new('RGB',(12,7),'red') as im:
        exif=Image.Exif()
        if tag is not None: exif[274]=tag
        im.save(path,exif=exif)


def record(tag=6,digest='a'*64):
    return {'status':'ok','exif':tag,'tag_state':'valid' if tag else 'absent','size':[12,7],'sha256':digest}


def sample():
    p='all/private.jpg'; q='all/missing.jpg'
    review={'conflicts':[{'path':p,'field':'rotation','options':[{'value':[0,None],'sources':['host:raspad','host:raspad5']},{'value':[-90,None],'sources':['host:framepi5']}]}], 'missing':{q:['raspad']}, 'replacements':['clevo']}
    evidence={h:{'photos':{p:record(),q:record()}} for h in r.HOSTS}
    return review,evidence


class OrientationAuditTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root=Path(tmp.name).resolve()

    def test_exif_transforms_match_pillow(self):
        with Image.new('RGB',(3,2)) as im:
            im.putdata([(i*30,0,0) for i in range(6)])
            for tag,(angle,mirror) in a.EXIF.items():
                source=im.copy(); source.getexif()[274]=tag
                expected=ImageOps.exif_transpose(source)
                oriented=source.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirror else source
                actual=oriented.rotate(angle,expand=True)
                self.assertEqual((actual.size,actual.tobytes()),(expected.size,expected.tobytes()),tag)

    def test_zero_null_and_explicit_override(self):
        self.assertEqual(a.effective([0,None],6),(270,False)); self.assertEqual(a.effective([0,0],6),(0,False))
        self.assertEqual(a.effective([-90,None],6),(270,False)); self.assertIsNone(a.effective([0,None],None))

    def test_photo_hash_and_tag(self):
        p=self.root/'all/a.jpg'; image(p); before=p.read_bytes(); out=a.photo(self.root,'all/a.jpg')
        self.assertEqual(out,record(digest=hashlib.sha256(before).hexdigest())); self.assertEqual(p.read_bytes(),before)

    def test_missing_exif_distinct(self):
        p=self.root/'a.jpg'; image(p,None); out=a.photo(self.root,'a.jpg')
        self.assertEqual(out['tag_state'],'absent'); self.assertIsNone(out['exif'])

    def test_alias_and_ambiguous(self):
        image(self.root/'Camera Uploads/a.jpg'); self.assertEqual(a.photo(self.root,'CameraUploads/a.jpg')['status'],'ok')
        image(self.root/'CameraUploads/a.jpg'); self.assertEqual(a.photo(self.root,'CameraUploads/a.jpg')['status'],'ambiguous_alias')

    def test_missing_and_unreadable(self):
        self.assertEqual(a.photo(self.root,'a.jpg')['status'],'missing'); (self.root/'a.jpg').write_text('not image')
        self.assertEqual(a.photo(self.root,'a.jpg')['status'],'image_unreadable')

    def test_escape_rejected(self):
        with self.assertRaises(ValueError): a.photo(self.root,'../a.jpg')
        (self.root/'link').symlink_to('/etc/passwd'); self.assertEqual(a.photo(self.root,'link')['status'],'outside_root')

    def test_majority_equivalent_effective(self):
        review,evidence=sample(); s,details,missing=a.summarize(review,evidence)
        self.assertEqual(s['majority_host_pairs'],{'raspad+raspad5':1}); self.assertEqual(s['minority_hosts'],{'framepi5':1})
        self.assertEqual(s['effective_orientation_categories'],{'same_effective_orientation':1}); self.assertEqual(s['missing_catalog_photo_status'],{'raspad:ok':1}); self.assertEqual(s['approved'],0)

    def test_different_bytes_not_equivalent(self):
        review,evidence=sample(); evidence['framepi5']['photos']['all/private.jpg']=record(digest='b'*64)
        self.assertEqual(a.summarize(review,evidence)[0]['effective_orientation_categories'],{'different_photo_bytes':1})

    def test_different_effective_and_no_exif(self):
        review,evidence=sample()
        for h in r.HOSTS: evidence[h]['photos']['all/private.jpg']=record(1)
        self.assertEqual(a.summarize(review,evidence)[0]['effective_orientation_categories'],{'different_effective_orientation':1})
        for h in r.HOSTS: evidence[h]['photos']['all/private.jpg']=record(None)
        self.assertEqual(a.summarize(review,evidence)[0]['effective_orientation_categories'],{'no_valid_exif_evidence':1})

    def test_ssh_route_and_private_payload(self):
        request={'host':'raspad5','paths':['all/private.jpg']}; data=json.dumps({'host':'raspad5'}).encode()
        with patch.object(a.socket,'gethostname',return_value='raspad'), patch.object(a.subprocess,'run',return_value=subprocess.CompletedProcess([],0,hashlib.sha256(data).hexdigest().encode()+b'\n'+data)) as run:
            self.assertEqual(a.fetch(request),{'host':'raspad5'}); args=run.call_args.args[0]
            self.assertIn('dgmpi@raspad5',args); self.assertNotIn('private.jpg',' '.join(args)); self.assertIn(b'private.jpg',run.call_args.kwargs['input']); compile(run.call_args.kwargs['input'],'<ssh>','exec')

    def test_bad_checksum_and_no_clevo(self):
        with patch.object(a.socket,'gethostname',return_value='raspad'), patch.object(a.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'bad\n{}')) as run:
            with self.assertRaisesRegex(ValueError,'checksum'): a.fetch({'host':'framepi5'})
            with self.assertRaises(ValueError): a.fetch({'host':'clevo'})
            self.assertEqual(run.call_count,1)

    def test_agent_verifies_preserved_copies_and_reads_photo(self):
        import sys
        from types import SimpleNamespace
        from pictureframe import sync_migration as m
        checkout=self.root/'checkout'; checkout.mkdir()
        inventory=self.root/'inventory'; inventory.mkdir()
        photo_root=self.root/'photos'; photo_root.mkdir(); image(photo_root/'all/a.jpg')
        (inventory/'local.db').write_bytes(b'preserved-local')
        (inventory/'import-000000.db').write_bytes(b'preserved-import')
        report={'format':1,'host':'raspad','local_sha256':m.sha(inventory/'local.db'),
                'imports':{'clevo.frame.import.db':{'file':'import-000000.db','sha256':m.sha(inventory/'import-000000.db')}}}
        file=inventory/'inventory.json'; file.write_text(json.dumps(report))
        class Parser(dict):
            def read(self, path):
                self['raspad']={'LOCAL_DIR':str(photo_root)}; return [path]
        request={'host':'raspad','checkout':str(checkout),'inventory':str(file),'inventory_sha256':m.sha(file),'paths':['all/a.jpg','all/b.jpg']}
        with patch.dict(sys.modules,{'envconfigparser':SimpleNamespace(EnvConfigParser=Parser)}), patch.object(a.socket,'gethostname',return_value='raspad'):
            with patch.object(sys,'path',sys.path.copy()):
                out=a.collect(request); self.assertEqual(out['photos']['all/a.jpg']['status'],'ok'); self.assertEqual(out['photos']['all/b.jpg']['status'],'missing')
                (inventory/'import-000000.db').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'import checksum'):a.collect(request)

    def test_full_review_with_private_evidence(self):
        from pictureframe import sync_migration as m
        reports={h:dict(format=1,host=h,catalog='.frame.dropbox.db',local_sha256='a'*64,local_rows={'all/private.jpg':{'rotation':[0,None],'show':True,'keep_text':False}},imports={}) for h in r.HOSTS}
        reports['framepi5']['local_rows']['all/private.jpg']['rotation']=[-90,None]
        with patch.object(r,'fetch',side_effect=lambda h,p:json.dumps(reports[h]).encode()):r.reconcile(self.root/'review',r.DEFAULTS)
        def evidence(request):
            return {'host':request['host'],'inventory_sha256':request['inventory_sha256'],'snapshot_sha256':'a'*64,'photos':{p:record() for p in request['paths']}}
        with patch.object(a,'fetch',side_effect=evidence):
            out=a.analyze(self.root,self.root/'review',self.root/'audit')
        self.assertEqual(out['effective_orientation_categories'],{'same_effective_orientation':1}); self.assertEqual(out['majority_vote_exif_comparison'],{'matches_exif':2}); self.assertEqual(out['approved'],0)
        self.assertNotIn('private.jpg',json.dumps(out)); self.assertEqual((self.root/'audit').stat().st_mode&0o777,0o700)
        self.assertEqual(out['evidence_sha256']['raspad'],m.sha(self.root/'audit'/'raspad-evidence.json'))

    def test_noncanonical_nonregular_nonlocal_and_changed_photo(self):
        from pictureframe import sync_migration as m
        with self.assertRaisesRegex(ValueError,'Noncanonical'):a.photo(self.root,'Camera Uploads/a.jpg')
        (self.root/'directory').mkdir()
        self.assertEqual(a.photo(self.root,'directory')['status'],'not_regular')
        p=self.root/'a.jpg'; image(p,9)
        self.assertEqual(a.photo(self.root,'a.jpg')['tag_state'],'invalid')
        with patch.object(m,'local',side_effect=ValueError('nonlocal')):
            self.assertEqual(a.photo(self.root,'a.jpg')['status'],'unreadable_or_nonlocal')
        with patch.object(a,'stat_key',side_effect=[(1,),(2,)]):
            self.assertEqual(a.photo(self.root,'a.jpg')['status'],'changed_during_read')
        with patch.object(a,'stat_key',side_effect=[(1,),(1,),(2,)]):
            self.assertEqual(a.photo(self.root,'a.jpg')['status'],'changed_during_read')
        alias=self.root/'CameraUploads/a.jpg'; alias.parent.mkdir(); image(alias)
        other=self.root/'Camera Uploads/a.jpg'; other.parent.mkdir(); other.hardlink_to(alias)
        self.assertEqual(a.photo(self.root,'CameraUploads/a.jpg')['status'],'ok')

    def test_collect_rejects_invalid_preserved_evidence(self):
        import sys
        from types import SimpleNamespace
        from pictureframe import sync_migration as m
        checkout=self.root/'checkout'; checkout.mkdir()
        folder=self.root/'inventory'; folder.mkdir()
        photos=self.root/'photos'; photos.mkdir()
        (folder/'local.db').write_bytes(b'catalog fixture')
        (folder/'import.db').write_bytes(b'import fixture')
        report=dict(format=1,host='raspad',local_sha256=m.sha(folder/'local.db'),imports={'old':{'file':'import.db','sha256':m.sha(folder/'import.db')}})
        path=folder/'inventory.json'
        q=dict(host='raspad',checkout=str(checkout),inventory=str(path),paths=[])
        class Parser(dict):
            def read(self,name):
                self['raspad']={'LOCAL_DIR':str(photos)}; return [name]
        def update(value):
            path.write_text(json.dumps(value)); q['inventory_sha256']=m.sha(path)
        update(report)
        with patch.dict(sys.modules,{'envconfigparser':SimpleNamespace(EnvConfigParser=Parser)}),patch.object(a.socket,'gethostname',return_value='raspad'),patch.object(sys,'path',sys.path.copy()):
            self.assertEqual(a.fetch(q)['photos'],{})
            for host in ('clevo','raspad5'):
                with self.assertRaisesRegex(ValueError,'Wrong host'):a.collect(dict(q,host=host))
            with self.assertRaisesRegex(ValueError,'inventory differs'):a.collect(dict(q,inventory_sha256='wrong'))
            for value,expected in [(dict(report,format=2),'identity'),(dict(report,host='raspad5'),'identity'),(dict(report,local_sha256='wrong'),'catalog checksum'),(dict(report,imports={'old':{'file':'../import.db','sha256':'wrong'}}),'copy name')]:
                update(value)
                with self.assertRaisesRegex(ValueError,expected):a.collect(q)
            update(report)
            with patch.object(Parser,'read',return_value=[]),self.assertRaisesRegex(ValueError,'Missing INI'):a.collect(q)
            def different(parser,name):
                parser['raspad']={'LOCAL_DIR':str(photos if name.endswith('picture-frame.ini') else checkout)}; return [name]
            with patch.object(Parser,'read',different),self.assertRaisesRegex(ValueError,'Photo roots differ'):a.collect(q)
            for paths in (['a.jpg','a.jpg'],['Camera Uploads/a.jpg']):
                with self.assertRaisesRegex(ValueError,'Invalid request paths'):a.collect(dict(q,paths=paths))

    def test_summary_without_majority_and_incomplete_evidence(self):
        review,evidence=sample(); path=review['conflicts'][0]['path']
        review['conflicts'].append(dict(field='show',path=path,options=[]))
        review['conflicts'][0]['options'][0]['sources']=['host:raspad','legacy:fixture']
        result=a.summarize(review,evidence)[0]
        self.assertEqual(result['rotation_conflicts'],1); self.assertEqual(result['majority_host_pairs'],{})
        self.assertEqual(result['effective_orientation_categories'],{'incomplete_image_evidence':1})
        review,evidence=sample()
        review['conflicts'][0]['options'][0]['value']=[90,None]
        evidence['raspad']['photos'][path]={'status':'missing'}
        result=a.summarize(review,evidence)[0]
        self.assertEqual(result['majority_kind'],{'stored_override':1})
        self.assertEqual(result['effective_orientation_categories'],{'incomplete_image_evidence':1})
        self.assertEqual(result['majority_vote_exif_comparison']['no_valid_exif_evidence'],1)

    def test_analyze_rejects_invalid_host_and_photo_evidence(self):
        from pictureframe import sync_rotation_review as rr
        review,_=sample(); path=review['conflicts'][0]['path']; missing=next(iter(review['missing']))
        hashes={h:'a'*64 for h in r.HOSTS}
        directory=self.root/'review'; directory.mkdir()
        for h in r.HOSTS:(directory/(h+'.json')).write_text('{}')
        def fetch(q):
            return dict(host=q['host'],inventory_sha256=hashes[q['host']],snapshot_sha256='b'*64,photos={p:record() for p in q['paths']})
        cases=[('host','wrong','host'),('inventory_sha256','wrong','host'),('snapshot_sha256','wrong','host'),('photos',{},'host'),('photos',{path:record(digest='bad'),missing:record()},'photo'),('photos',{path:dict(record(),tag_state='bad'),missing:record()},'photo'),('photos',{path:dict(record(),exif=9),missing:record()},'photo')]
        with patch.object(rr,'load_review',return_value=(review,'review',hashes)),patch.object(r,'decode',return_value={'local_sha256':'b'*64}):
            for i,(key,value,message) in enumerate(cases):
                with self.subTest(key=key,message=message),patch.object(a,'fetch',side_effect=lambda q:dict(fetch(q),**{key:value})):
                    with self.assertRaisesRegex(ValueError,'Invalid '+message+' evidence'):a.analyze(self.root,directory,self.root/('audit-'+str(i)))
            with patch.object(a,'fetch',side_effect=lambda q:dict(fetch(q),photos={path:{'status':'missing'},missing:record()})):
                result=a.analyze(self.root,directory,self.root/'missing-audit')
                self.assertEqual(result['effective_orientation_categories'],{'incomplete_image_evidence':1})
