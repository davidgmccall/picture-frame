"""Bounded legacy cleanup after sustained, independently refreshed absence.

Absence cannot prove that a differently named file was not moved. Camera Uploads
is intentionally excluded, as are ambiguous names and unsettled sync inventories.
"""
from contextlib import ExitStack, closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time
import tempfile

try:
    from . import missing_file_audit as audit, missing_file_cleanup as cleanup, scheduled_missing_audit as scheduled
except ImportError:
    import missing_file_audit as audit
    import missing_file_cleanup as cleanup
    import scheduled_missing_audit as scheduled

DAY = 86400
AGE = 7 * DAY
INTERVAL = DAY
MAX_GAP = 2 * DAY
MIN_SAMPLES = 3
MAX_REMOVE = 10
MAX_CANDIDATES = 20
# Any uncertain storage condition halts automatic removal of every row.
SAFE_CLASSES = {'present', 'remote_absent_candidate', 'possible_move_or_duplicate'}


def identity(root, dropbox, db):
    s = db.stat()
    return json.loads(json.dumps([str(db.resolve(strict=True)), s.st_dev, s.st_ino,
        audit.directory_identity(root), audit.directory_identity(dropbox),
        {n: audit.anchor_mapping(root, dropbox, n) for n in audit.MAPPINGS}]))


def load(folder):
    p = folder/'observations.json'
    if not os.path.lexists(p):
        return None
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'r') as f:
        s = os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1 or s.st_mode & 0o077 or s.st_size > 1024*1024:
            raise ValueError('Unsafe observation state')
        value = json.load(f)
    if not isinstance(value, dict) or value.get('version') != 1 or type(value.get('checked')) is not int or not isinstance(value.get('entries'), list):
        raise ValueError('Invalid observation state')
    for e in value['entries']:
        if (set(e) != {'key','fingerprint','first','last','samples'} or not isinstance(e['key'],list) or len(e['key']) != 3
                or type(e['key'][0]) is not int or not isinstance(e['key'][1],str) or e['key'][2] not in (0,1)
                or not isinstance(e['fingerprint'],str) or len(e['fingerprint']) != 64
                or any(type(e[k]) is not int for k in ('first','last','samples'))
                or not 0 <= e['first'] <= e['last'] <= value['checked'] or not 1 <= e['samples'] <= 100000):
            raise ValueError('Invalid observation entry')
    if len(value['entries']) > MAX_CANDIDATES or len({tuple(e['key']) for e in value['entries']}) != len(value['entries']):
        raise ValueError('Invalid observation count')
    return value


def save(folder, state):
    # Reuse the tested atomic report publication protocol under a private subdir.
    p = folder/'observations.json'
    if os.path.lexists(p): load(folder)
    fd, name = tempfile.mkstemp(dir=folder, prefix='.observations-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(state,f,sort_keys=True); f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(name,p)
        d=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(d)
        finally: os.close(d)
    finally: Path(name).unlink(missing_ok=True)


def fingerprint(conn, key):
    row_id, path, show = key
    row = conn.execute('SELECT * FROM pictures WHERE id=? AND path=? AND show=?', key).fetchone()
    if row is None:
        raise ValueError('Catalog row changed during observation')
    data = (row, conn.execute('SELECT * FROM people WHERE picture_id=? ORDER BY rowid',(row_id,)).fetchall(),
            conn.execute('SELECT * FROM text_keeps WHERE path=? ORDER BY rowid',(path,)).fetchall())
    return hashlib.sha256(repr(data).encode('utf-8')).hexdigest()


def eligible(root, dropbox, rows, counts, exceptions, inventories):
    """Require all accessible mapped catalog files to agree with remote listings."""
    if not rows or set(counts)-SAFE_CLASSES or sum(counts.values())!=len(rows):
        return None
    candidates = [r for r in exceptions if r['classification']=='remote_absent_candidate']
    if len(candidates)>MAX_CANDIDATES or len(exceptions)>MAX_CANDIDATES or len(exceptions)*1000>len(rows):
        return None
    if not candidates:
        return []
    if set(inventories)!=set(audit.REMOTE_ROOTS) or not all(inventories.values()):
        return None
    excluded = {r['id'] for r in exceptions}
    if len(excluded)!=len(exceptions) or not {(r['id'],r['path'],r['show']) for r in exceptions} <= set(rows):
        return None
    anchors = {n:audit.anchor_mapping(root,dropbox,n) for n in audit.MAPPINGS}
    for row_id,path,_ in rows:
        if row_id in excluded:
            continue
        try: name,*rest=audit.parts(path)
        except ValueError: return None
        if not rest or name not in anchors or anchors[name] is None:
            return None
        ns,prefix=audit.MAPPINGS[name]; remote='/'.join(([prefix] if prefix else [])+rest)
        match=inventories[ns].get(remote.casefold())
        if match is None or match[0]!=remote or audit.probe(root,path)!='present':
            return None
        try:
            if (root/path).stat().st_size!=match[1]:
                return None
        except OSError: return None
    # Never delete Camera Uploads automatically, even if its basename vanished.
    return sorted((r['id'],r['path'],r['show']) for r in candidates
                  if r['local_state']=='missing' and r['namespace']==audit.PICTURES)


def advance(old, ident, now, fingerprints, remote_counts):
    state = dict(version=1,identity=ident,checked=now,remote_counts=remote_counts,entries=[])
    if fingerprints is None:
        return state, []
    prior = {}
    if old and old.get('identity')==ident and 0 <= now-old['checked'] <= MAX_GAP:
        prev_counts=old.get('remote_counts')
        if isinstance(prev_counts,dict) and remote_counts and all(type(prev_counts.get(n)) is int and remote_counts[n]*100>=prev_counts[n]*95 for n in audit.REMOTE_ROOTS):
            prior={tuple(e['key']):e for e in old['entries']}
    ready=[]
    for key,fp in sorted(fingerprints.items()):
        p=prior.get(key)
        if not p or p['fingerprint']!=fp:
            p=dict(key=list(key),fingerprint=fp,first=now,last=now,samples=1)
        elif now-p['last']>=INTERVAL:
            p=dict(p,last=now,samples=min(100000,p['samples']+1))
        state['entries'].append(p)
        if now-p['first']>=AGE and p['samples']>=MIN_SAMPLES: ready.append(key)
    return state,ready[:MAX_REMOVE]


def run(root,dropbox,db,runtime,folder,audit_folder,*,observe_only=False,clock=time.time):
    db=db.resolve(strict=True)
    if not runtime.is_dir() or runtime.is_symlink():
        raise ValueError('Detection runtime unavailable')
    scheduled.private_dir(folder)
    with ExitStack() as stack:
        for p in (runtime/'operation.lock',Path(str(db)+'.scan.lock'),Path(str(db)+'.sync-restore.lock')):
            stack.enter_context(cleanup.lock(p))
        old=load(folder)
        ident=identity(root,dropbox,db)
        inventories={}
        try:
            report=scheduled.run(root,dropbox,db,audit_folder,inventory_observer=inventories.update)
            now=int(clock())
            fingerprints=None
            if not report['sync_history']:
                with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=15)) as conn:
                    conn.execute('BEGIN'); cleanup.schema(conn); cleanup.check(conn)
                    rows=conn.execute('SELECT id,path,show FROM pictures ORDER BY id').fetchall()
                    keys=eligible(root,dropbox,rows,report['counts'],report['exceptions'],inventories)
                    if keys is not None: fingerprints={k:fingerprint(conn,k) for k in keys}
            if ident!=identity(root,dropbox,db):
                raise ValueError('Catalog or storage identity changed')
            state,ready=advance(old,ident,now,fingerprints,report['remote_counts'])
            summary=dict(observed=len(state['entries']),eligible=len(ready),deleted=0,observe_only=observe_only)
            if observe_only:
                print('Automatic cleanup:',json.dumps(summary,sort_keys=True),flush=True); return summary
            save(folder,state)
            if ready:
                def guard(conn, inv, rows, counts, exceptions, active):
                    if identity(root,dropbox,db)!=ident:
                        raise ValueError('Storage identity changed')
                    current=eligible(root,dropbox,rows,counts,exceptions,inv)
                    if current is None or not active <= set(current) or any(fingerprint(conn,k)!=fingerprints[k] for k in active):
                        raise ValueError('Fresh evidence differs; no automatic removal')
                    if any(len(inv[n])*100<report['remote_counts'][n]*95 for n in audit.REMOTE_ROOTS):
                        raise ValueError('Remote listing shrank; no automatic removal')
                output=folder/('cleanup-'+os.urandom(12).hex())
                result=cleanup.cleanup(root,dropbox,db,runtime,report,[dict(zip(('id','path','show'),k)) for k in ready],output,apply=True,_locks_held=True,_guard=guard)
                summary.update(deleted=result['deleted'],result=str(output/'result.json'))
                state['entries']=[e for e in state['entries'] if tuple(e['key']) not in ready]
                save(folder,state)
            print('Automatic cleanup:',json.dumps(summary,sort_keys=True),flush=True)
            return summary
        except Exception:
            # A failed observation breaks the chain; retain verified cleanup backups.
            if not observe_only: save(folder,dict(version=1,identity=ident,checked=int(clock()),remote_counts=None,entries=[]))
            raise


def main():
    import argparse
    import subprocess
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--observe-only',action='store_true'); args=parser.parse_args()
    os.umask(0o077)
    if subprocess.check_output(['hostname','-s'],text=True).strip()!='clevo':
        raise SystemExit('clevo only')
    home=Path.home(); runtime=Path(os.environ.get('XDG_STATE_HOME') or home/'.local/state')/'picture-frame/detection-runtime'
    try: run(home/'Pictures',home/'Dropbox',home/'Pictures/.frame.dropbox.db',runtime,runtime/'cron/automatic-cleanup-v1',runtime/'cron/missing-audit-v1',observe_only=args.observe_only)
    except BlockingIOError: raise SystemExit(75)

if __name__=='__main__': main()
