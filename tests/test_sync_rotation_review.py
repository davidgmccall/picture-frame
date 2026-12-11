"""Read-only conflict analysis, including validation of original evidence."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_reconcile as r, sync_rotation_review as a


def conflict(*options):
    return {'path':'all/private.jpg','field':'rotation','options':[{'value':v,'sources':s} for v,s in options]}


class RotationReviewTests(unittest.TestCase):
    def test_equivalent_signed_angles(self):
        c=conflict(([-90,0],['host:raspad']),([270,0],['host:raspad5','host:framepi5']))
        result=a.classify(c); self.assertEqual(result['category'],'equivalent_signed_angles'); self.assertEqual(result['proposed'],[270,0]); self.assertIsNone(result['selected'])

    def test_null_zero_not_equivalent_to_explicit_zero(self):
        c=conflict(([0,None],['host:raspad','host:raspad5']),([0,0],['host:framepi5']))
        result=a.classify(c); self.assertEqual(result['category'],'unique_explicit_orientation_candidate'); self.assertEqual(result['proposed'],[0,0])

    def test_multiple_explicit_values_with_null_require_review(self):
        c=conflict(([0,None],['host:raspad']),([0,0],['host:raspad5']),([90,0],['host:framepi5']))
        self.assertEqual(a.classify(c)['category'],'multiple_explicit_orientations'); self.assertIsNone(a.classify(c)['proposed'])

    def test_majority_requires_three_hosts(self):
        c=conflict(([90,0],['host:raspad','host:raspad5']),([0,0],['host:framepi5']))
        self.assertEqual(a.classify(c)['category'],'three_host_majority'); self.assertEqual(a.classify(c)['proposed'],[90,0])
        c['options'][1]['sources']=['import:clevo.frame.import.db']; self.assertIsNone(a.classify(c)['proposed'])

    def test_import_does_not_count_as_host_vote(self):
        c=conflict(([90,0],['host:raspad','import:clevo.frame.import.db']),([0,0],['host:raspad5']))
        self.assertEqual(a.classify(c)['category'],'pending_import_disagrees_or_no_majority'); self.assertIsNone(a.classify(c)['proposed'])

    def test_pending_import_disagreement_blocks_majority(self):
        c=conflict(([90,0],['host:raspad','host:raspad5']),([0,0],['host:framepi5','import:clevo.frame.import.db']))
        self.assertIsNone(a.classify(c)['proposed'])

    def test_pending_import_agreement_allows_majority_proposal(self):
        c=conflict(([90,0],['host:raspad','host:raspad5','import:clevo.frame.import.db']),([0,0],['host:framepi5']))
        self.assertEqual(a.classify(c)['proposed'],[90,0])

    def test_three_distinct_and_missing_host(self):
        c=conflict(([90,0],['host:raspad']),([0,0],['host:raspad5']),([180,0],['host:framepi5']))
        self.assertEqual(a.classify(c)['category'],'three_host_disagreement'); self.assertIsNone(a.classify(c)['proposed'])
        c['options'].pop(); self.assertEqual(a.classify(c)['category'],'incomplete_host_evidence')

    def test_pending_import_blocks_explicit_candidate(self):
        c=conflict(([0,None],['host:raspad','host:raspad5','import:clevo.frame.import.db']),([90,0],['host:framepi5']))
        result=a.classify(c); self.assertIsNone(result['proposed']); self.assertEqual(result['category'],'pending_import_disagrees_or_no_majority')

    def test_mirror_is_atomic(self):
        c=conflict(([90,1],['host:raspad','host:raspad5']),([90,0],['host:framepi5']))
        self.assertEqual(a.classify(c)['proposed'],[90,1])

    def fixture(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); root=Path(tmp.name)
        reports={h:dict(format=1,host=h,catalog='.frame.dropbox.db',local_sha256='a'*64,local_rows={'all/private.jpg':{'rotation':[0,None],'show':True,'keep_text':False}},imports={}) for h in r.HOSTS}
        reports['framepi5']['local_rows']['all/private.jpg']['rotation']=[90,0]
        reports['framepi5']['local_rows']['all/private.jpg']['show']=False
        with patch.object(r,'fetch',side_effect=lambda h,p:json.dumps(reports[h]).encode()):r.reconcile(root/'review',r.DEFAULTS)
        return root

    def test_original_review_unchanged_and_private_proposals(self):
        root=self.fixture(); source=root/'review'; before={p.name:p.read_bytes() for p in source.iterdir()}
        result=a.analyze(source,root/'analysis'); self.assertEqual(result['conflicts'],2); self.assertEqual(result['proposed'],1); self.assertEqual(result['approved'],0)
        self.assertNotIn('private.jpg',json.dumps(result)); self.assertEqual((root/'analysis').stat().st_mode & 0o777,0o700)
        self.assertEqual(before,{p.name:p.read_bytes() for p in source.iterdir()})
        decisions=json.loads((root/'analysis'/'rotation-proposals.json').read_text())['decisions']; self.assertTrue(all(d['selected'] is None for d in decisions)); self.assertEqual(decisions[1]['category'],'nonrotation_requires_review')
        with self.assertRaises(FileExistsError):a.analyze(source,root/'analysis')

    def test_inventory_tamper_rejected(self):
        root=self.fixture(); f=root/'review'/'raspad.json'; f.write_bytes(f.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'checksum'):a.analyze(root/'review',root/'analysis')
        self.assertFalse((root/'analysis').exists())

    def test_review_tamper_rejected(self):
        root=self.fixture(); f=root/'review'/'review.json'; d=json.loads(f.read_text()); d['conflicts']=[]; f.write_text(json.dumps(d))
        with self.assertRaisesRegex(ValueError,'differs'):a.analyze(root/'review',root/'analysis')

    def test_summary_tamper_rejected(self):
        root=self.fixture(); f=root/'review'/'summary.json'; d=json.loads(f.read_text()); d['conflicts']=0; f.write_text(json.dumps(d))
        with self.assertRaisesRegex(ValueError,'summary'):a.analyze(root/'review',root/'analysis')

    def test_nonvoting_source_does_not_influence_majority(self):
        c = conflict(([90,0], ['host:raspad','host:raspad5','unknown:source']),
                     ([0,0], ['host:framepi5']))
        result = a.classify(c)
        self.assertEqual(result['category'], 'three_host_majority')
        self.assertEqual(result['proposed'], [90,0])
        self.assertEqual(result['host_votes'], 3)
        self.assertIsNone(result['selected'])

    def test_incomplete_preliminary_review_rejected(self):
        source = self.fixture() / 'review'
        summary = source / 'summary.json'
        original = json.loads(summary.read_text())
        for changes in ({'format': 2}, {'preliminary': False}, {'production_modified': True}):
            with self.subTest(changes=changes):
                summary.write_text(json.dumps(dict(original, **changes)))
                with self.assertRaisesRegex(ValueError, 'completed preliminary review'):
                    a.load_review(source)

    def test_import_disagreement_with_matching_inventory_checksum_rejected(self):
        source = self.fixture() / 'review'
        inventory = source / 'raspad5.json'
        report = json.loads(inventory.read_text())
        report['imports']['example.import.db'] = {
            'sha256': 'b' * 64, 'rows': report['local_rows']}
        data = json.dumps(report).encode()
        inventory.write_bytes(data)
        summary = source / 'summary.json'
        info = json.loads(summary.read_text())
        info['inventory_sha256']['raspad5'] = r.digest(data)
        summary.write_text(json.dumps(info))
        output = source.parent / 'analysis'
        with self.assertRaisesRegex(ValueError, 'Legacy import evidence mismatch'):
            a.analyze(source, output)
        self.assertFalse(output.exists())

    def test_missing_paths_counted_by_host_without_approval(self):
        root = self.fixture()
        reports = {h: json.loads((root/'review'/(h+'.json')).read_text()) for h in r.HOSTS}
        reports['raspad']['local_rows'].clear()
        reports['framepi5']['local_rows'].clear()
        with patch.object(r, 'fetch', side_effect=lambda h,p: json.dumps(reports[h]).encode()):
            r.reconcile(root/'missing-review', r.DEFAULTS)
        result = a.analyze(root/'missing-review', root/'analysis')
        self.assertEqual(result['missing_paths'], 1)
        self.assertEqual(result['missing_by_host'], {'raspad': 1, 'framepi5': 1})
        self.assertEqual(result['approved'], 0)
        self.assertFalse(result['production_modified'])
