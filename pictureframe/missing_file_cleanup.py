"""Reviewed legacy catalog cleanup; no remote or photo writes.

Only exact, previously observed and explicitly approved absent rows qualify.
Possible moves and synchronized catalogs are deferred, never guessed.
"""
import argparse
from contextlib import ExitStack, closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

try:
    from . import missing_file_audit as audit
except ImportError:  # standalone installer payload
    import missing_file_audit as audit

TABLES = {'pictures', 'people', 'person', 'groups', 'grp_name', 'text_keeps'}
MAX_ROWS = 20


@contextmanager
def lock(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise ValueError(f'Unsafe lock: {path}')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def schema(conn):
    objects = conn.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY name').fetchall()
    if any(name.lower().startswith('sync_') for _, name, _, _ in objects):
        raise ValueError('Synchronization history present; no cleanup authorized')
    tables = {name for kind, name, _, _ in objects if kind == 'table'}
    if tables != TABLES or any(kind not in ('table', 'index') for kind, _, _, _ in objects):
        raise ValueError('Unexpected catalog schema; no cleanup authorized')
    return objects


def check(conn):
    if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
        raise ValueError('Catalog integrity check failed')
    if conn.execute('PRAGMA foreign_key_check').fetchall():
        raise ValueError('Catalog foreign key check failed')


def snapshot(conn):
    return {table: conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
            for table in sorted(TABLES)}


def approval(previous, approved, db):
    if (previous.get('version') != 1 or previous.get('sync_history') is not False
            or previous.get('deletion_authorized') is not False
            or Path(previous['catalog']).resolve() != db.resolve()):
        raise ValueError('Prior audit does not describe this legacy catalog')
    if not isinstance(approved, list) or not 0 < len(approved) <= MAX_ROWS:
        raise ValueError('Invalid approval size')
    keys = set()
    for row in approved:
        if set(row) != {'id', 'path', 'show'} or type(row['id']) is not int or row['id'] <= 0 or row['show'] not in (0, 1):
            raise ValueError('Invalid approved row')
        audit.parts(row['path'])
        keys.add((row['id'], row['path'], row['show']))
    if len(keys) != len(approved) or len({r[0] for r in keys}) != len(keys) or len({r[1] for r in keys}) != len(keys):
        raise ValueError('Duplicate approvals')
    observed = {(r['id'], r['path'], r['show']) for r in previous['exceptions']
                if r['classification'] == 'remote_absent_candidate' and r['local_state'] == 'missing'}
    if not keys <= observed:
        raise ValueError('Approval not supported by prior absent observations')
    return keys


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_report(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def cleanup(root, dropbox, db, runtime, previous, approved, output, *, apply=False, _locks_held=False, _guard=None):
    db = db.resolve(strict=True)
    keys = approval(previous, approved, db)
    output.mkdir(mode=0o700, exist_ok=False)
    if not runtime.is_dir() or runtime.is_symlink():
        raise ValueError('Detection runtime unavailable')
    with ExitStack() as stack:
        for path in (runtime / 'operation.lock', Path(str(db) + '.scan.lock'),
                     Path(str(db) + '.sync-restore.lock')):
            if not _locks_held:
                stack.enter_context(lock(path))
        # Fresh full inventory, not desktop status or cached report.
        inventories = {ns: audit.fetch_inventory(ns, output / filename)
                       for ns, filename in ((audit.PICTURES, 'pictures.json'), (audit.CAMERA, 'camera-uploads.json'))}
        conn = stack.enter_context(closing(sqlite3.connect(db.as_uri() + '?mode=rw', uri=True, timeout=15)))
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('BEGIN IMMEDIATE')
        try:
            before_schema = schema(conn)
            check(conn)
            rows = conn.execute('SELECT id,path,show FROM pictures ORDER BY id').fetchall()
            by_id = {r[0]: r for r in rows}
            by_path = {r[1]: r for r in rows}
            active = set()
            already = []
            for key in sorted(keys):
                if key[0] not in by_id and key[1] not in by_path:
                    already.append(key)
                elif by_id.get(key[0]) != key or by_path.get(key[1]) != key:
                    raise ValueError('Approved row identity or visibility changed: ' + repr(key))
                else:
                    active.add(key)
            counts, exceptions = audit.classify(root, dropbox, rows, inventories)
            candidates = {(r['id'], r['path'], r['show']) for r in exceptions
                          if r['classification'] == 'remote_absent_candidate'}
            if not active <= candidates:
                raise ValueError('Approved row no longer confirmed absent; nothing removed')
            if _guard is not None:
                _guard(conn, inventories, rows, counts, exceptions, active)
            report = {'version': 1, 'apply_requested': apply, 'before_count': len(rows),
                      'approved': sorted(keys), 'selected': sorted(active), 'already_absent': already,
                      'counts': counts, 'exceptions': exceptions, 'backup': None,
                      'deleted': 0, 'after_count': len(rows)}
            if not apply or not active:
                conn.rollback()
                write_report(output / 'result.json', report)
                return report
            # Hold RESERVED write lock; separate reader makes a consistent backup.
            before = snapshot(conn)
            backup = output / 'before-cleanup.db'
            with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=15)) as src, closing(sqlite3.connect(backup)) as dst:
                src.backup(dst)
                check(dst)
                if schema(dst) != before_schema or snapshot(dst) != before:
                    raise ValueError('Backup does not match locked catalog')
            with backup.open('rb') as stream:
                os.fsync(stream.fileno())
            report['backup'] = {'path': str(backup), 'sha256': sha256(backup)}
            write_report(output / 'intent.json', report)
            directory_fd = os.open(output, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            # Revalidate storage mapping and local absence immediately before writes.
            _, fresh = audit.classify(root, dropbox, sorted(active), inventories)
            if {(r['id'], r['path'], r['show']) for r in fresh if r['classification'] == 'remote_absent_candidate'} != active:
                raise ValueError('Local evidence changed before cleanup')
            if _guard is not None:
                fresh_counts, fresh_exceptions = audit.classify(root, dropbox, rows, inventories)
                _guard(conn, inventories, rows, fresh_counts, fresh_exceptions, active)
            ids = {row[0] for row in active}
            people_columns = [r[1] for r in conn.execute('PRAGMA table_info(people)')]
            picture_columns = [r[1] for r in conn.execute('PRAGMA table_info(pictures)')]
            for row_id, path, show in sorted(active):
                conn.execute('DELETE FROM people WHERE picture_id=?', (row_id,))
                cur = conn.execute('DELETE FROM pictures WHERE id=? AND path=? AND show=?', (row_id, path, show))
                if cur.rowcount != 1:
                    raise ValueError('Unexpected row count')
            expected = dict(before)
            expected['pictures'] = [r for r in before['pictures'] if r[picture_columns.index('id')] not in ids]
            expected['people'] = [r for r in before['people'] if r[people_columns.index('picture_id')] not in ids]
            check(conn)
            if schema(conn) != before_schema or snapshot(conn) != expected:
                raise ValueError('Unexpected catalog changes; rolling back')
            conn.commit()
            report.update(deleted=len(active), after_count=len(rows)-len(active))
            write_report(output / 'result.json', report)
            return report
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prior_report', type=Path)
    parser.add_argument('approved', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    home = Path.home()
    runtime = Path(os.environ.get('XDG_STATE_HOME', home / '.local/state')) / 'picture-frame/detection-runtime'
    report = cleanup(home/'Pictures', home/'Dropbox', home/'Pictures/.frame.dropbox.db', runtime,
                     json.loads(args.prior_report.read_text()), json.loads(args.approved.read_text()),
                     args.output, apply=args.apply)
    print('SUMMARY:', json.dumps({k:v for k,v in report.items() if k != 'exceptions'}, sort_keys=True))
    print('REPORT:', args.output/'result.json')
    print('PASS: reviewed cleanup; no photo or remote writes')


if __name__ == '__main__':
    main()
