"""DETECT-5c.6a.3a: read-only local/Dropbox missing catalog evidence.

Absence is an observation, never permission to delete. No scanner or DB writes.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess

PICTURES = 'Pictures'
CAMERA = 'Camera Uploads'
MAPPINGS = {name: (PICTURES, name) for name in ('all', 'linux', 'mac', 'pi')}
MAPPINGS.update({name: (CAMERA, '') for name in ('CameraUploads', CAMERA)})
REMOTE_ROOTS = (PICTURES, CAMERA)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def parts(path):
    if not isinstance(path, str) or not path or '\x00' in path or '\\' in path:
        raise ValueError('Invalid path')
    result = path.split('/')
    if any(part in ('', '.', '..') for part in result):
        raise ValueError('Invalid path')
    return result


def parse_inventory(data):
    """Reject partial/malformed listings and case-insensitive collisions."""
    if not isinstance(data, list):
        raise ValueError('Inventory is not a list')
    result = {}
    for item in data:
        if not isinstance(item, dict) or item.get('IsDir') is not False:
            raise ValueError('Expected file-only inventory')
        path, size = item.get('Path'), item.get('Size')
        parts(path)
        if type(size) is not int or size < 0:
            raise ValueError('Invalid inventory size')
        key = path.casefold()
        if key in result:
            raise ValueError('Ambiguous case-insensitive inventory path: ' + path)
        result[key] = (path, size)
    return result


def directory_identity(path):
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError('Not a directory: ' + str(path))
    return info.st_dev, info.st_ino


def anchor_mapping(root, dropbox, name):
    """An explicit top-level link must point to the expected local Dropbox tree."""
    namespace, prefix = MAPPINGS[name]
    expected = dropbox / namespace / prefix
    anchor = root / name
    try:
        if not anchor.is_symlink() or anchor.resolve(strict=True) != expected.resolve(strict=True):
            return None
        return directory_identity(anchor)
    except (OSError, ValueError, RuntimeError):
        return None


def probe(root, path):
    """Reject nested symlinks and nonregular paths; distinguish I/O failure."""
    try:
        names = parts(path)
    except ValueError:
        return 'invalid_path'
    current = root
    try:
        for index, name in enumerate(names):
            current = current / name
            try:
                info = current.lstat()
            except FileNotFoundError:
                return 'missing'
            last = index == len(names) - 1
            if stat.S_ISLNK(info.st_mode):
                if index or last:
                    return 'unsafe_link'
                # A broken top-level directory link is unavailable, not absent.
                try:
                    info = current.stat()
                except OSError:
                    return 'unavailable'
            if last:
                return 'present' if stat.S_ISREG(info.st_mode) else 'nonregular'
            if not stat.S_ISDIR(info.st_mode):
                return 'unavailable'
    except (OSError, RuntimeError):
        return 'unavailable'
    raise AssertionError('unreachable')


def catalog_snapshot(db):
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri() + '?mode=ro',
                                 uri=True, timeout=15)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('Catalog integrity check failed')
        sync = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE lower(name) GLOB 'sync_*' LIMIT 1").fetchone())
        rows = conn.execute('SELECT id, path, show FROM pictures ORDER BY id').fetchall()
        conn.rollback()
    return rows, sync


def classify(root, dropbox, rows, inventories):
    if set(inventories) != set(REMOTE_ROOTS) or not inventories[PICTURES]:
        raise ValueError('Incomplete remote inventory')
    initial_root = directory_identity(root)
    initial_dropbox = directory_identity(dropbox)
    anchors = {name: anchor_mapping(root, dropbox, name) for name in MAPPINGS}
    basenames = defaultdict(list)
    for namespace, inventory in inventories.items():
        for path, size in inventory.values():
            basenames[path.rsplit('/', 1)[-1].casefold()].append(
                {'namespace': namespace, 'path': path, 'size': size})
    counts = Counter()
    exceptions = []
    for row_id, path, show in rows:
        state = probe(root, path)
        if state == 'present':
            counts[state] += 1
            continue
        record = {'id': row_id, 'path': path, 'show': show, 'local_state': state}
        if state == 'missing':
            name, *rest = parts(path)
            if name not in MAPPINGS or not rest:
                state = 'unmapped_missing'
            elif anchors[name] is None:
                state = 'mapping_unavailable'
            else:
                namespace, prefix = MAPPINGS[name]
                remote_path = '/'.join(([prefix] if prefix else []) + rest)
                record.update(namespace=namespace, remote_path=remote_path)
                match = inventories[namespace].get(remote_path.casefold())
                if match is not None:
                    record.update(remote_match=match[0], remote_size=match[1])
                    state = 'remote_present' if match[0] == remote_path else 'remote_case_variant'
                else:
                    matches = basenames[rest[-1].casefold()]
                    if matches:
                        record['basename_candidates'] = matches[:20]
                        record['basename_candidate_count'] = len(matches)
                        state = 'possible_move_or_duplicate'
                    else:
                        state = 'remote_absent_candidate'
        record['classification'] = state
        counts[state] += 1
        exceptions.append(record)
    if (directory_identity(root) != initial_root or directory_identity(dropbox) != initial_dropbox
            or any(anchor_mapping(root, dropbox, name) != identity for name, identity in anchors.items())):
        raise ValueError('Storage mapping changed during audit')
    return dict(sorted(counts.items())), exceptions


def fetch_inventory(namespace, output):
    # Fixed commands; no paths or shell syntax supplied by the catalog.
    command = {'Pictures': 'rclone lsjson "Dropbox:Pictures" --recursive --files-only',
               'Camera Uploads': 'rclone lsjson "Dropbox:Camera Uploads" --recursive --files-only'}[namespace]
    result = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15',
                             'dgmpi@framepi5', command], check=True, timeout=180,
                            stdout=subprocess.PIPE)
    parsed = parse_inventory(json.loads(result.stdout))
    output.write_bytes(result.stdout)
    return parsed


def run_audit(root, dropbox, db, output):
    started = utc_now()
    rows, sync = catalog_snapshot(db)
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    inventories = {namespace: fetch_inventory(namespace, output / filename)
                   for namespace, filename in ((PICTURES, 'pictures.json'), (CAMERA, 'camera-uploads.json'))}
    counts, exceptions = classify(root, dropbox, rows, inventories)
    report = {'version': 1, 'started': started, 'finished': utc_now(),
              'catalog': str(db), 'catalog_count': len(rows), 'sync_history': sync,
              'remote_counts': {k: len(v) for k, v in inventories.items()},
              'counts': counts, 'exceptions': exceptions, 'deletion_authorized': False}
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=True, indent=2) + '\n')
    for record in exceptions:
        print('CLASSIFICATION:', json.dumps(record, ensure_ascii=True, sort_keys=True))
    print('SUMMARY:', json.dumps({k: v for k, v in report.items() if k != 'exceptions'}, sort_keys=True))
    print('REPORT:', output / 'report.json')
    print('PASS: read-only classification; no catalog removals authorized')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    home = Path.home()
    os.umask(0o077)
    run_audit(home / 'Pictures', home / 'Dropbox', home / 'Pictures/.frame.dropbox.db', args.output)


if __name__ == '__main__':
    main()
