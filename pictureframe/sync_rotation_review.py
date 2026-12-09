"""Read-only proposals for legacy rotation disagreements; never approve or apply."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from pictureframe import sync_migration as migration, sync_reconcile as reconcile


def orientation(value):
    """Keep EXIF-dependent NULL distinct from explicit raw-pixel orientation."""
    return value[0] % 360, value[1]


def classify(conflict):
    groups = defaultdict(list)
    votes = {}
    imports = set()
    for option in conflict['options']:
        value = option['value']
        key = orientation(value)
        groups[key].append(value)
        for source in option['sources']:
            if source.startswith('host:'):
                votes[source[5:]] = key
            elif source.startswith('import:'):
                imports.add(key)
    counts = Counter(votes.values())
    winner = next((key for key, count in counts.items() if count >= 2), None) if len(votes) == 3 else None
    explicit = {key for key in groups if key[1] is not None}
    candidate = None
    if len(groups) == 1:
        category = 'equivalent_signed_angles'
        candidate = next(iter(groups))
    elif len(imports) > 1 or (imports and (winner is None or imports != {winner})):
        category = 'pending_import_disagrees_or_no_majority'
    elif len(explicit) == 1 and len(explicit) < len(groups):
        category = 'unique_explicit_orientation_candidate'
        candidate = next(iter(explicit))
    elif len(explicit) > 1 and len(explicit) < len(groups):
        category = 'multiple_explicit_orientations'
    elif winner is not None:
        category = 'three_host_majority'
        candidate = winner
    elif len(votes) < 3:
        category = 'incomplete_host_evidence'
    else:
        category = 'three_host_disagreement'
    if candidate is not None and imports and imports != {candidate}:
        category = 'pending_import_disagrees_or_no_majority'
        candidate = None
    # Pick an observed representation, not an invented value. Prefer nonnegative.
    proposed = (min(groups[candidate], key=lambda v: (v[0] < 0, abs(v[0])))
                if candidate is not None else None)
    return dict(conflict, category=category, proposed=proposed, selected=None,
                host_votes=len(votes), import_disagreement=bool(imports and len(groups)>1 and (winner is None or imports != {winner})))


def load_review(directory):
    directory = Path(directory).resolve(strict=True)
    migration.local(directory)
    summary = json.loads((directory/'summary.json').read_bytes())
    if summary.get('format') != 1 or summary.get('preliminary') is not True or summary.get('production_modified') is not False:
        raise ValueError('Expected a completed preliminary review')
    reports, hashes = [], {}
    for host in reconcile.HOSTS:
        data = (directory/(host+'.json')).read_bytes()
        hashes[host] = reconcile.digest(data)
        reports.append(reconcile.decode(data, host))
    if hashes != summary['inventory_sha256']:
        raise ValueError('Inventory checksum mismatch')
    reference = reports[0]['imports']
    for report in reports[1:]:
        if {k:(v['sha256'],v['rows']) for k,v in report['imports'].items()} != {k:(v['sha256'],v['rows']) for k,v in reference.items()}:
            raise ValueError('Legacy import evidence mismatch')
    review = migration.review(reports, migrating=reconcile.HOSTS, replacements=reconcile.REPLACEMENT)
    data = (directory/'review.json').read_bytes()
    if json.loads(data) != review:
        raise ValueError('Review differs from preserved inventories')
    if summary['conflicts'] != len(review['conflicts']) or summary['conflicts_by_field'] != dict(Counter(c['field'] for c in review['conflicts'])) or summary['legacy_import_sha256'] != review['imports'] or summary['catalogs'] != review['catalogs']:
        raise ValueError('Review summary mismatch')
    return review, reconcile.digest(data), hashes


def analyze(directory, output):
    review, review_hash, hashes = load_review(directory)
    output = Path(output)
    migration.local(output.parent)
    # New directory only; previous proposals and decisions are never overwritten.
    output.mkdir(mode=0o700, exist_ok=False)
    proposals = []
    counts, patterns, by_value, missing = Counter(), Counter(), Counter(), Counter()
    for conflict in review['conflicts']:
        if conflict['field'] == 'rotation':
            item = classify(conflict)
            for option in conflict['options']:
                by_value[json.dumps(option['value'],separators=(',',':'))] += 1
            pattern = sorted((sum(s.startswith('host:') for s in opt['sources']) for opt in conflict['options']),reverse=True)
            patterns['+'.join(map(str,pattern))] += 1
        else:
            item = dict(conflict,category='nonrotation_requires_review',proposed=None,selected=None)
        counts[item['category']] += 1
        proposals.append(item)
    for hosts in review['missing'].values():
        missing.update(hosts)
    result = {'format':1,'preliminary':True,'production_modified':False,'review_sha256':review_hash,
              'inventory_sha256':hashes,'conflicts':len(proposals),'categories':dict(counts),
              'rotation_value_occurrences':dict(by_value),'raw_host_vote_patterns':dict(patterns),
              'proposed':sum(p['proposed'] is not None for p in proposals),
              'requires_manual_choice':sum(p['proposed'] is None for p in proposals),
              'approved':0,'missing_paths':len(review['missing']),'missing_by_host':dict(missing),
              'keep_text_union':sum(v.get('keep_text') is True for v in review['uncontested'].values()),
              'legacy_import_sha256':review['imports'],'replacement_hosts':review['replacements']}
    reconcile.write_json(output/'rotation-proposals.json',{'format':1,'review_sha256':review_hash,'inventory_sha256':hashes,'decisions':proposals})
    reconcile.write_json(output/'summary.json',result)
    return result
