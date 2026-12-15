"""Resumable, bounded local detection production without catalog writes."""
from collections import Counter
from pathlib import Path

from .detection_cache import decode_detection, encode_detection, local_binding, fingerprint_photo
from .detection_transfer import _photo, _entry, publish_batch, MAX_ENTRIES
from .sync_delivery import _transaction


def initialize(checkpoint):
    """Caller owns a private, local, separate SQLite database."""
    if checkpoint.in_transaction:
        raise ValueError('Checkpoint requires an idle connection')
    checkpoint.execute('''CREATE TABLE IF NOT EXISTS bulk_detection (
        kind TEXT NOT NULL, path TEXT NOT NULL, recipe TEXT NOT NULL,
        stamp TEXT, record BLOB, attempt INTEGER NOT NULL,
        PRIMARY KEY(kind,path))''')


def _rows(catalog):
    return [dict(zip(('path', 'rotation', 'rotation_mirror'), row)) for row in catalog.execute(
        'SELECT path,rotation,rotation_mirror FROM pictures WHERE show=1 '
        'ORDER BY lastShownTS DESC,id')]


def _stamp(root, path):
    observed = _photo(root, path).stat()
    return f'{observed.st_mtime_ns}:{observed.st_ctime_ns}:{observed.st_size}'


def _current(catalog, row):
    actual = catalog.execute('SELECT rotation,rotation_mirror FROM pictures WHERE path=? AND show=1',
                             (row['path'],)).fetchone()
    return actual is not None and tuple(actual) == (row['rotation'], row['rotation_mirror'])


def _cached(previous, root, row, recipe, kind):
    if previous is None or previous[0] != recipe or previous[2] is None:
        return False
    try:
        record = decode_detection(previous[2])
        return (record['kind'] == kind and record['recipe'] == recipe
                and record['rotation'] == row['rotation']
                and record['mirror'] == row['rotation_mirror']
                and previous[1] == _stamp(root, row['path']))
    except (OSError, ValueError, TypeError):
        return False


def run_batch(catalog, checkpoint, root, kind, recipe, classifier, limit, *, progress=lambda *_: None):
    """Attempt up to limit pending photos; record each completion transactionally.

    Classifier(root,row) returns a portable entry or None for an unreadable
    photo. Exceptions propagate (e.g. detector failure), preserving prior work.
    Failed individual photos retry after unattempted photos, oldest failure first.
    No production writes or dimension stamp requirements.
    """
    if catalog is checkpoint or catalog.in_transaction or checkpoint.in_transaction:
        raise ValueError('Separate idle catalog and checkpoint connections required')
    if kind not in ('text', 'face') or type(limit) is not int or limit < 1:
        raise ValueError('Invalid bulk kind or limit')
    # Prevent accidental use of a second connection to the live catalog.
    source = catalog.execute('PRAGMA database_list').fetchone()[2]
    target = checkpoint.execute('PRAGMA database_list').fetchone()[2]
    if source and target and Path(source).samefile(target):
        raise ValueError('Checkpoint must not be the photo catalog')
    initialize(checkpoint)
    previous = {row[0]: tuple(row[1:]) for row in checkpoint.execute(
        'SELECT path,recipe,stamp,record,attempt FROM bulk_detection WHERE kind=?', (kind,))}
    sequence = checkpoint.execute('SELECT coalesce(max(attempt),0) FROM bulk_detection').fetchone()[0]
    rows = _rows(catalog)
    counts = Counter(total=len(rows), cached=0, attempted=0, completed=0, deferred=0)
    pending = []
    for row in rows:
        old = previous.get(row['path'])
        if _cached(old, root, row, recipe, kind):
            counts['cached'] += 1
        else:
            # New recipe and previously successful stale records start fresh.
            retry = old[3] if old is not None and old[0] == recipe and old[2] is None else 0
            pending.append((retry, row))
    pending.sort(key=lambda pair: pair[0])
    for _, row in pending[:limit]:
        path = row['path']
        stamp = data = None
        try:
            photo = _photo(root, path)
            before = fingerprint_photo(photo)
        except (OSError, ValueError):
            entry = None
        else:
            entry = classifier(root, row)
            if entry is not None:
                _entry(entry, kind)
                if entry['path'] != path:
                    raise ValueError('Classifier returned wrong photo')
                try:
                    after = fingerprint_photo(_photo(root, path))
                except (OSError, ValueError):
                    after = None
                if (after == before and _current(catalog, row)
                        and local_binding(entry['detection'], before, row['rotation'],
                                          row['rotation_mirror'], recipe) is not None):
                    stamp, data = before.local_stamp, encode_detection(entry['detection'])
        sequence += 1
        with _transaction(checkpoint):
            checkpoint.execute('''INSERT INTO bulk_detection VALUES (?,?,?,?,?,?)
                ON CONFLICT(kind,path) DO UPDATE SET recipe=excluded.recipe,stamp=excluded.stamp,
                record=excluded.record,attempt=excluded.attempt''',
                               (kind, path, recipe, stamp, data, sequence))
        counts['attempted'] += 1
        counts['completed' if data is not None else 'deferred'] += 1
        progress(kind, dict(counts))
    return dict(counts)


def publish_ready(catalog, checkpoint, root, directory, sender, kind, recipe):
    """Export only current completed records, in deterministic bounded batches."""
    if kind not in ('text', 'face'):
        raise ValueError('Invalid detection kind')
    previous = {row[0]: tuple(row[1:]) for row in checkpoint.execute(
        'SELECT path,recipe,stamp,record,attempt FROM bulk_detection WHERE kind=?', (kind,))}
    entries = []
    for row in _rows(catalog):
        old = previous.get(row['path'])
        if _cached(old, root, row, recipe, kind):
            entries.append({'path': row['path'], 'detection': decode_detection(old[2])})
    # Stable order independent of changes in slideshow viewing history.
    entries.sort(key=lambda entry: entry['path'])
    # Sixteen entries fit MAX_BYTES even with maximally escaped path hints.
    batch_size = min(MAX_ENTRIES, 16)
    return [publish_batch(directory, sender, entries[i:i+batch_size],
                          version=1 if kind == 'text' else 2)
            for i in range(0, len(entries), batch_size)]
