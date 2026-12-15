"""Explicit CameraUploads move evidence. Never writes a catalog or moves files."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

from . import missing_file_audit as audit


def identity(path):
    s = path.stat()
    return [s.st_dev, s.st_ino]


def stamp(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def mapped(root, dropbox, path, source):
    names = audit.parts(path)
    allowed = ('CameraUploads', 'Camera Uploads') if source else ('all', 'CameraUploads', 'Camera Uploads')
    if len(names) < 2 or names[0] not in allowed:
        raise ValueError('Unsupported relocation path')
    anchor = audit.anchor_mapping(root, dropbox, names[0])
    if anchor is None:
        raise ValueError('Storage mapping unavailable')
    return names, list(anchor)


def digest(root, dropbox, path, source):
    names, anchor = mapped(root, dropbox, path, source)
    if audit.probe(root, path) != 'present':
        raise ValueError('File is unavailable: ' + path)
    # Resolve only the verified top-level alias; open nested components without
    # following symlinks, including the final file.
    fd = os.open(root / names[0], os.O_RDONLY | os.O_DIRECTORY)
    try:
        s = os.fstat(fd)
        if [s.st_dev, s.st_ino] != anchor:
            raise ValueError('Storage mapping changed')
        for name in names[1:-1]:
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(names[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('Not a regular file')
            value = hashlib.file_digest(stream, 'sha256').hexdigest()
            if stamp(before) != stamp(os.fstat(stream.fileno())):
                raise ValueError('File changed while hashing')
        if (mapped(root, dropbox, path, source)[1] != anchor
                or audit.probe(root, path) != 'present'
                or stamp((root/path).stat()) != stamp(before)):
            raise ValueError('File or mapping changed while hashing')
        return {'sha256': value, 'size': before.st_size, 'stamp': stamp(before)}
    finally:
        os.close(fd)


def aliases(path):
    names = audit.parts(path)
    if names[0] in ('CameraUploads', 'Camera Uploads'):
        return ['/'.join([name] + names[1:]) for name in ('CameraUploads', 'Camera Uploads')]
    return [path]


def rows(db, source, destination):
    before = identity(db)
    sources, destinations = aliases(source), aliases(destination)
    if set(sources) & set(destinations):
        raise ValueError('Source and destination are the same location')
    paths = sources + destinations
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+'?mode=ro', uri=True, timeout=15)) as con:
        con.execute('PRAGMA query_only=ON')
        con.execute('BEGIN')
        found = con.execute('SELECT id,path FROM pictures WHERE path IN (' +
                            ','.join('?' for _ in paths) + ') ORDER BY id', paths).fetchall()
        sync = bool(con.execute("SELECT 1 FROM sqlite_master WHERE lower(name) GLOB 'sync_*' LIMIT 1").fetchone())
        con.rollback()
    if before != identity(db):
        raise ValueError('Catalog replaced')
    return {'identity': before, 'source_rows': [list(r) for r in found if r[1] in sources],
            'destination_rows': [list(r) for r in found if r[1] in destinations], 'sync_history': sync}


def prepare(root, dropbox, db, source, destination):
    source_anchor = mapped(root, dropbox, source, True)[1]
    destination_anchor = mapped(root, dropbox, destination, False)[1]
    if audit.probe(root, destination) != 'missing':
        raise ValueError('Destination is not absent before move')
    catalog = rows(db, source, destination)
    if len(catalog['source_rows']) != 1 or catalog['destination_rows']:
        raise ValueError('Source identity ambiguous or destination already indexed')
    if mapped(root, dropbox, catalog['source_rows'][0][1], True)[1] != source_anchor:
        raise ValueError('Catalog alias differs from source')
    evidence = digest(root, dropbox, source, True)
    if rows(db, source, destination) != catalog or audit.probe(root, destination) != 'missing':
        raise ValueError('Catalog or destination changed during preparation')
    return {'version': 1, 'created': audit.utc_now(), 'catalog': str(db.resolve(strict=True)),
            'root': str(root.resolve(strict=True)), 'dropbox': str(dropbox.resolve(strict=True)),
            'root_identity': identity(root), 'dropbox_identity': identity(dropbox),
            'source': source, 'destination': destination, 'catalog_before': catalog,
            'source_anchor': source_anchor, 'destination_anchor': destination_anchor,
            'content': evidence, 'metadata_write_authorized': False}


def verify(root, dropbox, db, receipt):
    if (receipt.get('version') != 1 or receipt.get('metadata_write_authorized') is not False
        or receipt['catalog'] != str(db.resolve(strict=True))
        or receipt['root'] != str(root.resolve(strict=True))
        or receipt['dropbox'] != str(dropbox.resolve(strict=True))
        or receipt['root_identity'] != identity(root) or receipt['dropbox_identity'] != identity(dropbox)):
        raise ValueError('Receipt does not match storage/catalog')
    source, destination = receipt['source'], receipt['destination']
    if (mapped(root, dropbox, source, True)[1] != receipt['source_anchor']
            or mapped(root, dropbox, destination, False)[1] != receipt['destination_anchor']):
        raise ValueError('Storage anchor changed')
    if audit.probe(root, source) != 'missing':
        raise ValueError('Source still present or unavailable')
    catalog = rows(db, source, destination)
    prior = receipt['catalog_before']
    if (catalog['identity'] != prior['identity'] or catalog['source_rows'] != prior['source_rows']
            or len(catalog['source_rows']) != 1 or catalog['sync_history'] != prior['sync_history']):
        raise ValueError('Original catalog identity changed')
    if mapped(root, dropbox, catalog['source_rows'][0][1], True)[1] != receipt['source_anchor']:
        raise ValueError('Catalog alias differs from source')
    for _, path in catalog['destination_rows']:
        if mapped(root, dropbox, path, False)[1] != receipt['destination_anchor']:
            raise ValueError('Destination catalog alias differs from destination')
    actual = digest(root, dropbox, destination, False)
    if any(actual[k] != receipt['content'][k] for k in ('sha256', 'size')):
        raise ValueError('Destination content differs')
    if rows(db, source, destination) != catalog or audit.probe(root, source) != 'missing':
        raise ValueError('Catalog or source changed during verification')
    return {'version': 1, 'verified': audit.utc_now(), 'source': source, 'destination': destination,
            'sha256': actual['sha256'], 'size': actual['size'], 'catalog': catalog,
            'classification': 'content_match', 'metadata_write_authorized': False}


def private_parent(path):
    s = path.parent.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError('Receipt parent must be a private directory')


def write_receipt(path, record):
    private_parent(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(record, stream, ensure_ascii=True, indent=2)
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    d = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(d)
    finally: os.close(d)


def read_receipt(path):
    private_parent(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'r') as stream:
        s = os.fstat(stream.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077 or s.st_nlink != 1:
            raise ValueError('Unsafe receipt')
        return json.load(stream)


def organizer_prepare(root, dropbox, db, source, destination, receipt_path):
    """Prepare evidence for an indexed upload, or explicitly report no row.

    Never treats an unavailable catalog as an unindexed file.
    """
    src, src_anchor = mapped(root, dropbox, source, True)
    dst, dst_anchor = mapped(root, dropbox, destination, False)
    if (len(src) != 2 or len(dst) != 4 or dst[0] not in ('CameraUploads', 'Camera Uploads')
            or src[-1] != dst[-1] or src_anchor != dst_anchor):
        raise ValueError('Not a Camera Uploads year/month relocation')
    if audit.probe(root, source) != 'present' or audit.probe(root, destination) != 'missing':
        raise ValueError('Source or destination is unsafe')
    catalog = rows(db, source, destination)
    if catalog['destination_rows']:
        raise ValueError('Destination already indexed')
    if not catalog['source_rows']:
        return {'classification': 'not_indexed', 'source': source, 'destination': destination}
    record = prepare(root, dropbox, db, source, destination)
    write_receipt(receipt_path, record)
    return {'classification': 'receipt_prepared', 'receipt': str(receipt_path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('prepare'); p.add_argument('source'); p.add_argument('destination'); p.add_argument('receipt', type=Path)
    p = sub.add_parser('organizer-prepare'); p.add_argument('source'); p.add_argument('destination'); p.add_argument('receipt', type=Path)
    p = sub.add_parser('verify'); p.add_argument('receipt', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    home = Path.home(); root = home/'Pictures'; dropbox = home/'Dropbox'; db = root/'.frame.dropbox.db'
    if args.command == 'prepare':
        record = prepare(root, dropbox, db, args.source, args.destination)
        write_receipt(args.receipt, record)
    elif args.command == 'organizer-prepare':
        record = organizer_prepare(root, dropbox, db, args.source, args.destination, args.receipt)
    else:
        record = verify(root, dropbox, db, read_receipt(args.receipt))
    print(json.dumps(record, ensure_ascii=True, sort_keys=True))
    print('PASS: relocation evidence only; no catalog or photo writes')


if __name__ == '__main__':
    main()
