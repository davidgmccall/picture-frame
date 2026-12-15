"""Coordinated clevo organizer and automatic, receipt-backed relocation.

No duplicate merging; pending conflicts retain both records. A private attempt
journal makes retries safe even when a process stops after committing SQLite.
"""
from contextlib import ExitStack, closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import tempfile
import time

from . import missing_file_audit as audit
from . import missing_file_cleanup as cleanup
from . import relocation_receipt as receipt
from . import relocation_reconcile as rec


@contextmanager
def coordinated_lock(path):
    # Same inode/lock protocol as scanner and cleanup; pass descriptors to the
    # moving child so abrupt parent termination cannot release them early.
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise ValueError('Unsafe lock: ' + str(path))
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError('Unsafe state directory: ' + str(path))
    return path


def read_private(path):
    return receipt.read_receipt(path)


def write_atomic(path, value):
    fd, name = tempfile.mkstemp(prefix='.report-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=True, sort_keys=True)
            stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        os.replace(name, path)
        d = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(d)
        finally: os.close(d)
    finally:
        if os.path.exists(name): os.unlink(name)


def already_committed(root, dropbox, db, record, attempt_root):
    """Only recognize our own durable intent; never infer a merge or write."""
    prior = record['catalog_before']
    row_id, source = prior['source_rows'][0]
    dest = record['destination']
    current = receipt.rows(db, source, dest)
    if (current['identity'] != prior['identity'] or current['sync_history']
            or current['source_rows'] or current['destination_rows'] != [[row_id, dest]]):
        return False
    if (record['catalog'] != str(db.resolve(strict=True)) or
        record['root'] != str(root.resolve(strict=True)) or
        record['dropbox'] != str(dropbox.resolve(strict=True)) or
        record['root_identity'] != receipt.identity(root) or
        record['dropbox_identity'] != receipt.identity(dropbox) or
        receipt.mapped(root, dropbox, source, True)[1] != record['source_anchor'] or
        receipt.mapped(root, dropbox, dest, False)[1] != record['destination_anchor'] or
        audit.probe(root, source) != 'missing'):
        return False
    actual = receipt.digest(root, dropbox, dest, False)
    if any(actual[k] != record['content'][k] for k in ('sha256', 'size')):
        return False
    for attempt in attempt_root.glob('attempt-*'):
        if attempt.is_symlink() or not attempt.is_dir(): continue
        try:
            intent = read_private(attempt/'intent.json')
            backup = attempt/'before-relocation.db'
            if (intent['id'] != row_id or intent['source'] != source or intent['destination'] != dest
                    or intent['apply_requested'] is not True or backup.is_symlink()
                    or intent['backup']['path'] != str(backup)
                    or cleanup.sha256(backup) != intent['backup']['sha256']):
                continue
            with closing(sqlite3.connect(backup.as_uri()+'?mode=ro', uri=True)) as con:
                cleanup.check(con)
                if con.execute('SELECT path FROM pictures WHERE id=?', (row_id,)).fetchone() == (source,):
                    return True
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            continue
    return False


def process_one(root, dropbox, db, runtime, path, output):
    record = receipt.read_receipt(path)
    # Bind attempts to exact receipt path and bytes; a changed receipt is separate.
    key = hashlib.sha256(os.fsencode(path) + b'\0' + json.dumps(record,sort_keys=True).encode()).hexdigest()
    attempts = private_dir(output/key)
    latest = attempts/'latest.json'
    if latest.exists() or latest.is_symlink():
        previous = read_private(latest)
        if previous['classification'] in ('reconciled', 'already_committed'):
            return {'classification':'previously_completed','receipt':str(path)}
    if already_committed(root,dropbox,db,record,attempts):
        report = {'classification':'already_committed','receipt':str(path)}
    else:
        # Allocate a unique non-existing directory; reconcile creates it itself.
        attempt = attempts/('attempt-'+os.urandom(12).hex())
        try:
            report = rec.reconcile(root,dropbox,db,runtime,record,attempt,apply=True,_locks_held=True)
        except (ValueError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
            report = {'classification':'deferred','error':str(exc)}
        report['receipt'] = str(path)
    report['checked_ns'] = time.time_ns()
    write_atomic(latest, report)
    return report


def receipt_paths(state):
    for directory in sorted(state.glob('run-*')):
        if directory.is_symlink() or not directory.is_dir(): continue
        for path in sorted(directory.glob('receipt-*.json')):
            if re.fullmatch(r'receipt-\d+\.json',path.name): yield path


def run(root, dropbox, db, runtime, state, body, *, execute=None):
    """Hold the same operation/scan/restore locks across moves and reconciliation."""
    db = db.resolve(strict=True)
    if not runtime.is_dir() or runtime.is_symlink():
        raise ValueError('Detection runtime unavailable')
    private_dir(state)
    output = private_dir(state/'reconciliation-v1')
    with ExitStack() as stack:
        fds = []
        for lock in (state/'organizer.lock',runtime/'operation.lock',Path(str(db)+'.scan.lock'),Path(str(db)+'.sync-restore.lock')):
            fds.append(stack.enter_context(coordinated_lock(lock)))
        # Check the catalog schema before moving anything; synchronized catalogs
        # require a separate protocol and must not be modified by this organizer.
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=15)) as con:
            cleanup.schema(con)
            cleanup.check(con)
        if execute is None:
            execute = lambda: subprocess.run(['bash',str(body)],check=False,pass_fds=tuple(fds)).returncode
        body_rc = execute()
        counts = {}
        for path in receipt_paths(state):
            try:
                result = process_one(root,dropbox,db,runtime,path,output)
            except (ValueError,OSError,sqlite3.Error,KeyError,TypeError) as exc:
                result = {'classification':'deferred','receipt':str(path),'error':str(exc)}
            status = result['classification']; counts[status] = counts.get(status,0)+1
            if status != 'previously_completed': print('Relocation:',json.dumps(result,ensure_ascii=True,sort_keys=True),flush=True)
        print('Relocation summary:',json.dumps(counts,sort_keys=True),flush=True)
        # Pending evidence is an advisory, not a permanent organizer failure.
        return body_rc


def main():
    os.umask(0o077)
    if subprocess.check_output(['hostname','-s'], text=True).strip() != 'clevo':
        raise SystemExit('clevo only')
    home=Path.home(); state=Path(os.environ.get('XDG_STATE_HOME',home/'.local/state'))/'picture-frame'
    try:
        rc=run(home/'Pictures',home/'Dropbox',home/'Pictures/.frame.dropbox.db',state/'detection-runtime',state/'relocation-receipts',Path(__file__).with_name('organizer_body.bash'))
    except BlockingIOError:
        print('DEFER: organizer or catalog operation already running; no moves performed',flush=True); rc=0
    raise SystemExit(rc)

if __name__=='__main__': main()
