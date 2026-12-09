"""Build a hash-bound, non-executable legacy baseline; no live modifications."""
from collections import Counter
import json
from pathlib import Path
import tempfile

from pictureframe import sync_migration as m, sync_reconcile as r
from pictureframe import sync_rotation_review as rr, sync_orientation_audit as a


def load_evidence(review_dir, audit_dir, *, expected_review, expected_evidence):
    review, digest, hashes = rr.load_review(review_dir)
    if digest != expected_review or set(expected_evidence) != set(r.HOSTS):
        raise ValueError('Unapproved review or evidence roster')
    audit_dir = Path(audit_dir).resolve(strict=True)
    m.local(audit_dir)
    summary = json.loads((audit_dir/'summary.json').read_bytes())
    paths = {c['path'] for c in review['conflicts'] if c['field']=='rotation'} | set(review['missing'])
    evidence, reports = {}, {}
    for host in r.HOSTS:
        data = (audit_dir/(host+'-evidence.json')).read_bytes()
        if r.digest(data) != expected_evidence[host]:
            raise ValueError('Unapproved photo evidence')
        e = json.loads(data)
        report = r.decode((Path(review_dir)/(host+'.json')).read_bytes(),host)
        if (e['host'] != host or e['inventory_sha256'] != hashes[host]
            or e['snapshot_sha256'] != report['local_sha256'] or set(e['photos']) != paths):
            raise ValueError('Evidence does not match inventory')
        for im in e['photos'].values():
            if im['status']=='ok' and (not r.valid_digest(im['sha256']) or im['tag_state'] not in ('valid','absent','invalid') or (im['tag_state']=='valid' and (type(im['exif']) is not int or im['exif'] not in a.EXIF))):
                raise ValueError('Invalid image evidence')
        evidence[host], reports[host] = e, report
    calculated, details, missing = a.summarize(review,evidence)
    calculated.update(format=1,review_sha256=digest,inventory_sha256=hashes,evidence_sha256=expected_evidence)
    if summary != calculated or json.loads((audit_dir/'orientation-details.json').read_bytes()) != json.loads(json.dumps(details)) or json.loads((audit_dir/'missing-details.json').read_bytes()) != missing:
        raise ValueError('Audit files differ from recomputed evidence')
    return review, reports, evidence, hashes, details


def choose(conflict, evidence):
    """Preserve an observed raspad override only with complete equivalent evidence.

    Pending legacy imports are evidence, not votes; any contradictory effective
    transform prevents this automatic choice. Never invent a manual rotation.
    """
    if conflict['field'] != 'rotation':
        raise ValueError('Nonrotation conflict requires separate decision')
    path = conflict['path']
    votes = {s[5:]:o['value'] for o in conflict['options'] for s in o['sources'] if s.startswith('host:')}
    if set(votes) != set(r.HOSTS):
        raise ValueError('Incomplete host orientation evidence')
    images = [evidence[h]['photos'][path] for h in r.HOSTS]
    if any(im['status']!='ok' or im['tag_state']!='valid' for im in images) or len({im['sha256'] for im in images})!=1 or len({im['exif'] for im in images})!=1:
        raise ValueError('Photo evidence differs or is incomplete')
    tag = images[0]['exif']
    selected = votes['raspad']
    if selected == [0,None] or any(a.effective(o['value'],tag)!=a.EXIF[tag] for o in conflict['options']):
        raise ValueError('No safe explicit EXIF-equivalent raspad decision')
    return list(selected)


def build(review_dir,audit_dir,output,*,expected_review,expected_evidence):
    review,reports,evidence,hashes,details = load_evidence(review_dir,audit_dir,expected_review=expected_review,expected_evidence=expected_evidence)
    baseline = {p:dict(v) for p,v in review['uncontested'].items()}
    decisions = []
    for c in review['conflicts']:
        value = choose(c,evidence)
        baseline.setdefault(c['path'],{})[c['field']] = value
        decisions.append(dict(c,selected=value,reason='verified_equivalent_raspad_override'))
    changes, deferred, counts = {}, {}, {}
    for h, report in reports.items():
        edits, absent = {}, {}
        rows = report['local_rows']
        for path, fields in baseline.items():
            old = rows.get(path,{})
            if 'rotation' not in old:
                absent[path] = fields
                continue
            delta = {f:v for f,v in fields.items() if old.get(f)!=v}
            if delta:
                edits[path] = {'expected':old,'desired':delta}
        changes[h], deferred[h] = edits, absent
        counts[h] = {'changed_paths':len(edits),'fields':dict(Counter(f for item in edits.values() for f in item['desired'])),'deferred_paths':len(absent)}
    plan = {'format':1,'production_modified':False,'executable':False,'review_sha256':expected_review,'evidence_sha256':expected_evidence,'inventory_sha256':hashes,'catalogs':review['catalogs'],'replacement_hosts':review['replacements'],'legacy_import_sha256':review['imports'],'baseline':baseline,'decisions':decisions,'changes':changes,'deferred':deferred}
    output = Path(output)
    m.local(output.parent)
    output.mkdir(mode=0o700,exist_ok=False)
    r.write_json(output/'plan.json',plan)
    result = {'format':1,'plan_sha256':m.sha(output/'plan.json'),'review_sha256':expected_review,'evidence_sha256':expected_evidence,'inventory_sha256':hashes,'baseline_paths':len(baseline),'selected_rotation_decisions':len(decisions),'changes_by_host':counts,'replacement_hosts':review['replacements'],'legacy_import_sha256':review['imports'],'production_modified':False,'executable':False,'requires_fresh_quiescent_validation':True}
    r.write_json(output/'summary.json',result)
    return result


def check_catalog(catalog, inventory_file, *, host, expected_inventory):
    """Read-only stale-plan guard. Compare a fresh local SQLite snapshot.

    A successful check is not a lock or authorization to write. A future
    migration must repeat validation inside its actual write transaction.
    """
    data = Path(inventory_file).read_bytes()
    if r.digest(data)!=expected_inventory:
        raise ValueError('Inventory digest differs')
    report = r.decode(data,host)
    catalog = Path(catalog).resolve(strict=True)
    if catalog.name != report['catalog']:
        raise ValueError('Catalog identity differs')
    m.local(catalog)
    with tempfile.TemporaryDirectory(prefix='picture-frame-migration-') as temp:
        snapshot = Path(temp)/'snapshot.db'
        m.snapshot_live(catalog,snapshot)
        current = m.metadata(snapshot)
    if current != report['local_rows']:
        raise ValueError('Catalog metadata changed; refresh reconciliation')
    return len(current)
