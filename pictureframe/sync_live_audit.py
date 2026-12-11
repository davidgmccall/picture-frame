"""Read-only live delivery evidence. Never publish, acknowledge, scan or edit."""
from collections import Counter
from contextlib import closing
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import stat
import subprocess
import time

from pictureframe import sync_startup_check as s, sync_messages as sm
from pictureframe import sync_consumer as sc, sync_delivery as sd, sync_ordering as so

HOSTS=s.HOSTS
require=s.require
MAX_MESSAGES=2000


def outbox(conn,host,roster):
    result={}
    for mid,sender,data,attempts,ack in conn.execute('SELECT message_id,sender,data,attempts,acknowledged FROM sync_message_outbox LIMIT ?', (MAX_MESSAGES+1,)):
        body=sm.decode_message(data)
        require(mid==body['id'] and sender==body['sender']==host and roster.get(body['recipient'])==body['catalog'] and body['recipient']!=host,'Invalid outbox identity/route')
        require(type(attempts) is int and attempts>=0 and ack in (0,1),'Invalid outbox counters')
        result[mid]=dict(data=data.decode('ascii'),attempts=attempts,acknowledged=bool(ack))
    require(len(result)<=MAX_MESSAGES,'Audit limit exceeded; use a bounded selection')
    return result


def original_retained(original,live):
    for mid,row in original.items():
        require(mid in live and live[mid]['data']==row['data'],'Original migration message absent or changed: '+mid)
        require(live[mid]['attempts']>=row['attempts'] and live[mid]['acknowledged']>=row['acknowledged'],'Original delivery state regressed: '+mid)


def file_state(path,expected,names):
    try:
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode):
            return 'not_regular'
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW|os.O_CLOEXEC),'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return 'not_regular'
            if f.read(len(expected)+1)!=expected:
                return 'content_mismatch'
        return 'exact' if path.name in names else 'exact_not_listed'
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unreadable'


def photo_state(root,path):
    candidates=[path]
    if path.startswith('CameraUploads/'):
        candidates.append('Camera Uploads/'+path.removeprefix('CameraUploads/'))
    elif path.startswith('Camera Uploads/'):
        candidates.append('CameraUploads/'+path.removeprefix('Camera Uploads/'))
    found=[]
    for name in candidates:
        try:
            p=(root/name).resolve(strict=True)
            if not p.is_relative_to(root):
                return 'outside_root'
            if not p.is_file():
                return 'not_regular'
            found.append(p)
        except FileNotFoundError:
            continue
        except (OSError,RuntimeError):
            return 'unreadable'
    if not found:
        return 'missing'
    if len(found)>1 and not found[0].samefile(found[1]):
        return 'ambiguous_alias'
    return 'present'


def field_state(conn,body,path):
    if path is None:
        return 'missing_catalog_path'
    if body['version']!=2:
        return 'unversioned_message'
    expected=(body['logical_clock'],body['sender'],body['event_id'])
    row=conn.execute('SELECT rotation,rotation_mirror,show FROM pictures WHERE path=?',(path,)).fetchone()
    states=[]
    for field,changes in so._groups(body['changes']):
        version=conn.execute('SELECT counter,sender,event_id,value FROM sync_field_versions WHERE path=? AND field=?',(path,field)).fetchone()
        if version is None or tuple(version[:3])<expected:
            states.append('not_applied')
            continue
        if tuple(version[:3])>expected:
            states.append('superseded')
            continue
        if version[3]!=sm._canonical(changes):
            states.append('value_mismatch')
            continue
        if field=='rotation':actual=dict(rotation=row[0],rotation_mirror=None if row[1] is None else bool(row[1]))
        elif field=='show':actual=dict(show=bool(row[2])) if row[2] in (0,1) else dict(show=row[2])
        else:actual=dict(keep_text=conn.execute('SELECT 1 FROM text_keeps WHERE path=?',(path,)).fetchone() is not None)
        states.append('exact' if actual==changes else 'value_mismatch')
    for status in ('value_mismatch','not_applied','superseded'):
        if status in states:
            return status
    return 'exact'


def db_observations(conn,host,entries):
    result={}
    for mid,entry in entries.items():
        data=entry['data'].encode('ascii'); body=sm.decode_message(data)
        require(mid==body['id'],'Wrong message identifier')
        if host not in (body['sender'],body['recipient']):
            continue
        path=sc._resolve_photo(conn,body['path'])
        fields=field_state(conn,body,path)
        evidence=dict(catalog_path_present=path is not None,fields=fields)
        if body['recipient']==host:
            receipt=conn.execute('SELECT sha256,sender,created_ns FROM sync_message_receipts WHERE recipient=? AND catalog=? AND message_id=?',(host,body['catalog'],mid)).fetchone()
            evidence['receipt']='missing' if receipt is None else 'exact' if tuple(receipt)==(hashlib.sha256(data).hexdigest(),body['sender'],body['created_ns']) else 'mismatch'
        result[mid]=evidence
    return result


def with_read(catalog,fn):
    attempt=0
    while True:
        try:
            with closing(s.m.open_read(catalog)) as conn:
                conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
                return fn(conn)
        except sqlite3.OperationalError as exc:
            if attempt==5 or not any(x in str(exc).lower() for x in ('busy','locked')):
                raise
            time.sleep(.5)
            attempt+=1


def execute(q,stage):
    root=Path(q['checkout']).resolve(strict=True);s.check_sources(root,q['source_sha256'])
    host=q['host'];catalog,settings=s.configuration(q,root);roster=dict(settings.hosts)
    identity=s.frame_process(root);require(s.owns_worker_lock(identity[0],catalog),'Frame worker lock not owned')
    if stage=='collect':
        saved=Path(q['recovery']['private_directory'])/'committed-catalog.db'
        original=with_read(saved,lambda conn:outbox(conn,host,roster))
        require(len(original)==q['committed']['outbox_messages'],'Preserved outbox count differs')
        # The preserved file was authenticated by configuration(); no live-file hashing.
        status=s.catalog_status(catalog,settings,q['committed'])
        live=with_read(catalog,lambda conn:outbox(conn,host,roster));original_retained(original,live)
        value=dict(messages=live,original_ids=sorted(original),catalog=status)
    elif stage=='observe':
        entries=q['messages'];require(len(entries)<=MAX_MESSAGES,'Combined audit limit exceeded')
        for mid,row in entries.items():
            b=sm.decode_message(row['data'].encode('ascii'));require(mid==b['id'] and b['sender'] in HOSTS and roster.get(b['recipient'])==b['catalog'],'Invalid requested message')
        observations=with_read(catalog,lambda conn:db_observations(conn,host,entries))
        from envconfigparser import EnvConfigParser
        parser=EnvConfigParser();require(bool(parser.read(str(root/'picture-frame.ini'))),'Missing frame INI')
        photo_root=Path(parser[host]['LOCAL_DIR']).resolve(strict=True);s.m.local(photo_root)
        directory=Path(settings.transfer_dir);names={p.name for p in directory.iterdir()}
        transport={}
        for mid,row in entries.items():
            data=row['data'].encode('ascii');body=sm.decode_message(data)
            transport[mid]=dict(message=file_state(directory/sm.message_name(data),data,names),ack=file_state(directory/sd.acknowledgement_name(data),sd.acknowledgement_bytes(data),names))
            if body['recipient']==host:
                observations[mid]['photo_file']=photo_state(photo_root,body['path'])
        expected_names={sm.message_name(row['data'].encode('ascii')) for row in entries.values()}
        value=dict(observations=observations,transport=transport,other_message_files=sum(bool(sm.NAME_PATTERN.fullmatch(n)) and n not in expected_names for n in names))
    else:
        raise ValueError('Unknown audit stage')
    require(s.frame_process(root)==identity and s.owns_worker_lock(identity[0],catalog),'Frame/worker changed during observation');s.c.fence_required()
    return dict(host=host,stage=stage,pid=identity[0],**value)


def rpc(q,stage):
    host=q['host'];require(host in HOSTS,'Wrong host')
    if host==socket.gethostname():
        return execute(q,stage)
    code=('import os,sys,json,hashlib\nfrom pathlib import Path\nos.umask(0o077)\nq=json.loads('+repr(json.dumps(q,separators=(',',':')))+')\n'
          'root=Path(q["checkout"]).resolve(strict=True)\nfor n,d in q["source_sha256"].items():\n if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise SystemExit("source mismatch: "+n)\n'
          'sys.path.insert(0,str(root))\nfrom pictureframe.sync_live_audit import execute\nraw=json.dumps(execute(q,'+repr(stage)+'),sort_keys=True).encode()\nsys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+host,'python3 -B -']
    print(datetime.now().astimezone().isoformat(),' '.join(argv),stage,flush=True)
    response=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=240)
    digest,sep,raw=response.stdout.partition(b'\n');require(sep and digest==hashlib.sha256(raw).hexdigest().encode(),'Remote result checksum mismatch')
    return json.loads(raw)


def analyze(entries,original,observed):
    report={}
    bad={'not_regular','content_mismatch','unreadable'}
    for mid,row in entries.items():
        b=sm.decode_message(row['data'].encode('ascii'));sender=b['sender'];dest=b['recipient']
        views={h:observed[h]['transport'][mid] for h in HOSTS}
        origin=observed[sender]['observations'][mid]
        target=observed[dest]['observations'][mid] if dest in HOSTS else None
        # Sender ack is sampled before the later recipient/transport observations;
        # a receipt with a pending sender is not an inconsistency.
        if any(v['message'] in bad or v['ack'] in bad for v in views.values()):
            state='transport_error'
        elif target is None:
            state='offline_ack_unverified' if row['acknowledged'] else 'offline_pending_published' if all(v['message']=='exact' for v in views.values()) else 'offline_pending_visibility'
        elif target['receipt']=='mismatch':
            state='receipt_mismatch'
        elif row['acknowledged'] and target['receipt']!='exact':
            state='ack_without_verified_receipt'
        elif target['receipt']=='exact':
            if target['fields'] in ('value_mismatch','not_applied'):
                state='field_value_mismatch'
            elif target['fields']=='missing_catalog_path':
                state='receipted_catalog_path_missing'
            elif row['acknowledged'] and all(v['message']=='exact' and v['ack']=='exact' for v in views.values()):
                state='delivered'
            else:
                state='receipt_waiting_ack_or_visibility'
        elif views[sender]['message']!='exact':
            state='sender_publication_not_visible'
        elif views[dest]['message']!='exact':
            state='recipient_visibility_pending'
        elif not target['catalog_path_present']:
            state='deferred_missing_catalog_'+target['photo_file']
        else:
            state='recipient_processing_pending'
        report[mid]=dict(original=mid in original,sender=sender,recipient=dest,event_id=b.get('event_id'),path_sha256=hashlib.sha256(b['path'].encode()).hexdigest(),clock=b.get('logical_clock'),attempts=row['attempts'],acknowledged=row['acknowledged'],state=state,views=views,sender_fields=origin['fields'],recipient_evidence=target)
    return report


def verify_new_edit(entries,report,baseline):
    new=set(entries)-set(baseline)
    require(set(baseline)<=set(entries),'Baseline message disappeared')
    for mid in baseline:require(entries[mid]['data']==baseline[mid]['data'],'Baseline message changed')
    if len(new)!=3:
        return dict(passed=False,reason='Expected one new three-recipient edit; found '+str(len(new))+' new messages')
    bodies=[sm.decode_message(entries[mid]['data'].encode('ascii')) for mid in sorted(new)]
    b=bodies[0]
    shared=('sender','path','changes','logical_clock','event_id')
    if any(x['version']!=2 or any(x.get(k)!=b.get(k) for k in shared) for x in bodies) or b['sender']!='raspad' or {x['recipient'] for x in bodies}!={'raspad5','framepi5','clevo'}:
        return dict(passed=False,reason='New messages are not one raspad fan-out event')
    states={report[mid]['recipient']:report[mid]['state'] for mid in new}
    passed=all(report[mid]['sender_fields']=='exact' and (report[mid]['state']=='offline_pending_published' if report[mid]['recipient']=='clevo' else report[mid]['state']=='delivered' and report[mid]['recipient_evidence']['fields']=='exact') for mid in new)
    return dict(passed=passed,event_id=b['event_id'],states=states,reason='Exact current metadata, online receipts and acknowledgments, offline published pending message' if passed else 'Awaiting exact metadata/receipts/acks or transport visibility; do not repeat edit')


def coordinate(requests,output,*,baseline=None,call=rpc):
    require(set(requests)==set(HOSTS),'Wrong roster');s.a.private_state(output.parent);output.mkdir(mode=0o700,exist_ok=False)
    entries={};original=set();observed={}
    for h in HOSTS:
        v=call(requests[h],'collect');require(v['host']==h and v['stage']=='collect','Wrong collection response')
        require(not set(entries)&set(v['messages']),'Duplicate message ID across senders')
        entries.update(v['messages']);original.update(v['original_ids']);s.c.durable_json(output/('collect-'+h+'.json'),v)
        print('PASS:',h,'outbox collection',flush=True)
    require(len(entries)<=MAX_MESSAGES and len(original)==sum(q['committed']['outbox_messages'] for q in requests.values()),'Unexpected baseline count or audit limit')
    for h in HOSTS:
        v=call(dict(requests[h],messages=entries),'observe');require(v['host']==h and v['stage']=='observe','Wrong observation response')
        observed[h]=v;s.c.durable_json(output/('observe-'+h+'.json'),v);print('PASS:',h,'transport and catalog observation',flush=True)
    report=analyze(entries,original,observed)
    summary=dict(original_count=len(original),message_count=len(entries),states=dict(Counter(v['state'] for v in report.values())),routes={h:dict(Counter(v['state'] for v in report.values() if v['sender']==h)) for h in HOSTS},other_message_files={h:observed[h]['other_message_files'] for h in HOSTS})
    if baseline is not None:
        summary['edit_verification']=verify_new_edit(entries,report,baseline)
    s.c.durable_json(output/'messages.json',entries);s.c.durable_json(output/'evidence.json',report);s.c.durable_json(output/'summary.json',summary)
    return summary
