"""Host-local scan availability; never part of a synchronized catalog."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

MAX_BYTES = 16 * 1024 * 1024


def state_path(catalog):
    key = hashlib.sha256(os.fsencode(Path(catalog).resolve())).hexdigest()
    return Path.home() / '.local/state/picture-frame/availability' / (key + '.json')


def identity(path):
    info = os.stat(path)
    return [info.st_dev, info.st_ino]


def collect(catalog, root, rows, read_dimensions):
    """Inspect files outside SQLite transactions; reject an unstable root/catalog."""
    root = os.path.abspath(root)
    root_id, catalog_id = identity(root), identity(catalog)
    if not os.path.isdir(root):
        raise OSError('Photo root unavailable')
    unavailable = {}
    for row in rows:
        path = row['path']
        if path.lower().endswith('gif') or '.log' in path.lower():
            unavailable[path] = 'excluded_format'
            continue
        filename = os.path.join(root, path)
        try:
            info = os.stat(filename)
            if not stat.S_ISREG(info.st_mode) or not info.st_size:
                unavailable[path] = 'not_regular_or_empty'
                continue
            stamp = f'{info.st_mtime_ns}:{info.st_ctime_ns}:{info.st_size}'
            if (row['dimensions_file_stamp'] == stamp and row['width'] and row['height']):
                continue
            dimensions = read_dimensions(filename)
            after = os.stat(filename)
            if (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size) != (
                    after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns, after.st_size):
                unavailable[path] = 'changed_during_check'
            elif not dimensions or not all(dimensions):
                unavailable[path] = 'invalid_header'
        except OSError:
            unavailable[path] = 'unavailable'
    if identity(root) != root_id or identity(catalog) != catalog_id:
        raise OSError('Photo root or catalog changed during availability scan')
    return {'version': 1, 'catalog': str(Path(catalog).resolve()), 'catalog_id': catalog_id,
            'root': root, 'root_id': root_id, 'unavailable': unavailable}


def publish(catalog, snapshot):
    """Atomically replace only this host's private availability snapshot."""
    destination = state_path(catalog)
    data = json.dumps(snapshot, ensure_ascii=True, separators=(',', ':')).encode()
    if len(data) > MAX_BYTES:
        raise ValueError('Availability snapshot exceeds size limit')
    directory = destination.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise OSError('Availability directory is not private')
    fd, name = tempfile.mkstemp(prefix='.availability-', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, destination)
        dirfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read(catalog):
    """Return (all unavailable, paths); missing/stale state is unknown, not deletion."""
    try:
        fd = os.open(state_path(catalog), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                return False, ()
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return False, ()
        value = json.loads(raw)
        if (value['version'] != 1 or value['catalog'] != str(Path(catalog).resolve())
                or value['catalog_id'] != identity(catalog)):
            return False, ()
        paths = value['unavailable']
        if not isinstance(paths, dict) or not all(isinstance(p, str) and isinstance(r, str) for p, r in paths.items()):
            return False, ()
        root = value['root']
        if not isinstance(root, str) or not os.path.isabs(root):
            return False, ()
        try:
            if not os.path.isdir(root) or identity(root) != value['root_id']:
                return True, ()
        except OSError:
            return True, ()
        return False, tuple(paths)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False, ()


def filter_query(query, params, availability):
    """Filter trusted display SELECTs only, with one bound JSON parameter."""
    all_unavailable, paths = availability
    if all_unavailable:
        return 'WITH pictures AS (SELECT * FROM main.pictures WHERE 0) ' + query, tuple(params)
    if not paths:
        return query, tuple(params)
    prefix = ('WITH pictures AS (SELECT * FROM main.pictures WHERE path NOT IN '
              '(SELECT value FROM json_each(?))) ')
    return prefix + query, (json.dumps(paths, ensure_ascii=True), *params)
