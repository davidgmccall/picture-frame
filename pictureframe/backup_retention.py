"""Private clevo retention: committed transaction backups and marked log-only runs.
Never prune baselines, releases, checkpoints, verification or unresolved attempts.
"""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import subprocess

DAY=86400
KEEP_BACKUPS=10
KEEP_RUNS=20
BACKUP_AGE=30*DAY
RUN_AGE=7*DAY
MAX_BACKUPS=5
MAX_RUNS=10
MAX_ENTRIES=100000


def private(p, directory=False):
    s=p.lstat()
    if (not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
            or s.st_uid!=os.getuid() or s.st_mode&0o077 or (not directory and s.st_nlink!=1)):
        raise ValueError('Unsafe retention path: '+str(p))
    return s


def exists(p): return os.path.lexists(p)


def children(p, pattern):
    if not exists(p):
        return []
    private(p,True)
    result=[]
    for c in sorted(p.iterdir()):
        if re.fullmatch(pattern,c.name):
            private(c,True); result.append(c)
        if len(result)>MAX_ENTRIES:
            raise ValueError('Retention inventory too large')
    return result


def read(p,limit=4*1024*1024):
    s=private(p)
    if s.st_size>limit:
        raise ValueError('Oversized retention record')
    with p.open('rb') as f: return json.load(f)


def syncdir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def write(p,value):
    if exists(p): private(p)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.retention-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(value,f,sort_keys=True); f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p); syncdir(p.parent)
    finally: Path(tmp).unlink(missing_ok=True)


@contextmanager
def lock(p):
    fd=os.open(p,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600)
    try:
        private(p); fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB); yield
    finally: os.close(fd)


def hash_file(p):
    private(p)
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def completed_backup(folder,kind):
    """Require matching durable intent and final post-commit result."""
    name='before-'+kind+'.db'; backup=folder/name
    if not exists(backup):
        return None
    try:
        s=private(backup); intent=read(folder/'intent.json'); result=read(folder/'result.json')
        expected=result['backup']
        if (intent['version']!=1 or result['version']!=1 or intent['apply_requested'] is not True
                or result['apply_requested'] is not True or intent['backup']!=expected
                or expected['path']!=str(backup) or not re.fullmatch('[0-9a-f]{64}',expected['sha256'])
                or any(exists(Path(str(backup)+x)) for x in ('-wal','-shm','-journal'))):
            return None
        if kind=='cleanup':
            n=result['deleted']
            if type(n) is not int or n<=0 or n!=len(intent['selected']) or result['after_count']!=intent['before_count']-n:
                return None
            if any(result[k]!=intent[k] for k in ('approved','selected','before_count')):
                return None
        else:
            if result['classification']!='reconciled' or result['applied'] is not True or intent['applied'] is not False:
                return None
            if any(intent[k]!=result[k] for k in ('id','source','destination')):
                return None
            latest=read(folder.parent/'latest.json')
            if latest['classification']!='reconciled' or latest['backup']!=expected:
                return None
        return (max(s.st_mtime,private(folder/'result.json').st_mtime,private(folder/'intent.json').st_mtime),backup,expected['sha256'],s.st_size)
    except (OSError,ValueError,KeyError,TypeError): return None


def verify(candidate):
    _,p,sha,size=candidate
    try: return private(p).st_size==size and hash_file(p)==sha
    except (OSError,ValueError): return False


def backups(folders,kind,now,apply):
    candidates=[]; protected=0; bytes_present=0
    for folder in folders:
        p=folder/('before-'+kind+'.db')
        if exists(p):
            bytes_present+=private(p).st_size
            item=completed_backup(folder,kind)
            if item: candidates.append(item)
            else: protected+=1
    candidates.sort(reverse=True)
    # Protect ten independently hash-verified newer backups, not just ten names.
    good=0; removable=[]
    for item in candidates:
        if good<KEEP_BACKUPS:
            if verify(item): good+=1
            continue
        if now-item[0]>=BACKUP_AGE and len(removable)<MAX_BACKUPS and verify(item): removable.append(item)
    removed=0
    if apply:
        for item in removable:
            _,p,sha,size=item
            if completed_backup(p.parent,kind)!=item or not verify(item):
                raise ValueError('Backup changed before retention')
            marker=p.parent/'retention-pruned.json'
            write(marker,dict(version=1,path=str(p),sha256=sha,bytes=size,planned=int(now),status='planned'))
            p.unlink(); syncdir(p.parent)
            write(marker,dict(version=1,path=str(p),sha256=sha,bytes=size,planned=int(now),status='pruned')); removed+=1
    return dict(completed=len(candidates),protected=protected,bytes_present=bytes_present,eligible=len(removable),removed=removed,eligible_bytes=sum(x[3] for x in removable))


def current_runs(state):
    """Never prune a workspace referenced by persisted recovery state."""
    out=set()
    for d in children(state/'detection-recovery','[0-9a-f]{24}'):
        if not exists(d/'state.json'):
            continue
        r=read(d/'state.json'); last=r['last_run']
        if r['version']!=1 or not isinstance(last,dict) or not isinstance(last.get('run'),str):
            raise ValueError('Unknown recovery state')
        out.add(last['run'])
    return out


def mark(runtime,report,now):
    if report.get('complete') is not True or report.get('inventory_scope') not in ('full','targeted'):
        return
    p=Path(report['run']); runs=runtime/'runs'
    if p.parent!=runs or not re.fullmatch('run-[A-Za-z0-9_-]+',p.name):
        raise ValueError('Unexpected recovery workspace')
    private(runs,True); private(p,True)
    marker=p/'retention-complete.json'
    if not exists(marker): write(marker,dict(version=1,run=str(p),completed=int(now),scope=report['inventory_scope']))


def log_tree(folder):
    """Strict allowlist; a backup, snapshot, unknown file or symlink protects the whole run."""
    files=[]; dirs=[]
    def scan(d,relative):
        private(d,True)
        for p in sorted(d.iterdir()):
            rel=relative+'/'+p.name if relative else p.name
            if re.fullmatch(r'index(?:/batch-\d{2})?|dimensions',rel):
                scan(p,rel); dirs.append(p)
            elif re.fullmatch(r'catchup\.log|bulk\.log|consume-\d+\.jsonl|retention-complete\.json',rel):
                private(p); files.append(p)
            else: raise ValueError('Unrecognized workspace artifact: '+rel)
    try: scan(folder,'')
    except (ValueError,OSError): return None
    return files,dirs


def workspaces(state,runtime,now,apply):
    active=current_runs(state); candidates=[]; protected=0
    for p in children(runtime/'runs','run-[A-Za-z0-9_-]+'):
        try:
            m=read(p/'retention-complete.json')
            if (m['version']!=1 or m['run']!=str(p) or type(m['completed']) is not int or m['scope'] not in ('full','targeted') or log_tree(p) is None):
                raise ValueError('Unverified run')
            candidates.append((m['completed'],p))
        except (OSError,ValueError,KeyError,TypeError): protected+=1
    candidates.sort(reverse=True)
    eligible=[p for age,p in candidates[KEEP_RUNS:] if now-age>=RUN_AGE and str(p) not in active][:MAX_RUNS]
    removed=0
    if apply:
        for p in eligible:
            tree=log_tree(p)
            if tree is None or str(p) in current_runs(state):
                raise ValueError('Workspace changed before retention')
            files,dirs=tree
            # Leave marker until last, so interruption leaves evidence or an unmarked retained directory.
            for f in files:
                if f.name!='retention-complete.json': f.unlink()
            for d in dirs: d.rmdir()
            (p/'retention-complete.json').unlink(); p.rmdir(); syncdir(p.parent); removed+=1
    return dict(marked_log_only=len(candidates),protected=protected,eligible=len(eligible),removed=removed)


def run(state,db,folder,*,apply=False,report=None,now=None):
    now=int(time.time() if now is None else now); runtime=state/'detection-runtime'
    private(state,True); private(runtime,True); private(runtime/'cron',True); private(folder,True)
    with ExitStack() as stack:
        for p in (runtime/'operation.lock',Path(str(db)+'.scan.lock'),Path(str(db)+'.sync-restore.lock')): stack.enter_context(lock(p))
        if report is not None and apply: mark(runtime,report,now)
        latest=folder/'latest.json'
        if apply and exists(latest):
            previous=read(latest)
            if previous['version']!=1 or type(previous['checked']) is not int:
                raise ValueError('Invalid retention state')
            if 0<=now-previous['checked']<DAY:
                return {'status':'daily_interval','checked':previous['checked']}
            if now<previous['checked']:
                raise ValueError('Retention clock moved backward')
        # Validate recovery references before any deletion. Record the daily budget
        # before pruning so an interrupted cycle cannot repeatedly spend it.
        current_runs(state)
        if apply: write(latest,dict(version=1,checked=now,apply=True,status='started'))
        cron=runtime/'cron'; auto=cron/'automatic-cleanup-v1'; relocation=state/'relocation-receipts'
        if exists(relocation): private(relocation,True)
        clean=children(auto,'cleanup-[0-9a-f]{24}')
        reloc=[a for k in children(relocation/'reconciliation-v1','[0-9a-f]{64}') for a in children(k,'attempt-[0-9a-f]{24}')]
        result=dict(version=1,checked=now,apply=apply,cleanup=backups(clean,'cleanup',now,apply),relocation=backups(reloc,'relocation',now,apply),workspaces=workspaces(state,runtime,now,apply))
        # These roots intentionally have no automatic removal policy in this release.
        result['protected_roots']={n:exists(p) for n,p in {'baselines':runtime/'baselines','bulk_backups':state/'detection-bulk-backups','verification':state/'verification','recovery_state':state/'detection-recovery'}.items()}
        if apply: write(latest,result)
        return result


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--apply',action='store_true'); p.add_argument('--recovery-report',type=Path); a=p.parse_args()
    os.umask(0o077)
    if subprocess.check_output(['hostname','-s'],text=True).strip()!='clevo':
        raise SystemExit('clevo only')
    home=Path.home(); state=Path(os.environ.get('XDG_STATE_HOME') or home/'.local/state')/'picture-frame'; folder=state/'detection-runtime/cron/retention-v1'
    report=None
    if a.recovery_report:
        private(a.recovery_report)
        with a.recovery_report.open() as f: found=[json.loads(line[len('Recovery cycle: '):]) for line in f if line.startswith('Recovery cycle: ')]
        if len(found)!=1:
            raise ValueError('Unexpected recovery report')
        report=found[0]
    try: result=run(state,(home/'Pictures/.frame.dropbox.db').resolve(strict=True),folder,apply=a.apply,report=report)
    except BlockingIOError: print('Retention deferred: catalog operation busy',flush=True); raise SystemExit(75)
    print('Retention:',json.dumps(result,sort_keys=True),flush=True)

if __name__=='__main__': main()
