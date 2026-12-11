"""Read-only checks around normal desktop startup; no guessed launcher or signals."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import subprocess
import time

from pictureframe import sync_activate as a, sync_activation_gate as gate
from pictureframe import sync_activation_preflight as p, sync_migration as m
from pictureframe import sync_production_cutover as c, sync_edits, sync_registry
from pictureframe import sync_messages as sm

HOSTS=('raspad','raspad5','framepi5')
require=a.require


def check_sources(root, hashes):
    for name,digest in hashes.items():
        f=root/name
        require(f.is_file() and not f.is_symlink() and m.sha(f)==digest,'Source mismatch: '+name)


def configuration(q,root):
    host=q['host']; final=q['activation']; old=q['recovery']; expected=q['committed']
    require(socket.gethostname()==host and host in HOSTS,'Wrong host')
    require(final['host']==host and final['stage']=='final' and final['authorized'] is True and final['catalog_unchanged'] is True,'No completed activation')
    require(final['plan_sha256']==old['plan_sha256']==expected['plan_sha256'],'Plan mismatch')
    backup=a.private_state(Path(final['backup']))
    require(backup.parent==c.gate._directory(),'Wrong activation backup location')
    catalog=Path(old['catalog_path']).resolve(strict=True); m.local(catalog)
    saved=a.private_state(Path(old['private_directory']))
    require(a.private_json(saved/'result.json')==old,'Recovery record changed')
    require(a.private_json(saved/'verified-original-commit.json')==expected,'Commit record changed')
    require(m.sha(a.private_file(saved/'committed-catalog.db'))==expected['catalog_sha256'],'Committed backup changed')
    m.sidecars(saved/'committed-catalog.db')
    if old['original_backup_found']:
        require(m.sha(a.private_file(saved/'recovery.db'))==expected['backup_sha256'],'Original backup changed')
        m.sidecars(saved/'recovery.db')
    prepared=a.private_json(backup/'prepared.json'); configured=a.private_json(backup/'configured.json')
    require(prepared['catalog']==str(catalog) and prepared['request_sha256']==configured['request_sha256'],'Activation records disagree')
    settings=None
    for name in a.NAMES:
        f=a.safe_ini(root,name)
        require(f.read_bytes()==a.private_file(backup/(name+'.proposed')).read_bytes(),'Active INI differs from authorized proposal: '+name)
        require(m.sha(a.private_file(backup/(name+'.original')))==old['ini_sha256'][name],'Original INI backup changed')
        settings=a.typed(root,name,host,catalog,old['proposal'])
    require(settings.enabled and settings.transfer_dir==final['transport'],'Wrong transport or disabled sync')
    require(a.private_json(gate.marker())==dict(version=2,identity=gate.identity(settings,catalog),plan_sha256=expected['plan_sha256']),'Activation marker mismatch')
    require(sync_edits.application_settings(dict(old['proposal'],SYNC_ENABLED=True),host,catalog)==settings,'Runtime gate rejected activation')
    c.fence_required()
    path=Path(settings.transfer_dir)
    require(path.is_dir() and not path.is_symlink() and m.sync_worker.filesystem_type(path)=='fuse.rclone','Wrong transport mount')
    return catalog,settings


def frame_process(root):
    found=[(pid,arg) for pid,name,arg in c.processes() if name=='picture-frame.py']
    require(len(found)==1,'Expected exactly one frame; found '+str(len(found)))
    pid,arg=found[0]; proc=Path('/proc')/str(pid)
    require(proc.stat().st_uid==os.geteuid(),'Frame belongs to another user')
    require((proc/'cwd'/arg).resolve(strict=True)==(root/'picture-frame.py').resolve(strict=True),'Frame uses different checkout')
    require((proc/'exe').resolve(strict=True).name.startswith('python'),'Frame is not Python')
    # /proc stat fields 3 onward follow the final closing parenthesis of comm.
    fields=(proc/'stat').read_text().rsplit(')',1)[1].split()
    require(fields[0] not in ('Z','X','T','t'),'Frame not running normally')
    return pid,fields[19]


def owns_worker_lock(pid,catalog):
    """Verify this exact process holds an exclusive flock on the catalog lock inode."""
    lock=Path(str(catalog)+'.sync-worker.lock')
    try: expected=lock.lstat()
    except FileNotFoundError: return False
    require(stat.S_ISREG(expected.st_mode),'Invalid worker lock file')
    proc=Path('/proc')/str(pid)
    for fd in (proc/'fd').iterdir():
        try:
            actual=fd.stat()
            if (actual.st_dev,actual.st_ino)!=(expected.st_dev,expected.st_ino): continue
            info=(proc/'fdinfo'/fd.name).read_text()
            for line in info.splitlines():
                if line.startswith('lock:') and re.search(r'\bFLOCK\s+ADVISORY\s+WRITE\s+',line): return True
        except (FileNotFoundError,ProcessLookupError): continue
    return False


def catalog_status(catalog,settings,expected):
    """Read one consistent snapshot. Do not hash a running mutable database."""
    with closing(m.open_read(catalog)) as conn:
        conn.execute('PRAGMA query_only=ON'); conn.execute('BEGIN')
        mode=conn.execute('PRAGMA journal_mode').fetchone()[0]
        require(mode in ('delete','wal'),'Unsupported active catalog journal mode: '+mode)
        require(conn.execute('PRAGMA quick_check').fetchall()==[('ok',)],'Catalog quick_check failed')
        require(conn.execute('PRAGMA foreign_key_check').fetchone() is None,'Foreign key violation')
        require(sync_registry.recipients(conn,settings)=={h:n for h,n in settings.hosts if h!=settings.hostname},'Registry changed')
        clock=conn.execute('SELECT counter FROM sync_logical_clock WHERE singleton=1').fetchone()[0]
        require(clock>=expected['logical_clock'],'Logical clock regressed')
        count=conn.execute('SELECT count(*) FROM sync_field_versions').fetchone()[0]
        require(count>=expected['field_versions'],'Field version count regressed')
        receipts=conn.execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0]
        routes={}
        for mid,sender,data,attempts,ack in conn.execute('SELECT message_id,sender,data,attempts,acknowledged FROM sync_message_outbox'):
            body=sm.decode_message(data); dest=body['recipient']
            require(mid==body['id'] and sender==body['sender']==settings.hostname and dest!=sender and dict(settings.hosts).get(dest)==body['catalog'] and attempts>=0 and ack in (0,1),'Invalid outbox row')
            route=routes.setdefault(dest,dict(total=0,pending=0,acknowledged=0,attempts=0))
            route['total']+=1; route['pending']+=1-ack; route['acknowledged']+=ack; route['attempts']+=attempts
        require(sum(v['total'] for v in routes.values())>=expected['outbox_messages'],'Original outbox messages missing')
        return dict(logical_clock=clock,field_versions=count,receipts=receipts,routes=routes,quick_check='ok',journal_mode=mode)


def log_path(root,host):
    from envconfigparser import EnvConfigParser
    parser=EnvConfigParser(); require(bool(parser.read(str(root/'picture-frame.ini'))),'Missing frame INI')
    raw=parser[host].get('LOG_FILE')
    if not isinstance(raw,str) or not raw or not Path(raw).is_absolute(): return None
    return Path(raw)


def log_checkpoint(path):
    if path is None: return dict(path=None,status='unavailable')
    try:
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC),'rb') as stream:
            info=os.fstat(stream.fileno()); require(stat.S_ISREG(info.st_mode),'Log is not regular')
            pos=max(0,info.st_size-256); stream.seek(pos); tail=stream.read(256)
            return dict(path=str(path),status='present',dev=info.st_dev,ino=info.st_ino,size=info.st_size,tail_sha256=hashlib.sha256(tail).hexdigest())
    except FileNotFoundError: return dict(path=str(path),status='missing')
    except (OSError,ValueError): return dict(path=str(path),status='unavailable')


def log_delta(checkpoint):
    """Only report counts, not potentially sensitive log lines. Bounded read."""
    path=checkpoint.get('path')
    if not path or checkpoint['status']=='unavailable': return dict(status='unavailable')
    try:
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC),'rb') as stream:
            info=os.fstat(stream.fileno()); require(stat.S_ISREG(info.st_mode),'Log is not regular')
            start=0
            if checkpoint['status']=='present' and (info.st_dev,info.st_ino)==(checkpoint['dev'],checkpoint['ino']) and info.st_size>=checkpoint['size']:
                stream.seek(max(0,checkpoint['size']-256)); prior=stream.read(min(256,checkpoint['size']))
                if hashlib.sha256(prior).hexdigest()==checkpoint['tail_sha256']: start=checkpoint['size']
            end=info.st_size; limit=1024*1024
            truncated=end-start>limit; stream.seek(max(start,end-limit)); data=stream.read(limit).decode('utf-8','replace')
            patterns={'database_lock':r'database (?:table )?is locked|SQLITE_BUSY|SQLITE_LOCKED','sync_deferred':r'Synchronization deferred:','traceback':r'Traceback \(most recent call last\):','startup_failure':r'TclError|activation not authorized|LegacySyncBlocked|(?:ModuleNotFoundError|ImportError):'}
            return dict(status='partial' if truncated else 'observed',bytes=len(data.encode('utf-8')),**{k:len(re.findall(v,data,re.I)) for k,v in patterns.items()})
    except (OSError,ValueError): return dict(status='unavailable')


def execute(q,stage):
    root=Path(q['checkout']).resolve(strict=True); check_sources(root,q['source_sha256'])
    host=q['host']; catalog,settings=configuration(q,root); expected=q['committed']
    if stage=='prepare':
        with c.scanner_guard(catalog),c.restore.restore_guard(catalog):
            c.quiet(); pending=p.verify_catalog(catalog,expected,dict(settings.hosts))
            require(pending==q['recovery']['pending_by_recipient'],'Baseline pending routes changed')
            c.imports(Path(settings.transfer_dir).parent,q['imports'])
            token=(Path(settings.transfer_dir)/'activation-probe.json').read_bytes()
            require(json.loads(token)['plan_sha256']==expected['plan_sha256'],'Probe plan differs')
            a.check_transport(Path(settings.transfer_dir),token)
            c.quiet(); c.fence_required()
            require(m.sha(catalog)==expected['catalog_sha256'],'Catalog changed during preflight')
            return dict(host=host,stage=stage,ready=True,stopped=True,catalog_sha256=expected['catalog_sha256'],pending=pending,log=log_checkpoint(log_path(root,host)))
    require(stage=='verify','Unknown stage'); before=q['prepared']
    require(before['host']==host and before['ready'] is True and before['stopped'] is True and before['catalog_sha256']==expected['catalog_sha256'],'Invalid startup preflight')
    # Bounded retry for startup, worker acquisition, and transient SQLite contention.
    deadline=time.monotonic()+90
    while True:
        try:
            identity=frame_process(root); require(owns_worker_lock(identity[0],catalog),'Frame does not hold worker lock')
            result=catalog_status(catalog,settings,expected)
            time.sleep(3)
            require(frame_process(root)==identity and owns_worker_lock(identity[0],catalog),'Frame or worker changed during observation')
            c.fence_required(); break
        except (OSError,ValueError,sqlite3.OperationalError) as exc:
            if time.monotonic()>=deadline:
                raise RuntimeError('Startup health verification failed: '+str(exc)) from None
            time.sleep(2)
    return dict(host=host,stage=stage,pid=identity[0],worker_lock_owned=True,legacy_fence_active=True,catalog=result,log=log_delta(before['log']))


def rpc(q,stage):
    host=q['host']; require(host in HOSTS,'Unexpected host')
    if host==socket.gethostname(): return execute(q,stage)
    code=('import os,sys,json,hashlib\nfrom pathlib import Path\nos.umask(0o077)\nq=json.loads('+repr(json.dumps(q,separators=(',',':')))+')\n'
          'root=Path(q["checkout"]).resolve(strict=True)\nfor n,d in q["source_sha256"].items():\n if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise SystemExit("source mismatch: "+n)\n'
          'sys.path.insert(0,str(root))\nfrom pictureframe.sync_startup_check import execute\nraw=json.dumps(execute(q,'+repr(stage)+'),sort_keys=True).encode()\nsys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+host,'python3 -B -']
    print(datetime.now().astimezone().isoformat(),' '.join(argv),stage,flush=True)
    result=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=180)
    digest,sep,raw=result.stdout.partition(b'\n'); require(sep and digest==hashlib.sha256(raw).hexdigest().encode(),'Remote result checksum mismatch')
    return json.loads(raw)


def coordinate(requests,output,stage,*,call=rpc):
    require(set(requests)==set(HOSTS),'Wrong online roster'); a.private_state(output.parent)
    output.mkdir(mode=0o700,exist_ok=False); results={}
    for host in HOSTS:
        value=call(requests[host],stage)
        require(value['host']==host and value['stage']==stage,'Wrong host result')
        require(value.get('ready') is True if stage=='prepare' else value.get('worker_lock_owned') is True,'Health check failed')
        c.durable_json(output/(host+'.json'),value); results[host]=value
        print('PASS:',host,stage,flush=True)
    c.durable_json(output/'summary.json',results)
    return results
