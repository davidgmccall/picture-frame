"""Host-local scan availability; never part of a synchronized catalog."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import fcntl
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from functools import lru_cache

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
    signatures = {}
    for row in rows:
        path = row['path']
        if path.lower().endswith('gif') or '.log' in path.lower():
            unavailable[path] = 'excluded_format'
            continue
        filename = os.path.join(root, path)
        signature = None
        try:
            info = os.stat(filename)
            signature = file_signature(info)
            if not stat.S_ISREG(info.st_mode) or not info.st_size:
                unavailable[path] = 'not_regular_or_empty'
                signatures[path] = signature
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
        if path in unavailable:
            signatures[path] = signature
    if identity(root) != root_id or identity(catalog) != catalog_id:
        raise OSError('Photo root or catalog changed during availability scan')
    return {'version': 1, 'catalog': str(Path(catalog).resolve()), 'catalog_id': catalog_id,
            'root': root, 'root_id': root_id, 'unavailable': unavailable, 'signatures': signatures}


def publish(catalog, snapshot):
    """Atomically replace only this host's private availability snapshot."""
    _publish_private(state_path(catalog), snapshot)


def _publish_private(destination, snapshot):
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


def file_signature(info):
    """Match FailedImages.signature; replacement invalidates a prior failure."""
    return [info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino]


def runtime_path(catalog):
    return state_path(catalog).with_suffix('.runtime.json')


def _private_snapshot(catalog, destination, *, cache=None):
    try:
        fd = os.open(destination, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                return None, None
            token = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
            catalog_key = (str(Path(catalog).resolve()), tuple(identity(catalog)))
            if info.st_size > MAX_BYTES:
                return None, None
            key = (destination, catalog_key)
            if cache is not None:
                cached = cache.get(key)
                if cached is not None and cached[0] == token:
                    cache.move_to_end(key)
                    return cached[1], token
            raw = stream.read(MAX_BYTES + 1)
            after = os.fstat(stream.fileno())
            if (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns, after.st_size) != token:
                return None, None
        if len(raw) > MAX_BYTES:
            return None, None
        value = json.loads(raw)
        if (value['version'] != 1 or value['catalog'] != catalog_key[0]
                or value['catalog_id'] != list(catalog_key[1])):
            return None, None
        paths = value['unavailable']
        if not isinstance(paths, dict) or not all(isinstance(p, str) and isinstance(r, str) for p, r in paths.items()):
            return None, None
        root = value['root']
        root_id = value['root_id']
        if (not isinstance(root, str) or not os.path.isabs(root)
                or not isinstance(root_id, list) or len(root_id) != 2
                or not all(type(n) is int for n in root_id)):
            return None, None
        signatures = value.get('signatures', {})
        if not isinstance(signatures, dict) or not all(
            isinstance(p, str) and (v is None or isinstance(v, list) and len(v) == 4
                and all(type(n) is int for n in v)) for p, v in signatures.items()):
            return None, None
        if cache is not None:
            cache[key] = (token, value)
            cache.move_to_end(key)
            while len(cache) > 4:
                cache.popitem(last=False)
        return value, token
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None, None


def _safe_path(path):
    return isinstance(path, str) and bool(path) and not os.path.isabs(path) and '..' not in Path(path).parts and '\x00' not in path


def _root_current(snapshot):
    try:
        return os.path.isdir(snapshot['root']) and identity(snapshot['root']) == snapshot['root_id']
    except OSError:
        return False


@contextmanager
def _runtime_lock(destination):
    directory = destination.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise OSError('Availability directory is not private')
    fd = os.open(destination.with_suffix('.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise OSError('Availability lock is not private')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def record_failure(catalog, root, path, signature, reason):
    """Persist a local failure, never write synchronized SQLite metadata."""
    if not _safe_path(path):
        raise ValueError('Invalid relative photograph path')
    if reason not in ('missing', 'unreadable', 'decode_failed'):
        raise ValueError('Invalid runtime failure reason')
    if signature is not None:
        signature = list(signature)
        if len(signature) != 4 or not all(type(n) is int for n in signature):
            raise ValueError('Invalid photograph signature')
    root = os.path.abspath(root)
    root_id, catalog_id = identity(root), identity(catalog)
    destination = runtime_path(catalog)
    with _runtime_lock(destination):
        previous, _ = _private_snapshot(catalog, destination)
        if (previous is None or previous['root'] != root or previous['root_id'] != root_id):
            previous = {'version': 1, 'catalog': str(Path(catalog).resolve()), 'catalog_id': catalog_id,
                        'root': root, 'root_id': root_id, 'unavailable': {}, 'signatures': {}}
        if (previous['unavailable'].get(path) == reason and previous.get('signatures', {}).get(path) == signature):
            return
        previous['unavailable'][path] = reason
        previous.setdefault('signatures', {})[path] = signature
        if identity(root) != root_id or identity(catalog) != catalog_id:
            raise OSError('Photo root or catalog changed during failure recording')
        _publish_private(destination, previous)


# Only stat a few excluded files per query interval. Never decode on this path.
RECHECK_BATCH = 8
RECHECK_INTERVAL = 0.25
_recovery_cache = OrderedDict()
_snapshot_cache = OrderedDict()
_recovery_lock = threading.RLock()


def _changed(root, path, signature):
    if not _safe_path(path):
        return False
    filename = os.path.join(root, path)
    try:
        info = os.stat(filename)
        return (stat.S_ISREG(info.st_mode) and info.st_size > 0 and os.access(filename, os.R_OK)
                and file_signature(info) != signature)
    except OSError:
        return False


def read(catalog):
    """Combine scan and runtime observations; allow changed files a fresh attempt."""
    with _recovery_lock:
        return _read_locked(catalog)


def _read_locked(catalog):
    scan, scan_token = _private_snapshot(catalog, state_path(catalog), cache=_snapshot_cache)
    runtime, runtime_token = _private_snapshot(catalog, runtime_path(catalog), cache=_snapshot_cache)
    if scan is not None and not _root_current(scan):
        return True, ()
    if runtime is not None and not _root_current(runtime):
        # A completed scan of a different root supersedes stale runtime state.
        if scan is None:
            return True, ()
        runtime, runtime_token = None, None
    if scan is not None and runtime is not None and (scan['root'], scan['root_id']) != (runtime['root'], runtime['root_id']):
        runtime, runtime_token = None, None
    if scan is None and runtime is None:
        return False, ()
    root = (scan or runtime)['root']
    key = str(Path(catalog).resolve())
    token = (scan_token, runtime_token, tuple((scan or runtime)['catalog_id']))
    cached = _recovery_cache.get(key)
    if cached is None or cached[0] != token:
        # Track each observation separately: a runtime decode failure must
        # not erase a scanner's excluded-format decision.
        exclusions = set()
        candidates = deque()
        for kind, snapshot in enumerate((scan, runtime)):
            if snapshot is None:
                continue
            signatures = snapshot.get('signatures', {})
            for path, reason in snapshot['unavailable'].items():
                entry = (kind, path)
                exclusions.add(entry)
                if reason != 'excluded_format' and (path in signatures or reason in ('missing', 'unavailable')):
                    candidates.append((entry, signatures.get(path)))
        cached = [token, exclusions, candidates, float('-inf'), None]
        _recovery_cache[key] = cached
    _recovery_cache.move_to_end(key)
    while len(_recovery_cache) > 8:
        _recovery_cache.popitem(last=False)
    now = time.monotonic()
    if now - cached[3] >= RECHECK_INTERVAL:
        cached[3] = now
        for _ in range(min(RECHECK_BATCH, len(cached[2]))):
            entry, signature = cached[2].popleft()
            if _changed(root, entry[1], signature):
                cached[1].discard(entry)
                cached[4] = None
            else:
                cached[2].append((entry, signature))
    if cached[4] is None:
        cached[4] = tuple(sorted({path for _, path in cached[1]}))
    return False, cached[4]


@lru_cache(maxsize=4)
def _encoded_paths(paths):
    return json.dumps(paths, ensure_ascii=True)


def filter_query(query, params, availability):
    """Filter trusted display SELECTs only, with one bound JSON parameter."""
    all_unavailable, paths = availability
    if all_unavailable:
        return 'WITH pictures AS (SELECT * FROM main.pictures WHERE 0) ' + query, tuple(params)
    if not paths:
        return query, tuple(params)
    prefix = ('WITH pictures AS (SELECT * FROM main.pictures WHERE path NOT IN '
              '(SELECT value FROM json_each(?))) ')
    return prefix + query, (_encoded_paths(tuple(paths)), *params)
