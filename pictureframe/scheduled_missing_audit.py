"""Scheduled advisory audit. Never modifies catalog or photos."""
import json
import os
from pathlib import Path
import stat
import tempfile
from collections import Counter
try:
    from . import missing_file_audit as audit
except ImportError:
    import missing_file_audit as audit


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError(f'Unsafe audit directory: {path}')


def publish(folder, report):
    target = folder / 'latest.json'
    if os.path.lexists(target):
        s = target.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1 or s.st_mode & 0o077:
            raise ValueError('Unsafe existing audit report')
    fd, tmp = tempfile.mkstemp(prefix='.report-', dir=folder)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(report, f, ensure_ascii=True, indent=2)
            f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, target)
        d = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(d)
        finally: os.close(d)
    finally:
        Path(tmp).unlink(missing_ok=True)


def run(root, dropbox, db, folder, *, inventory_observer=None):
    private_dir(folder)
    started = audit.utc_now()
    identity = audit.directory_identity(root), audit.directory_identity(dropbox)
    rows, sync = audit.catalog_snapshot(db)
    if not rows:
        raise ValueError('Empty catalog; audit deferred')
    counts = Counter(audit.probe(root, path) for _, path, _ in rows)
    remote_counts = None
    exceptions = []
    if set(counts) != {'present'}:
        with tempfile.TemporaryDirectory(prefix='.inventory-', dir=folder) as tmp:
            inventories = {ns: audit.fetch_inventory(ns, Path(tmp)/name) for ns, name in
                           ((audit.PICTURES, 'pictures.json'), (audit.CAMERA, 'camera.json'))}
            # Re-read catalog after remote listing, so changes during fetch do not
            # make an earlier row snapshot look authoritative.
            rows, sync = audit.catalog_snapshot(db)
            if not rows:
                raise ValueError('Empty catalog after inventory')
            counts, exceptions = audit.classify(root, dropbox, rows, inventories)
            remote_counts = {ns: len(inv) for ns, inv in inventories.items()}
            if inventory_observer is not None:
                inventory_observer(inventories)
    if identity != (audit.directory_identity(root), audit.directory_identity(dropbox)):
        raise ValueError('Storage root changed during audit')
    report = dict(version=1, started=started, finished=audit.utc_now(), catalog=str(db),
                  catalog_count=len(rows), counts=dict(counts), exceptions=exceptions,
                  remote_counts=remote_counts, sync_history=sync, deletion_authorized=False)
    publish(folder, report)
    print('Missing catalog audit:', json.dumps({k:v for k,v in report.items() if k != 'exceptions'}, sort_keys=True), flush=True)
    print('Missing catalog audit report:', folder/'latest.json', flush=True)
    return report


if __name__ == '__main__':
    os.umask(0o077)
    home = Path.home()
    base = Path(os.environ.get('XDG_STATE_HOME') or home/'.local/state')/'picture-frame/detection-runtime'
    run(home/'Pictures', home/'Dropbox', home/'Pictures/.frame.dropbox.db', base/'cron/missing-audit-v1')
