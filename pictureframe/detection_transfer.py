"""Bounded text and face detection exchange, separate from manual metadata messages."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

from .detection_cache import (fingerprint_photo, local_binding, make_detection,
                              recipe_id, validate_detection)
from .sync_delivery import _transaction

MAX_ENTRIES = 128
MAX_BYTES = 512 * 1024
_NAME = re.compile(r'pf-detect-v([12])-([0-9a-f]{64})\.json\Z')
_HOST = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,252}\Z')


def text_recipe(language, engine):
    """Engine identity is an explicit version/model identifier, not a path."""
    if not isinstance(language, str) or not language or not isinstance(engine, str) or not engine:
        raise ValueError('Missing OCR recipe identity')
    return recipe_id('text', {'algorithm': 'text-review-v1', 'language': language,
                              'engine': engine})


def _path(path):
    if (not isinstance(path, str) or not path or '\x00' in path or '\\' in path
            or PurePosixPath(path).is_absolute()
            or any(part in ('', '.', '..') for part in path.split('/'))
            or len(path.encode('utf-8')) > 4096):
        raise ValueError('Invalid photo path hint')
    return path


def _photo(root, path):
    """Resolve catalog paths within locally configured photo directories.

    A top-level directory link is a local storage configuration, not a
    directory supplied by a remote batch. Treat its target as the boundary
    for descendants, without authorizing escapes through nested links.
    A standalone link to an external file remains disallowed.
    """
    root = Path(root).resolve(strict=True)
    photo = root / _path(path)
    anchor = root / PurePosixPath(path).parts[0]
    boundary = anchor.resolve(strict=True) if photo != anchor and anchor.is_symlink() else root
    if not photo.resolve(strict=True).is_relative_to(boundary):
        raise ValueError('Photo outside configured directory')
    return photo


def _entry(entry, kind="text"):
    if not isinstance(entry, dict) or set(entry) != {'path', 'detection'}:
        raise ValueError('Invalid transfer entry')
    _path(entry['path'])
    if validate_detection(entry['detection'])['kind'] != kind:
        raise ValueError('Detection kind does not match batch version')
    return entry


def _encode(body):
    if (not isinstance(body, dict) or set(body) != {'version', 'sender', 'entries'}
            or type(body['version']) is not int or body['version'] not in (1, 2)
            or not isinstance(body['sender'], str) or not _HOST.fullmatch(body['sender'])
            or not isinstance(body['entries'], list) or not 1 <= len(body['entries']) <= MAX_ENTRIES):
        raise ValueError('Invalid detection batch')
    kind = 'text' if body['version'] == 1 else 'face'
    paths = [_entry(entry, kind)['path'] for entry in body['entries']]
    if len(set(paths)) != len(paths):
        raise ValueError('Duplicate photo path in batch')
    data = json.dumps(body, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii') + b'\n'
    if len(data) > MAX_BYTES:
        raise ValueError('Detection batch too large')
    return data


def encode_batch(sender, entries, *, version=1):
    return _encode(dict(version=version, sender=sender, entries=entries))


def decode_batch(data, sender):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError('Invalid detection batch size')
    try:
        body = json.loads(data)
        if _encode(body) != data or body['sender'] != sender:
            raise ValueError('Noncanonical batch or unexpected sender')
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid detection batch encoding') from exc
    return body['entries']


def _read(path):
    with path.open('rb') as stream:
        return stream.read(MAX_BYTES + 1)


def read_batch(path, sender):
    path = Path(path)
    match = _NAME.fullmatch(path.name)
    if match is None or path.is_symlink() or not path.is_file():
        raise ValueError('Not a final detection batch')
    data = _read(path)
    if hashlib.sha256(data).hexdigest() != match[2]:
        raise ValueError('Detection batch checksum mismatch')
    entries = decode_batch(data, sender)
    if entries[0]['detection']['kind'] != ('text' if match[1] == '1' else 'face'):
        raise ValueError('Filename version mismatch')
    return entries


def publish_batch(directory, sender, entries, *, version=1):
    """Publish complete, immutable bytes; retry identical data without rewriting."""
    data = encode_batch(sender, entries, version=version)
    directory = Path(directory)
    destination = directory / (f'pf-detect-v{version}-' + hashlib.sha256(data).hexdigest() + '.json')
    if destination.exists() or destination.is_symlink():
        if read_batch(destination, sender) != entries or _read(destination) != data:
            raise ValueError('Existing batch differs')
        return destination
    with tempfile.NamedTemporaryFile(dir=directory, prefix='.pf-detect-', suffix='.part', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        # Racing correct publishers can only write identical content.
        if destination.exists() or destination.is_symlink():
            if _read(destination) != data or destination.is_symlink():
                raise ValueError('Racing batch differs')
        else:
            os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def classify_entry(root, row, recipe, classifier):
    """Classify fresh content; do not export legacy flags of unknown provenance.

    classifier receives (root, row) and returns the existing OCR decision.
    Unreadable/failed scans are not valid negative detections.
    """
    photo = _photo(root, row['path'])
    before = fingerprint_photo(photo)
    decision = classifier(root, row)
    if decision not in ('candidate', 'keep'):
        return None
    if fingerprint_photo(_photo(root, row['path'])) != before:
        raise OSError('Photo changed during classification')
    return {'path': row['path'], 'detection': make_detection(
        'text', before, row['rotation'], row['rotation_mirror'], recipe, decision == 'candidate')}


def _row(connection, path):
    return connection.execute('''SELECT id,rotation,rotation_mirror,dimensions_file_stamp,
        text_only,text_scan_stamp FROM pictures WHERE path=?''', (path,)).fetchone()


def apply_entry(connection, root, entry, recipe):
    """Import into a caller-validated LOCAL SQLite connection, not shared storage.

    Exact path match only in this phase. A mismatching/missing file or stale
    dimension stamp is deferred. Conflicting current local flags are retained.
    No manual decisions or file metadata are written. Hash outside write lock.
    """
    _entry(entry)
    if connection.in_transaction:
        raise ValueError('Detection import requires an idle connection')
    path, record = entry['path'], entry['detection']
    row = _row(connection, path)
    if row is None:
        return 'missing'
    try:
        photo = _photo(root, path)
        fingerprint = fingerprint_photo(photo)
    except (OSError, ValueError):
        return 'unavailable'
    bound = local_binding(record, fingerprint, row[1], row[2], recipe)
    if bound is None or bound[0] != row[3]:
        return 'stale'
    stamp, value = bound
    with _transaction(connection):
        current = _row(connection, path)
        # Stat and resolve again under the write guard; no decoding/hashing here.
        try:
            observed = _photo(root, path).stat()
        except (OSError, ValueError):
            return 'unavailable'
        actual = f'{observed.st_mtime_ns}:{observed.st_ctime_ns}:{observed.st_size}'
        if current != row or actual != stamp:
            return 'changed'
        if row[5] == stamp and row[4] is not None:
            return 'duplicate' if row[4] == int(value) else 'conflict'
        connection.execute('UPDATE pictures SET text_only=?,text_scan_stamp=? WHERE id=?',
                           (int(value), stamp, row[0]))
    return 'applied'
