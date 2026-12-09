"""Read-only legacy migration inventory; no activation or live metadata writes."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import time

from pictureframe import sync_registry, sync_worker


def local(path):
    if sync_worker.filesystem_type(path) not in sync_worker._LOCAL_FILESYSTEMS:
        raise ValueError('Local filesystem required')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def sidecars(path):
    if any(os.path.lexists(str(path) + suffix) for suffix in ('-wal','-shm','-journal')):
        raise ValueError('Unexpected transfer sidecar: ' + path.name)


def validate_file(path):
    with path.open('rb') as stream:
        header = stream.read(100)
    if len(header) != 100 or header[:16] != b'SQLite format 3\x00' or header[18:20] != b'\x01\x01':
        raise ValueError('Not a standalone DELETE database: ' + path.name)


def open_read(path):
    local(path)
    return sqlite3.connect(path.resolve(strict=True).as_uri() + '?mode=ro', uri=True, timeout=.25)


def snapshot_live(source, target):
    local(source)
    local(target.parent)
    deadline = time.monotonic() + 15
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError('Local backup deadline exceeded')
    with closing(open_read(source)) as original, closing(sqlite3.connect(target)) as copy:
        original.backup(copy, pages=256, sleep=.025, progress=progress)
        if copy.execute('PRAGMA journal_mode=DELETE').fetchone()[0] != 'delete':
            raise ValueError('Snapshot normalization failed')
    validate_file(target)


def snapshot_transfer(source, target):
    """Copy completed transfer bytes; never open a remote SQLite connection."""
    local(target.parent)
    if not stat.S_ISREG(source.lstat().st_mode):
        raise ValueError('Nonregular transfer: ' + source.name)
    sidecars(source)
    before = source.stat()
    shutil.copyfile(source, target)
    digest = sha(target)
    if sha(source) != digest:
        raise ValueError('Transfer content changed: ' + source.name)
    after = source.stat()
    sidecars(source)
    if (before.st_size,before.st_mtime_ns,before.st_ino) != (after.st_size,after.st_mtime_ns,after.st_ino):
        raise ValueError('Transfer changed: ' + source.name)
    validate_file(target)
    return digest


def canonical_path(path):
    if not isinstance(path,str) or not path or '\x00' in path or any(x in ('','.','..') for x in path.split('/')):
        raise ValueError('Invalid legacy photo path')
    if path.startswith('Camera Uploads/'):
        return 'CameraUploads/' + path.removeprefix('Camera Uploads/')
    return path


def metadata(path):
    """Extract only fields relevant to migration from a validated local copy."""
    validate_file(path)
    with closing(open_read(path)) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Integrity check failed: ' + path.name)
        objects = dict(conn.execute('SELECT name,type FROM sqlite_master'))
        if any(name.lower().startswith('sync_') for name in objects):
            raise ValueError('Already contains synchronization history: ' + path.name)
        if objects.get('pictures') != 'table':
            raise ValueError('Missing pictures table: ' + path.name)
        columns = {r[1] for r in conn.execute('PRAGMA table_info(pictures)')}
        if not {'path','rotation','show'} <= columns:
            raise ValueError('Missing legacy metadata columns')
        mirror = 'rotation_mirror' if 'rotation_mirror' in columns else 'NULL'
        result = {}
        for original, rotation, mirrored, show in conn.execute(f'SELECT path,rotation,{mirror},show FROM pictures'):
            key = canonical_path(original)
            if key in result:
                raise ValueError('Ambiguous alias or duplicate path: ' + key)
            if type(rotation) is not int or rotation not in (-270,-180,-90,0,90,180,270) or type(show) is not int or show not in (0,1) or (mirrored is not None and (type(mirrored) is not int or mirrored not in (0,1))):
                raise ValueError('Unsupported legacy metadata: ' + key)
            result[key] = {'rotation':[rotation,mirrored], 'show':bool(show), 'keep_text':False}
        if 'text_keeps' in objects:
            if objects['text_keeps'] != 'table':
                raise ValueError('Invalid text_keeps object')
            for original, in conn.execute('SELECT path FROM text_keeps'):
                key = canonical_path(original)
                result.setdefault(key, {})['keep_text'] = True
        return result


def import_names(directory):
    return sorted(p.name for p in directory.iterdir() if p.name.endswith('.import.db'))


def collect(catalog, transfer, output, hostname):
    """Preserve snapshots and an inventory in a new private local directory.

    Caller must quiesce legacy publishers for a final cutover inventory. This
    capture is preliminary, not proof that Dropbox caches are current.
    """
    sync_registry._host(hostname)
    catalog, transfer, output = map(Path,(catalog,transfer,output))
    catalog = catalog.resolve(strict=True)
    sync_registry._catalog(catalog.name)
    local(catalog)
    local(output.parent)
    if sync_worker.filesystem_type(transfer) != 'fuse.rclone':
        raise ValueError('Legacy transfer directory must be on rclone')
    output.mkdir(mode=0o700, exist_ok=False)
    try:
        target = output/'local.db'
        snapshot_live(catalog,target)
        local_rows = metadata(target)
        names = import_names(transfer)
        imports = {}
        for i,name in enumerate(names):
            target = output/f'import-{i:06d}.db'
            digest = snapshot_transfer(transfer/name,target)
            imports[name] = {'sha256':digest,'file':target.name,'rows':metadata(target)}
        if import_names(transfer) != names:
            raise ValueError('Transfer directory changed during capture')
        for name, item in imports.items():
            sidecars(transfer/name)
            if sha(transfer/name) != item['sha256']:
                raise ValueError('Transfer changed during inventory: ' + name)
        report = {'format':1,'host':hostname,'catalog':catalog.name,'local_sha256':sha(output/'local.db'),
                  'local_rows':local_rows,'imports':imports}
        with (output/'inventory.json').open('x',encoding='utf-8') as stream:
            json.dump(report,stream,sort_keys=True,ensure_ascii=True)
        return report
    except BaseException:
        # Retain copies for diagnosis; no completed inventory marker on failure.
        (output/'inventory.json').unlink(missing_ok=True)
        raise


def review(reports, *, migrating, replacements):
    """Compare explicitly supplied inventories; never infer order from mtimes.

    A missing keep flag is not a removal event (legacy supports only additions).
    Rotation and visibility conflicts require a human decision. Pending imports
    addressed to replacement hosts are included, not silently discarded.
    """
    expected = set(migrating)
    if not expected or expected & set(replacements):
        raise ValueError('Invalid migration roster')
    hosts = {r['host']:r for r in reports}
    if len(hosts)!=len(reports) or set(hosts)!=expected or any(r['format']!=1 for r in reports):
        raise ValueError('Missing, duplicate or unexpected host inventory')
    reference = {n:i['sha256'] for n,i in reports[0]['imports'].items()}
    if any({n:i['sha256'] for n,i in r['imports'].items()}!=reference for r in reports):
        raise ValueError('Legacy import inventories differ; refresh after quiescence')
    candidates = [(f'host:{h}',r['local_rows']) for h,r in sorted(hosts.items())]
    candidates += [(f'import:{n}',i['rows']) for n,i in sorted(reports[0]['imports'].items())]
    all_paths = sorted({p for _,rows in candidates for p in rows})
    decisions, conflicts, missing = {}, [], {}
    for path in all_paths:
        absent = sorted(h for h,r in hosts.items() if 'rotation' not in r['local_rows'].get(path,{}))
        if absent:
            missing[path] = absent
        values = {}
        for field in ('rotation','show','keep_text'):
            options = {}
            for source,rows in candidates:
                if field in rows.get(path,{}):
                    val = rows[path][field]
                    options.setdefault(json.dumps(val,sort_keys=True),[]).append(source)
            if field == 'keep_text':
                if 'true' in options:
                    values[field] = True
            elif len(options)==1:
                values[field] = json.loads(next(iter(options)))
            elif len(options)>1:
                conflicts.append({'path':path,'field':field,'options':[{ 'value':json.loads(v),'sources':s} for v,s in sorted(options.items())]})
        if values:
            decisions[path]=values
    return {'format':1,'migrating':sorted(expected),'replacements':sorted(replacements),
            'catalogs':{h:r['catalog'] for h,r in sorted(hosts.items())},'imports':reference,
            'uncontested':decisions,'conflicts':conflicts,'missing':missing}
