"""Explicit, fail-closed migration. The coordinator is not a distributed transaction."""
from contextlib import closing, contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import time

from pictureframe import sync_baseline as b, sync_migration as m, sync_reconcile as r
from pictureframe import sync_cutover_preflight as p, sync_interlock as gate
from pictureframe import sync_orientation_audit as a, sync_restore as restore


def durable_json(path, data):
    # Recovery records may contain private paths and edit intents.
    # Do not depend on the caller's process umask for confidentiality.
    with open(path, 'x', encoding='utf-8',
              opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        json.dump(data, stream, sort_keys=True, indent=2)
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    sync_dir(path.parent)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def read_json(path):
    return json.loads(path.read_bytes())


def processes():
    """Match actual script arguments, not grep or a shell command string."""
    found = []
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal() or int(proc.name) == os.getpid(): continue
        try:
            args = [os.fsdecode(x) for x in (proc/'cmdline').read_bytes().split(b'\0') if x]
            for arg in args:
                name = Path(arg).name
                if name in ('picture-frame.py','picturesDB5.py','sync_framepi5.bash'):
                    found.append((int(proc.name), name, arg)); break
        except (FileNotFoundError, ProcessLookupError, PermissionError): continue
    return found


def quiet():
    if processes():
        raise RuntimeError('A frame, scanner or photo synchronization process is running')


def stop_frame(checkout):
    found = processes()
    if any(n != 'picture-frame.py' for _,n,_ in found):
        raise RuntimeError('Scanner or photo synchronization is active; do not interrupt it')
    if len(found)>1:
        raise RuntimeError('Multiple frame processes; stop them manually')
    for pid, _, arg in found:
        proc=Path('/proc')/str(pid)
        # Linux pidfd prevents signaling a recycled PID. Refuse other users or other checkouts.
        with closing_pidfd(pid) as fd:
            if proc.stat().st_uid!=os.geteuid():
                raise RuntimeError('Frame process belongs to another user')
            if not any(x[0]==pid and x[1]=='picture-frame.py' and x[2]==arg for x in processes()):
                raise RuntimeError('Process identity changed')
            script=(proc/'cwd'/arg).resolve(strict=True)
            if script != (checkout/'picture-frame.py').resolve(strict=True):
                raise RuntimeError('Frame process uses a different checkout')
            if not (proc/'exe').resolve(strict=True).name.startswith('python'):
                raise RuntimeError('Not a Python frame process')
            signal.pidfd_send_signal(fd, signal.SIGTERM)
    deadline=time.monotonic()+30
    while processes():
        if time.monotonic()>=deadline:
            raise RuntimeError('Frame did not stop or was restarted by supervisor')
        time.sleep(.25)
    # Allow an immediate automatic restart to become visible.
    time.sleep(2); quiet()


@contextmanager
def closing_pidfd(pid):
    fd=os.pidfd_open(pid)
    try: yield fd
    finally: os.close(fd)


@contextmanager
def scanner_guard(catalog):
    fd=os.open(str(catalog.resolve(strict=True))+'.scan.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('Invalid scanner lock')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally: os.close(fd)


def fence_required():
    if not gate._blocked(gate._directory()):
        raise RuntimeError('Legacy fence missing')


def imports(transfer, expected, output=None):
    if m.sync_worker.filesystem_type(transfer)!='fuse.rclone':
        raise ValueError('Transfer mount changed')
    if m.import_names(transfer)!=sorted(expected):
        raise ValueError('Legacy import manifest changed')
    for i,(name,item) in enumerate(sorted(expected.items())):
        src=transfer/name; m.sidecars(src)
        if output is not None:
            target=output/f'import-{i:06d}.db'
            if m.snapshot_transfer(src,target)!=item['sha256'] or m.metadata(target)!=item['rows']:
                raise ValueError('Legacy import content changed')
            with target.open('rb') as stream: os.fsync(stream.fileno())
        elif not stat.S_ISREG(src.lstat().st_mode) or m.sha(src)!=item['sha256']:
            raise ValueError('Legacy import content changed')
        m.sidecars(src)
    if m.import_names(transfer)!=sorted(expected):
        raise ValueError('Legacy import manifest changed')


def identity(request):
    host=request['host']; checkout=Path(request['checkout']).resolve(strict=True)
    if host not in r.HOSTS or socket.gethostname()!=host:
        raise ValueError('Wrong host')
    for name,digest in request['source_sha256'].items():
        if m.sha(checkout/name)!=digest:
            raise ValueError('Installed source mismatch: '+name)
    catalog,transfer,photos=p.config(checkout,host)
    m.local(catalog); m.local(photos)
    if catalog.name!=request['roster'][host] or request['evidence']['host']!=host:
        raise ValueError('Route mismatch')
    output=Path(request['output']).absolute(); m.local(output.parent)
    return checkout,catalog,transfer,photos,output


def request_digest(request):
    return r.digest(json.dumps(request,sort_keys=True,separators=(',',':')).encode())


def result(request, stage, **kw):
    return dict(host=request['host'],plan_sha256=request['plan_sha256'],request_sha256=request_digest(request),stage=stage,activation_ready=False,**kw)


def matching(path, request, stage):
    data=read_json(path)
    if data['stage']!=stage or data['request_sha256']!=request_digest(request):
        raise ValueError('Stage identity mismatch')
    return data


def backup_locked(catalog, output, expected):
    """Byte-identical recovery copy while SQLite excludes other writers."""
    target=output/'recovery.db'
    m.sidecars(catalog)
    with closing(sqlite3.connect(catalog.as_uri()+'?mode=rw',uri=True,timeout=0)) as conn:
        if conn.execute('PRAGMA journal_mode').fetchone()[0]!='delete':
            raise ValueError('Not DELETE mode')
        conn.execute('BEGIN IMMEDIATE')
        try:
            quiet(); fence_required(); m.sidecars(catalog)
            digest=m.sha(catalog)
            with catalog.open('rb') as src, target.open('xb') as dest:
                import shutil
                shutil.copyfileobj(src,dest); dest.flush(); os.fsync(dest.fileno())
            if m.sha(target)!=digest or m.sha(catalog)!=digest or m.metadata(target)!=expected:
                raise ValueError('Backup or metadata changed')
        finally: conn.rollback()
    sync_dir(output)
    return digest


def verify_photos(photos,evidence):
    for path,old in sorted(evidence['photos'].items()):
        if a.photo(photos,path)!=old:
            raise ValueError('Photo evidence changed')


def execute(request, stage):
    checkout,catalog,transfer,photos,output=identity(request)
    host=request['host']; digest=request['plan_sha256']; report=request['reports'][host]
    if stage=='check':
        if gate._blocked(gate._directory()) or output.exists():
            raise RuntimeError('Existing cutover state; recovery review required')
        if any(n != 'picture-frame.py' for _,n,_ in processes()):
            raise RuntimeError('Scanner or photo synchronization active')
        with closing(m.open_read(catalog)) as conn:
            if conn.execute('PRAGMA journal_mode').fetchone()[0]!='delete':
                raise ValueError('Not DELETE mode')
        imports(transfer,report['imports'])
        return result(request,stage)
    if stage=='stop':
        output.mkdir(mode=0o700,exist_ok=False); sync_dir(output.parent)
        durable_json(output/'intent.json',result(request,'intent',catalog=str(catalog)))
        stop_frame(checkout)
        with scanner_guard(catalog), restore.restore_guard(catalog):
            quiet(); gate.block_legacy(); quiet()
        data=result(request,stage,legacy_fence_active=True)
        durable_json(output/'stopped.json',data); return data
    matching(output/'stopped.json',request,'stop')
    if not output.is_dir() or output.is_symlink():
        raise ValueError('Unsafe output directory')
    with scanner_guard(catalog), restore.restore_guard(catalog):
        fence_required(); quiet()
        if stage=='prepare':
            if (output/'prepared.json').exists():
                raise ValueError('Already prepared')
            backup=backup_locked(catalog,output,report['local_rows'])
            imports(transfer,report['imports'],output)
            verify_photos(photos,request['evidence'])
            imports(transfer,report['imports']); quiet(); fence_required()
            if m.sha(catalog)!=backup:
                raise ValueError('Catalog changed after recovery backup')
            data=result(request,stage,backup_sha256=backup,photo_paths_checked=len(request['evidence']['photos']),legacy_fence_active=True)
            durable_json(output/'prepared.json',data); return data
        if stage!='commit':
            raise ValueError('Unknown stage')
        prepared=matching(output/'prepared.json',request,'prepare')
        if (output/'commit-intent.json').exists():
            raise RuntimeError('Commit already attempted; inspect recovery records')
        if m.sha(output/'recovery.db')!=prepared['backup_sha256']:
            raise ValueError('Recovery backup changed')
        verify_photos(photos,request['evidence'])
        imports(transfer,report['imports']); quiet()
        m.sidecars(catalog)
        durable_json(output/'commit-intent.json',result(request,'commit-intent',backup_sha256=prepared['backup_sha256']))
        def before():
            quiet(); fence_required()
            if m.sha(catalog)!=prepared['backup_sha256']:
                raise ValueError('Catalog changed since preparation')
        def checkpoint():
            quiet(); fence_required()
        with closing(sqlite3.connect(catalog.as_uri()+'?mode=rw',uri=True,timeout=0)) as conn:
            outcome=b._apply(conn,host,request['plan'],request['reports'],request['roster'],digest,precondition=before,checkpoint=checkpoint)
        with closing(m.open_read(catalog)) as conn:
            if conn.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise ValueError('Post-commit integrity failed')
            if conn.execute('SELECT hostname,catalog FROM sync_registry_identity').fetchall()!=[(host,catalog.name)]:
                raise ValueError('Post-commit identity mismatch')
            if conn.execute('SELECT count(*) FROM sync_field_versions').fetchone()[0]!=outcome['field_versions'] or conn.execute('SELECT count(*) FROM sync_message_outbox').fetchone()[0]!=outcome['outbox_messages']:
                raise ValueError('Post-commit count mismatch')
        quiet(); fence_required()
        # A crash after COMMIT but before this record is ambiguous; never retry automatically.
        data=result(request,stage,**outcome,backup_sha256=prepared['backup_sha256'],catalog_sha256=m.sha(catalog),legacy_fence_active=True,production_modified=True)
        durable_json(output/'committed.json',data); return data


def rpc(request,stage):
    host=request['host']
    if host not in r.HOSTS:
        raise ValueError('Unexpected host')
    if host==socket.gethostname(): return execute(request,stage)
    # Validate code before import, keep inventory and plan off command line.
    code=('import os,sys,json,hashlib\nfrom pathlib import Path\nos.umask(0o077)\n'
          'q=json.loads('+repr(json.dumps(request,separators=(',',':')))+')\n'
          'try:\n'
          ' root=Path(q["checkout"]).resolve(strict=True)\n'
          ' for n,d in q["source_sha256"].items():\n'
          '  if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise ValueError("source mismatch")\n'
          ' sys.path.insert(0,str(root))\n'
          ' from pictureframe.sync_production_cutover import execute\n'
          ' v=execute(q,'+repr(stage)+')\n'
          ' raw=json.dumps(v,sort_keys=True).encode()\n'
          ' sys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n'
          'except Exception as e:\n'
          ' raise SystemExit("Cutover stopped: "+type(e).__name__) from None\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+host,'python3 -B -']
    print(datetime.now().astimezone().isoformat(), ' '.join(argv),stage,flush=True)
    proc=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=1800)
    header,sep,raw=proc.stdout.partition(b'\n')
    if not sep or header!=r.digest(raw).encode():
        raise ValueError('Remote response checksum mismatch')
    return json.loads(raw)


def coordinate(requests, output, *, call=rpc):
    if set(requests)!=set(r.HOSTS):
        raise ValueError('Unexpected host roster')
    m.local(output.parent)
    output.mkdir(mode=0o700,exist_ok=False); sync_dir(output.parent)
    results={}
    for stage in ('check','stop','prepare','commit'):
        results[stage]={}
        for host in r.HOSTS:
            request=requests[host]
            durable_json(output/f'{stage}-{host}-intent.json',result(request,stage+'-intent'))
            value=call(request,stage)
            if any(value.get(k)!=v for k,v in result(request,stage).items()):
                raise ValueError('Response identity mismatch')
            durable_json(output/f'{stage}-{host}.json',value)
            results[stage][host]=value
            if stage in ('stop','prepare','commit') and value.get('legacy_fence_active') is not True:
                raise ValueError('Host did not confirm fence')
            print('PASS:',host,stage,flush=True)
    if sum(v['outbox_messages'] for v in results['commit'].values())!=sum(len(v) for v in requests[r.HOSTS[0]]['plan']['deferred'].values()):
        raise ValueError('Deferred fan-out count mismatch; commits require review')
    durable_json(output/'summary.json',results['commit'])
    return results['commit']
