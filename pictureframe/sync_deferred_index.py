"""Index only known deferred paths using the existing scanner, then audit delivery."""
from contextlib import contextmanager
from datetime import datetime
import logging
import json
import hashlib
import socket
import subprocess
import os
from pathlib import Path
import time
from unittest.mock import patch
from pictureframe import sync_live_audit as live, sync_controlled_edit as edit
from pictureframe import sync_consumer as sc, sync_messages as sm, sync_restore as restore

s=live.s
require=s.require
HOSTS=live.HOSTS
BAD={'transport_error','receipt_mismatch','ack_without_verified_receipt','field_value_mismatch'}


def original_targets(entries):
    """Exact migration routes; never accept unrelated post-migration edits."""
    result={h:{} for h in HOSTS}
    for mid,row in entries.items():
        b=sm.decode_message(row['data'].encode('ascii'))
        require(mid==b['id'] and b['version']==2 and b['logical_clock']==1,'Wrong migration message')
        require((b['sender'],b['recipient']) in (('framepi5','raspad'),('raspad','framepi5')),'Unexpected migration route')
        s.m.canonical_path(b['path']);result[b['recipient']][mid]=b['path']
    require({h:len(v) for h,v in result.items()}=={'raspad':21,'raspad5':0,'framepi5':1},'Unexpected migration counts')
    return result


def selected_files(root,paths):
    """Respect local layout and existing CameraUploads alias; fail on ambiguity."""
    files=[]
    for path in sorted(set(paths)):
        s.m.canonical_path(path)
        state=live.photo_state(root,path)
        if state=='missing':continue
        require(state=='present','Unsafe photo path: '+state)
        names=[path]
        if path.startswith('Camera Uploads/'):names.append('CameraUploads/'+path.removeprefix('Camera Uploads/'))
        elif path.startswith('CameraUploads/'):names.append('Camera Uploads/'+path.removeprefix('CameraUploads/'))
        for name in names:
            p=root/name
            if p.is_file():
                require(p.resolve(strict=True).is_relative_to(root),'Photo outside local directory')
                files.append(str(p));break
    return sorted(set(files))


def scan_selected(db,settings,paths,catalog,photo_root):
    """Run the same _scan_files routine with only selected files and local connections.

    No _finish_scan, legacy merge, backup publication, OCR or face scan.
    Existing picture rows are never replaced by this scan routine (INSERT OR IGNORE).
    """
    local_dir=os.path.join(str(photo_root),'')
    files=selected_files(photo_root,paths)
    if not files:return dict(selected=0,processed=0)
    require(db.file_to_dict is not None,'XMP scanner dependency unavailable')
    old_json=db.photo_scanner.load_legacy_settings(settings['DB_LOAD_OLD_JSON'],settings['FRAME_FILE'],settings['EXCLUDE_FILE'])
    pattern=db.photo_scanner.compile_scan_pattern(settings['SCAN_EXTS'])
    rules=db._person_name_rules(settings)
    # Separate process, no global changes to the running GUI. A private scanner
    # logger avoids application Pushover notifications and path disclosure.
    logger=logging.getLogger('picture-frame.deferred-index');logger.setLevel(logging.WARNING)
    @contextmanager
    def connection():
        with db.Connection(str(catalog),copy=False,import_db=False,timeout=.25) as conn:
            yield conn
    with patch.object(db,'IMPORT_DIR',None),patch.object(db,'logger',logger),patch.object(db,'find_files',lambda *_: iter(files)),patch.object(db,'log_exception',lambda exc,*args,**kwargs:logger.error('Scanner exception: %s',type(exc).__name__)):
        count=db._scan_files(local_dir,pattern,old_json,connection,rules)
    return dict(selected=len(files),processed=count)


def snapshot_before(catalog,folder):
    target=folder/'before-index.db'
    require(not target.exists(),'Backup already exists; use --verify to inspect prior run')
    s.m.snapshot_live(catalog,target)
    def checks(conn):
        require(conn.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'Backup integrity failed')
        require(conn.execute('PRAGMA foreign_key_check').fetchone() is None,'Backup foreign key violation')
    live.with_read(target,checks)
    target.chmod(0o600)
    return dict(path=str(target),sha256=s.m.sha(target))


def scan_local(q,paths,folder):
    root,catalog,settings,identity=edit.context(q)
    require(q['host']=='raspad','Only raspad is authorized for this targeted scan')
    import picturesDB5 as db
    require(Path(db.__file__).resolve()==root/'picturesDB5.py','Unexpected scanner module')
    require(db.HOSTNAME==q['host'],'Wrong scanner hostname')
    config=db.load_config(str(root/'picturesDB5.py'),q['host'],db.DATABASE_REQUIRED)[q['host']]
    from envconfigparser import EnvConfigParser
    require(Path(config['FRAME_DB']).resolve(strict=True)==catalog,'Scanner catalog differs from authorized catalog')
    photos=Path(config['LOCAL_DIR']).resolve(strict=True);s.m.local(photos)
    # Confirm scanner and frame agree about the local photo directory.
    f=EnvConfigParser();require(bool(f.read(str(root/'picture-frame.ini'))),'Frame INI missing')
    require(Path(f[q['host']]['LOCAL_DIR']).resolve(strict=True)==photos,'Scanner photo root differs from frame root')
    with db.scanner_process_lock(str(catalog)) as acquired:
        require(acquired,'Another scanner is active; retry later without starting a second scanner')
        with restore.restore_guard(catalog,exclusive=False):
            # A worker may already have received newly indexed messages; only
            # select still-absent catalog rows, never edit existing metadata.
            missing=live.with_read(catalog,lambda c:[p for p in paths if sc._resolve_photo(c,p) is None])
            s.c.fence_required()
            backup=snapshot_before(catalog,folder)
            s.c.durable_json(folder/'scan-intent.json',dict(backup=backup,missing=missing))
            from contextlib import redirect_stdout,redirect_stderr
            with (folder/'scanner-private.log').open('x',encoding='utf-8') as scanlog,redirect_stdout(scanlog),redirect_stderr(scanlog):
                result=scan_selected(db,config,missing,catalog,photos)
            s.c.fence_required()
    result['remaining_missing']=len(live.with_read(catalog,lambda c:[p for p in paths if sc._resolve_photo(c,p) is None]))
    result['backup']=backup
    require(s.frame_process(root)==identity,'Frame restarted during indexing')
    s.c.durable_json(folder/'scan-result.json',result)
    return result


def audit(requests,folder,original,expected):
    output=folder/('audit-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    summary=live.coordinate(requests,output,call=edit.read_retry)
    entries=s.a.private_json(output/'messages.json');report=s.a.private_json(output/'evidence.json')
    live.original_retained(original,entries);live.original_retained(expected,entries)
    require(summary['original_count']==22 and not BAD.intersection(summary['states']),'Inconsistent audit evidence')
    require(set(expected)<=set(entries),'Expected messages missing')
    require(not any(summary['other_message_files'].values()),'Unknown message files; review audit')
    return summary,entries,report


def outcome(original,expected,entries,report):
    targets=original_targets(original)
    raspad={mid:report[mid]['state'] for mid in targets['raspad']}
    framepi5={mid:report[mid]['state'] for mid in targets['framepi5']}
    # The hide event is superseded by the restore event, not a lost delivery.
    online_test=[mid for mid in expected if mid not in original and sm.decode_message(expected[mid]['data'].encode('ascii'))['recipient']!='clevo']
    offline_test=[mid for mid in expected if mid not in original and mid not in online_test]
    require(len(online_test)==4 and len(offline_test)==2,'Wrong controlled-edit counts')
    require(all(report[mid]['state']=='delivered' for mid in online_test),'Prior online test delivery no longer verified')
    require(all(report[mid]['state']=='offline_pending_published' and not entries[mid]['acknowledged'] for mid in offline_test),'Offline test state differs')
    return dict(raspad_delivered=sum(v=='delivered' for v in raspad.values()),raspad_states=raspad,framepi5_states=framepi5,clevo_pending=2,original_retained=22,controlled_online_delivered=4)


def photo_evidence(q,path):
    root,catalog,settings,identity=edit.context(q)
    from envconfigparser import EnvConfigParser
    p=EnvConfigParser();require(bool(p.read(str(root/'picture-frame.ini'))),'Missing frame INI')
    photos=Path(p[q['host']]['LOCAL_DIR']).resolve(strict=True);s.m.local(photos)
    status=live.photo_state(photos,path)
    evidence=dict(host=q['host'],photo_file=status,catalog_path_present=live.with_read(catalog,lambda conn:sc._resolve_photo(conn,path) is not None),path_sha256=hashlib.sha256(path.encode()).hexdigest())
    if status=='present':
        files=selected_files(photos,[path]);require(len(files)==1,'Unexpected file selection')
        f=Path(files[0]);before=f.stat();digest=s.m.sha(f);after=f.stat()
        require((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),'Photo changed while hashing')
        evidence.update(size=before.st_size,sha256=digest)
    return evidence


def photo_rpc(q,path):
    if q['host']==socket.gethostname():return photo_evidence(q,path)
    require(q['host'] in HOSTS,'Wrong host')
    code=('import json,sys,hashlib,os\nfrom pathlib import Path\nos.umask(0o077)\nq=json.loads('+repr(json.dumps(q))+')\nroot=Path(q["checkout"]).resolve(strict=True)\nfor n,d in q["source_sha256"].items():\n if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise SystemExit("source mismatch: "+n)\nsys.path.insert(0,str(root))\nfrom pictureframe.sync_deferred_index import photo_evidence\nraw=json.dumps(photo_evidence(q,'+repr(path)+'),sort_keys=True).encode()\nsys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+q['host'],'python3 -B -']
    print(datetime.now().astimezone().isoformat(),' '.join(argv),'missing-photo evidence',flush=True)
    r=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=180)
    digest,sep,raw=r.stdout.partition(b'\n');require(sep and digest==hashlib.sha256(raw).hexdigest().encode(),'Remote result checksum mismatch')
    result=json.loads(raw);require(result['host']==q['host'],'Wrong photo observation host')
    return result


def run(requests,folder,original,expected,mode):
    summary,entries,report=audit(requests,folder,original,expected)
    targets=original_targets(original)
    result=outcome(original,expected,entries,report)
    if mode=='--index':
        paths=[path for mid,path in targets['raspad'].items() if report[mid]['state']=='deferred_missing_catalog_present']
        if paths:
            scanned=scan_local(requests['raspad'],paths,folder)
            print('Targeted scanner result:',scanned,flush=True)
        else:print('No present but unindexed raspad photographs remain.',flush=True)
    deadline=time.monotonic()+360
    while True:
        summary,entries,report=audit(requests,folder,original,expected)
        result=outcome(original,expected,entries,report)
        print('raspad migration acknowledgments:',result['raspad_delivered'],'/ 21',flush=True)
        if result['raspad_delivered']==21 or time.monotonic()>=deadline:break
        time.sleep(15)
    path=next(iter(targets['framepi5'].values()))
    result['missing_photo_evidence']={h:photo_rpc(requests[h],path) for h in HOSTS}
    result['summary']=summary
    result['all_raspad_delivered']=result['raspad_delivered']==21
    s.c.durable_json(folder/'summary.json',result)
    return result
