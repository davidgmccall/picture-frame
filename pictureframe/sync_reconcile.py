"""Private preliminary reconciliation; never modify a live catalog."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess

from pictureframe import sync_migration as migration

HOSTS = ('raspad', 'raspad5', 'framepi5')
REPLACEMENT = ('clevo',)
DEFAULTS = {
    'raspad': '/home/dgmpi/Downloads/migration-raspad-20261208-164455/inventory.json',
    'raspad5': '/home/dgmpi/Downloads/migration-raspad5-20261208-164814/inventory.json',
    'framepi5': '/home/dgmpi/Downloads/migration-framepi5-20261208-164931/inventory.json',
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def read_rows(rows):
    if not isinstance(rows, dict):
        raise ValueError('Invalid inventory rows')
    for path, row in rows.items():
        if migration.canonical_path(path) != path or not isinstance(row, dict):
            raise ValueError('Invalid inventory path or row')
        if set(row) not in ({'rotation', 'show', 'keep_text'}, {'keep_text'}):
            raise ValueError('Unexpected inventory fields')
        if type(row['keep_text']) is not bool:
            raise ValueError('Invalid keep flag')
        if 'rotation' in row:
            rotation = row['rotation']
            if (not isinstance(rotation, list) or len(rotation) != 2
                or type(rotation[0]) is not int or rotation[0] not in (-270,-180,-90,0,90,180,270)
                or (rotation[1] is not None and (type(rotation[1]) is not int or rotation[1] not in (0,1)))
                or type(row['show']) is not bool):
                raise ValueError('Invalid rotation or visibility')
        elif not row['keep_text']:
            raise ValueError('Empty keep-only row')


def decode(data, host):
    report = json.loads(data)
    if (not isinstance(report, dict) or report.get('format') != 1
        or report.get('host') != host or not valid_digest(report.get('local_sha256'))):
        raise ValueError('Invalid inventory identity or digest: ' + host)
    migration.sync_registry._catalog(report['catalog'])
    read_rows(report['local_rows'])
    for name, item in report['imports'].items():
        if (Path(name).name != name or not name.endswith('.import.db')
            or not valid_digest(item['sha256'])):
            raise ValueError('Invalid legacy import description: ' + host)
        read_rows(item['rows'])
    return report


def fetch(host, path):
    """One SSH session per remote host; stdout private, host keys unchanged."""
    if host not in HOSTS or not Path(path).is_absolute():
        raise ValueError('Invalid collection route')
    if host == socket.gethostname():
        migration.local(Path(path))
        return Path(path).read_bytes()
    quoted = shlex.quote(path)
    command = (f'set -eu; test "$(hostname)" = {shlex.quote(host)}; '
               f'sha256sum < {quoted}; cat -- {quoted}')
    args = ['ssh', '-T', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15',
            '-o', 'ServerAliveCountMax=2', f'dgmpi@{host}', command]
    print(datetime.now().astimezone().isoformat(), shlex.join(args), flush=True)
    result = subprocess.run(args, stdout=subprocess.PIPE, check=True, timeout=120)
    header, sep, data = result.stdout.partition(b'\n')
    if not sep or header != (digest(data) + '  -').encode('ascii'):
        raise ValueError('SSH inventory checksum mismatch: ' + host)
    return data


def write_json(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=True, sort_keys=True, indent=2)
        stream.write('\n')


def reconcile(output, paths):
    """Collect three preserved inventories, validate them, and prepare review only."""
    if set(paths) != set(HOSTS):
        raise ValueError('Exactly three online host inventories are required')
    output = Path(output)
    migration.local(output.parent)
    output.mkdir(mode=0o700, exist_ok=False)
    reports, hashes = [], {}
    for host in HOSTS:
        data = fetch(host, paths[host])
        report = decode(data, host)
        with (output / (host + '.json')).open('xb') as stream:
            stream.write(data)
        hashes[host] = digest(data)
        reports.append(report)
        print(f'PASS: {host}: records={len(report["local_rows"])} imports={len(report["imports"])} inventory SHA256={hashes[host]}', flush=True)
    print('Legacy import manifests by host:', flush=True)
    for report in reports:
        print(report['host'], json.dumps({name: item['sha256'] for name, item in report['imports'].items()}, sort_keys=True), flush=True)
    manifests = [{name: item['sha256'] for name, item in report['imports'].items()} for report in reports]
    if any(manifest != manifests[0] for manifest in manifests[1:]):
        print('STOP: legacy import inventories differ; refresh after quiescence.', flush=True)
        raise ValueError('Legacy import inventories differ; refresh after quiescence')
    # Same remote snapshot hash must describe the same extracted metadata.
    reference = reports[0]['imports']
    for report in reports[1:]:
        for name, item in report['imports'].items():
            if name in reference and item['sha256'] == reference[name]['sha256'] and item['rows'] != reference[name]['rows']:
                raise ValueError('Identical import checksum but inconsistent extracted rows')
    review = migration.review(reports, migrating=HOSTS, replacements=REPLACEMENT)
    write_json(output/'review.json', review)
    decision_template = {
        'format': 1, 'review_sha256': migration.sha(output/'review.json'),
        'decisions': [dict(item, selected=None) for item in review['conflicts']],
    }
    write_json(output/'decisions.json', decision_template)
    fields = dict(Counter(c['field'] for c in review['conflicts']))
    missing = dict(Counter(h for hosts in review['missing'].values() for h in hosts))
    summary = {'format':1, 'preliminary':True, 'inventory_sha256':hashes,
               'catalogs':review['catalogs'], 'legacy_import_sha256':review['imports'],
               'paths_with_uncontested_fields':len(review['uncontested']), 'conflicts':len(review['conflicts']),
               'conflicts_by_field':fields, 'missing_paths':len(review['missing']),
               'missing_by_host':missing,
               'keep_text_union':sum(row.get('keep_text') is True for row in review['uncontested'].values()),
               'replacement_hosts':list(REPLACEMENT), 'production_modified':False}
    write_json(output/'summary.json', summary)
    print(json.dumps(summary, sort_keys=True, indent=2), flush=True)
    print('PASS: preliminary review only. Private files:', output, flush=True)
    return summary
