"""Restore ordinary catalog data without replacing live synchronization history."""
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import sqlite3

from pictureframe import sync_messages, sync_ordering

_TABLES = ('pictures', 'person', 'grp_name', 'people', 'groups', 'text_keeps')
_HISTORY = frozenset(('sync_message_outbox', 'sync_message_receipts', 'sync_logical_clock',
                      'sync_field_versions', 'sync_registry_identity', 'sync_host_registry'))


@contextmanager
def restore_guard(path, *, exclusive=True):
    """Coordinate restores with application edits and worker cycles on this host."""
    lock_path = str(Path(path).resolve(strict=True)) + '.sync-restore.lock'
    with open(lock_path, 'a+b') as lock:
        try:
            fcntl.flock(lock, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            error = sqlite3.OperationalError('Synchronization or catalog restoration is busy')
            error.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise error from exc
        yield


def connection_path(connection):
    path = next(row[2] for row in connection.execute('PRAGMA database_list') if row[1] == 'main')
    if not path:
        raise ValueError('Restore requires a file-backed catalog')
    return Path(path)


def _objects(connection, schema):
    return {str(name): (kind, table, sql) for kind, name, table, sql in connection.execute(
        f"SELECT type,name,tbl_name,sql FROM {schema}.sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


def _history(objects):
    names = {name for name in objects if name.lower().startswith('sync_')}
    if names - _HISTORY or any(objects[name][0] != 'table' for name in names):
        raise ValueError('Unrecognized synchronization schema; restoration refused')
    return names


def _ordinary(objects, history):
    return {name: spec for name, spec in objects.items() if name not in history}


def _identity(connection, schema, history):
    if 'sync_registry_identity' not in history:
        return None
    rows = [tuple(row) for row in connection.execute(f'SELECT hostname,catalog FROM {schema}.sync_registry_identity')]
    if len(rows) != 1:
        raise ValueError('Invalid synchronization identity; restoration refused')
    return rows[0]


def _schema_compatible(target, source):
    # Require the same ordinary table definitions and ordinary indexes. Refuse
    # triggers, views and unknown tables rather than execute arbitrary side effects.
    if target != source or {name for name, spec in target.items() if spec[0] == 'table'} != set(_TABLES):
        raise ValueError('Incompatible ordinary catalog schema; restoration refused')
    if any(spec[0] not in ('table', 'index') or spec[1] not in _TABLES for spec in target.values()):
        raise ValueError('Unsupported catalog schema objects; restoration refused')
    if any('AUTOINCREMENT' in (spec[2] or '').upper() for spec in target.values()):
        raise ValueError('Unsupported catalog sequence; restoration refused')


def _reapply_versions(target, history):
    if 'sync_field_versions' not in history:
        return
    if 'sync_logical_clock' not in history:
        raise ValueError('Missing synchronization clock; restoration refused')
    clocks = target.execute('SELECT counter FROM sync_logical_clock WHERE singleton=1').fetchall()
    if len(clocks) != 1 or type(clocks[0][0]) is not int or clocks[0][0] < 0:
        raise ValueError('Invalid synchronization clock; restoration refused')
    for path, field, counter, sender, event, value in target.execute(
            'SELECT path,field,counter,sender,event_id,value FROM sync_field_versions'):
        changes = json.loads(value)
        # Reuse the existing versioned wire validator, not arbitrary SQL or values.
        sync_messages.new_message(sender=sender, recipient='restore-check' if sender != 'restore-check' else 'restore-check-2',
                                  catalog='restore.db', path=path, changes=changes,
                                  logical_clock=counter, event_id=event)
        if list(sync_ordering._groups(changes)) != [(field, changes)] or counter > clocks[0][0]:
            raise ValueError('Invalid winning field version; restoration refused')
        if target.execute('SELECT 1 FROM pictures WHERE path=?', (path,)).fetchone() is None:
            raise ValueError('Snapshot lacks a versioned photo; restoration refused')
        sync_ordering._write(target, path, field, changes)


def _restore_ordinary(target, history):
    # Conservatively require every current photo path to exist in the snapshot.
    # Receipts for v1 messages do not record paths, so even unversioned metadata
    # must not silently disappear. Aliases require explicit reconciliation.
    if target.execute('''SELECT 1 FROM main.pictures p WHERE NOT EXISTS
            (SELECT 1 FROM restore_source.pictures s WHERE s.path=p.path) LIMIT 1''').fetchone():
        raise ValueError('Snapshot lacks a current photo path; restoration refused')
    target.execute('CREATE TEMP TABLE restore_metadata(path TEXT PRIMARY KEY, rotation INTEGER, rotation_mirror INTEGER, show INTEGER)')
    target.execute('INSERT INTO temp.restore_metadata SELECT path,rotation,rotation_mirror,show FROM main.pictures')
    target.execute('CREATE TEMP TABLE restore_keeps(path TEXT PRIMARY KEY)')
    target.execute('INSERT INTO temp.restore_keeps SELECT path FROM main.text_keeps')
    # Child tables are deleted first, then parent tables; insertion reverses this.
    order = ('people', 'groups', 'text_keeps', 'pictures', 'person', 'grp_name')
    for name in order:
        target.execute(f'DELETE FROM main."{name}"')
    for name in reversed(order):
        target.execute(f'INSERT INTO main."{name}" SELECT * FROM restore_source."{name}"')
    # Preserve current metadata even if it predates logical version tracking.
    target.execute('''UPDATE main.pictures SET (rotation,rotation_mirror,show) =
        (SELECT rotation,rotation_mirror,show FROM temp.restore_metadata m WHERE m.path=pictures.path)
        WHERE path IN (SELECT path FROM temp.restore_metadata)''')
    target.execute('DELETE FROM main.text_keeps WHERE path IN (SELECT path FROM temp.restore_metadata)')
    target.execute('INSERT OR IGNORE INTO main.text_keeps SELECT path FROM temp.restore_keeps')
    _reapply_versions(target, history)
    if target.execute('PRAGMA main.foreign_key_check').fetchone() is not None:
        raise ValueError('Restored catalog has invalid relationships')
    if [tuple(row) for row in target.execute('PRAGMA main.integrity_check')] != [('ok',)]:
        raise ValueError('Restored catalog failed integrity check')
    target.execute('DROP TABLE temp.restore_metadata')
    target.execute('DROP TABLE temp.restore_keeps')


def restore_snapshot(staged, target, *, progress):
    """Use original backup for legacy catalogs, transactional data restore otherwise.

    Caller must hold exclusive restore_guard and supply private validated staged
    snapshot plus an idle local target. No incoming sync state is adopted.
    """
    if target.in_transaction:
        raise ValueError('Restoration requires an idle connection')
    target.execute('ATTACH DATABASE ? AS restore_source', (connection_path(staged).as_uri() + '?mode=ro',))
    legacy = False
    try:
        target.execute('BEGIN IMMEDIATE')
        try:
            dest_objects = _objects(target, 'main')
            source_objects = _objects(target, 'restore_source')
            dest_history = _history(dest_objects)
            source_history = _history(source_objects)
            if not dest_history:
                if source_history:
                    raise ValueError('Cannot adopt synchronization history from a snapshot')
                legacy = True
                target.execute('ROLLBACK')
            else:
                if source_history:
                    identity = _identity(target, 'main', dest_history)
                    if identity is None or identity != _identity(target, 'restore_source', source_history):
                        raise ValueError('Snapshot synchronization identity differs; restoration refused')
                _schema_compatible(_ordinary(dest_objects, dest_history), _ordinary(source_objects, source_history))
                _restore_ordinary(target, dest_history)
                target.execute('COMMIT')
        except BaseException:
            if target.in_transaction:
                target.execute('ROLLBACK')
            raise
    finally:
        target.execute('DETACH DATABASE restore_source')
    if legacy:
        staged.backup(target, progress=progress, sleep=0)
