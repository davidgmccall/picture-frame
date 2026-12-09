"""Read-only verification of a committed baseline; prepare disabled INI proposals."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

from pictureframe import sync_production_cutover as c, sync_migration as m
from pictureframe import sync_reconcile as r, sync_registry as sr
from pictureframe import sync_messages as sm, sync_restore as restore
from pictureframe import sync_edits


def require(condition, message):
    if not condition:
        raise ValueError(message)


def proposed_settings(host, catalog, roster, transfer, digest):
    require(len(digest)==64 and all(x in '0123456789abcdef' for x in digest), 'Invalid plan digest')
    path=transfer/('picture-frame-sync-v2-'+digest[:16])
    require(not os.path.lexists(path), 'Proposed transport directory already exists; review required')
    values={'SYNC_ENABLED':False,'SYNC_HOSTS':sorted([h,n] for h,n in roster.items()),
            'SYNC_TRANSFER_DIR':str(path),'SYNC_RETRY_SECONDS':30,'SYNC_BATCH_SIZE':32}
    settings=sr.load_settings(dict(values,SYNC_ENABLED=True),hostname=host,catalog=catalog.name)
    require(dict(settings.hosts)==roster,'Proposed roster mismatch')
    return values


def verify_catalog(catalog, expected, roster):
    require(m.sha(catalog)==expected['catalog_sha256'],'Committed catalog checksum changed')
    m.sidecars(catalog)
    with closing(m.open_read(catalog)) as conn:
        conn.execute('PRAGMA query_only=ON')
        require(conn.execute('PRAGMA journal_mode').fetchone()[0]=='delete','Catalog not DELETE mode')
        require(conn.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'Catalog integrity failed')
        require(conn.execute('PRAGMA foreign_key_check').fetchone() is None,'Foreign key violation')
        require(conn.execute('SELECT hostname,catalog FROM sync_registry_identity').fetchall()==[(expected['host'],catalog.name)],'Catalog identity mismatch')
        require(dict(conn.execute('SELECT hostname,catalog FROM sync_host_registry'))=={h:n for h,n in roster.items() if h!=expected['host']},'Persisted roster mismatch')
        require(conn.execute('SELECT singleton,counter FROM sync_logical_clock').fetchall()==[(1,expected['logical_clock'])], 'Logical clock changed')
        require(conn.execute('SELECT count(*) FROM sync_field_versions').fetchone()[0]==expected['field_versions'],'Field version count mismatch')
        require(conn.execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0]==0,'Unexpected receipts before activation')
        pending={}
        for mid,sender,data,attempts,ack in conn.execute('SELECT message_id,sender,data,attempts,acknowledged FROM sync_message_outbox'):
            msg=sm.decode_message(data)
            dest=msg['recipient']
            require(msg['id']==mid and msg['sender']==sender==expected['host'] and dest!=sender and dest in roster and msg['catalog']==roster[dest] and msg['version']==2 and msg['logical_clock']==1 and attempts==ack==0,'Invalid baseline outbox message')
            pending[dest]=pending.get(dest,0)+1
        require(sum(pending.values())==expected['outbox_messages'],'Outbox count mismatch')
    m.sidecars(catalog)
    require(m.sha(catalog)==expected['catalog_sha256'],'Catalog changed during verification')
    return pending


def execute(request):
    host=request['host']; expected=request['committed']; roster=request['roster']
    require(host in r.HOSTS and socket.gethostname()==host and expected['host']==host,'Wrong host')
    root=Path(request['checkout']).resolve(strict=True)
    for name,digest in request['source_sha256'].items():
        require(m.sha(root/name)==digest,'Installed source mismatch: '+name)
    require(sync_edits._APPLICATION_ACTIVATION_READY is False,'Application activation gate is open')
    catalog,transfer,photos=c.p.config(root,host)
    m.local(catalog); m.local(photos)
    require(catalog.name==roster[host],'Configured catalog route mismatch')
    recovery=Path(request['cutover_dir']); m.local(recovery)
    require(recovery.is_dir() and not recovery.is_symlink(),'Invalid recovery directory')
    require(c.read_json(recovery/'committed.json')==expected,'Host commit record mismatch')
    intent=c.read_json(recovery/'intent.json')
    require(intent['catalog']==str(catalog) and intent['request_sha256']==expected['request_sha256'] and intent['plan_sha256']==expected['plan_sha256'],'Host cutover intent mismatch')
    require(c.read_json(recovery/'prepared.json')['backup_sha256']==expected['backup_sha256'],'Prepared backup record mismatch')
    backup=recovery/'recovery.db'; m.sidecars(backup)
    require(backup.is_file() and not backup.is_symlink() and m.sha(backup)==expected['backup_sha256'],'Recovery checksum mismatch')
    with c.scanner_guard(catalog),restore.restore_guard(catalog):
        c.quiet(); c.fence_required()
        pending=verify_catalog(catalog,expected,roster)
        c.imports(transfer,request['imports'])
        values=proposed_settings(host,catalog,roster,transfer,expected['plan_sha256'])
        ini_hashes={name:m.sha(root/name) for name in ('picture-frame.ini','picturesDB5.ini')}
        require(c.p.config(root,host)==(catalog,transfer,photos),'Configuration changed')
        require(all(m.sha(root/n)==d for n,d in ini_hashes.items()),'INI changed during verification')
        c.quiet(); c.fence_required()
        require(m.sha(catalog)==expected['catalog_sha256'],'Catalog changed after verification')
    return dict(host=host,plan_sha256=expected['plan_sha256'],catalog_sha256=expected['catalog_sha256'],backup_sha256=expected['backup_sha256'],field_versions=expected['field_versions'],logical_clock=expected['logical_clock'],pending_by_recipient=pending,legacy_fence_active=True,activation_ready=False,production_modified=False,ini_sha256=ini_hashes,proposal=values)


def rpc(request):
    host=request['host']; require(host in r.HOSTS,'Unexpected host')
    if host==socket.gethostname(): return execute(request)
    code=('import os,sys,json,hashlib\nfrom pathlib import Path\nos.umask(0o077)\n'
          'q=json.loads('+repr(json.dumps(request,separators=(',',':')))+')\n'
          'try:\n root=Path(q["checkout"]).resolve(strict=True)\n'
          ' for n,d in q["source_sha256"].items():\n'
          '  if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise ValueError("source mismatch: "+n)\n'
          ' sys.path.insert(0,str(root))\n from pictureframe.sync_activation_preflight import execute\n'
          ' raw=json.dumps(execute(q),sort_keys=True).encode()\n'
          ' sys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n'
          'except Exception as e:\n raise SystemExit("Activation preflight stopped: "+type(e).__name__+": "+str(e)) from None\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+host,'python3 -B -']
    print(datetime.now().astimezone().isoformat(),' '.join(argv),'activation-preflight',flush=True)
    proc=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=600)
    header,sep,raw=proc.stdout.partition(b'\n')
    require(bool(sep) and header==r.digest(raw).encode(),'Remote result checksum mismatch')
    return json.loads(raw)


def coordinate(requests,output,*,call=rpc):
    require(set(requests)==set(r.HOSTS),'Unexpected online roster')
    m.local(output.parent); output.mkdir(mode=0o700,exist_ok=False)
    results={}; received={h:0 for h in r.HOSTS}
    for host in r.HOSTS:
        req=requests[host]; expected=req['committed']; value=call(req)
        for key in ('host','plan_sha256','catalog_sha256','backup_sha256','field_versions','logical_clock'):
            require(value[key]==expected[key],'Host result identity mismatch: '+key)
        require(value['activation_ready'] is False and value['production_modified'] is False and value['legacy_fence_active'] is True and value['proposal']['SYNC_ENABLED'] is False,'Unsafe host result')
        require(dict(value['proposal']['SYNC_HOSTS'])==req['roster'],'Proposed roster mismatch')
        for recipient,count in value['pending_by_recipient'].items():
            require(recipient in received and recipient!=host and type(count) is int and count>0,'Unexpected deferred route')
            received[recipient]+=count
        require(sum(value['pending_by_recipient'].values())==expected['outbox_messages'],'Deferred count mismatch')
        c.durable_json(output/(host+'.json'),value); results[host]=value
        print('PASS:',host,'catalog, recovery, fence, configuration proposal',flush=True)
    require(received=={h:requests[h]['committed']['deferred_paths'] for h in r.HOSTS},'Incoming deferred totals mismatch')
    # These are proposals only. Do not edit live INIs, create transport, or open activation.
    c.durable_json(output/'summary.json',dict(hosts=results,received=received,activation_ready=False,production_modified=False,configuration_prepared=True))
    return results
