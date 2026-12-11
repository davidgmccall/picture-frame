"""Explicit configuration cutover with prepare-all and host-local permission."""
import configparser
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from pictureframe import sync_activation_preflight as a, sync_activation_gate as gate
from pictureframe import sync_production_cutover as c, sync_migration as m, sync_reconcile as r
from pictureframe import sync_registry as sr

NAMES=('picture-frame.ini','picturesDB5.ini')
require=a.require


def parse(data):
    p=configparser.ConfigParser(interpolation=None)
    p.read_string(data.decode('utf-8'))
    return p


def render(data, proposals):
    """Preserve unrelated settings; add missing online sections inheriting DEFAULT.

    The same input yields identical output even on a shared checkout. Reject
    unsupported multiline synchronization values instead of corrupting them.
    """
    before=parse(data); require(before.default_section not in proposals,'Cannot activate DEFAULT'); lines=data.decode('utf-8').splitlines(keepends=True)
    out=[]; current=None; seen=set(); pending={}; previous=False
    newline='\r\n' if b'\r\n' in data else '\n'
    def finish():
        if current in proposals:
            if out and not out[-1].endswith(('\n','\r')): out[-1]+=newline
            for k,v in pending.items():
                text=str(v)
                require('\n' not in text and '\r' not in text,'Invalid INI value')
                out.append(f'{k} = {text}'+newline)
    for line in lines:
        header=re.match(r'^\s*\[([^]]+)\]',line)
        if header:
            finish(); current=header.group(1); previous=False
            pending=dict(proposals[current],SYNC_ENABLED=True,SYNC_TEXT_KEEPS=True) if current in proposals else {}
            seen.add(current); out.append(line); continue
        match=re.match(r'^\s*([^#;\s][^=:]*?)\s*[=:]',line)
        if current in proposals and match and match.group(1).strip().upper() in pending:
            previous=True; continue
        if previous and line[:1].isspace() and line.strip() and not line.lstrip().startswith(('#',';')) and not match:
            raise ValueError('Multiline synchronization value requires manual review')
        if line.strip() and not line.lstrip().startswith(('#',';')): previous=False
        out.append(line)
    finish()
    missing=sorted(set(proposals)-set(before.sections()))
    for host in missing:
        require(re.fullmatch(r'[A-Za-z0-9_.-]+',host) is not None,'Invalid host section')
        if out and not out[-1].endswith(('\n','\r')): out[-1]+=newline
        out.append('['+host+']'+newline)
        current=host; pending=dict(proposals[host],SYNC_ENABLED=True,SYNC_TEXT_KEEPS=True)
        finish()
    result=''.join(out).encode('utf-8'); after=parse(result)
    require(after.sections()==before.sections()+missing and before.defaults()==after.defaults(),'INI structure changed')
    for h in after.sections():
        old=dict(before[h] if before.has_section(h) else before[before.default_section]); new=dict(after[h]); ignore={k.lower() for k in dict(proposals.get(h,{}),SYNC_ENABLED=True,SYNC_TEXT_KEEPS=True)} if h in proposals else set()
        require({k:v for k,v in old.items() if k not in ignore}=={k:v for k,v in new.items() if k not in ignore},'Unrelated INI setting changed')
    return result


def typed(root, name, host, catalog, proposal):
    from envconfigparser import EnvConfigParser
    parser=EnvConfigParser(); require(bool(parser.read(str(root/name))),'Missing INI')
    section=parser[host]
    require(Path(section['FRAME_DB']).resolve(strict=True)==catalog,'Catalog route changed')
    expected=sr.load_settings(dict(proposal,SYNC_ENABLED=True),hostname=host,catalog=catalog.name)
    actual=sr.load_settings(section,hostname=host,catalog=catalog.name)
    differences=[k for k in actual.__dataclass_fields__ if getattr(actual,k)!=getattr(expected,k)]
    require(not differences,'Enabled configuration differs from proposal: '+', '.join(differences))
    require(sr._boolean(section.get('SYNC_TEXT_KEEPS',True)),'SYNC_TEXT_KEEPS must be enabled')
    return actual


def safe_ini(root,name):
    f=root/name; info=f.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid(),'INI must be a regular owned file: '+name)
    return f


def atomic_ini(f, old, new):
    if f.read_bytes()==new:return
    require(f.read_bytes()==old,'INI changed after preparation: '+f.name)
    fd,tmp=tempfile.mkstemp(prefix='.sync-activation-',dir=f.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(new); stream.flush(); os.fsync(stream.fileno())
        shutil.copymode(f,tmp)
        require(f.read_bytes()==old,'INI changed before replace: '+f.name)
        os.replace(tmp,f); c.sync_dir(f.parent)
        require(f.read_bytes()==new,'INI replacement verification failed')
    finally: Path(tmp).unlink(missing_ok=True)


def check_transport(path, token, *, wait=60, all_hosts=True):
    deadline=time.monotonic()+wait
    while True:
        try:
            require(path.is_dir() and not path.is_symlink() and m.sync_worker.filesystem_type(path)=='fuse.rclone','Transport is not the rclone directory')
            require((path/'activation-probe.json').read_bytes()==token,'Transport probe differs')
            names={p.name for p in path.iterdir()}
            expected={'activation-probe.json',*('activation-probe-'+h+'.json' for h in r.HOSTS)}
            require(names<=expected and 'activation-probe.json' in names,'Unexpected files in new transport')
            if all_hosts: require(names==expected,'Waiting for all host probes')
            for h in r.HOSTS:
                name='activation-probe-'+h+'.json'
                if name in names: require((path/name).read_bytes()==token+h.encode(),'Host probe differs: '+h)
            return
        except (OSError,ValueError):
            if time.monotonic()>=deadline:
                raise
            time.sleep(1)


def private_state(path):
    info=path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and not info.st_mode & 0o077,'Unsafe recovery directory: '+str(path))
    m.local(path)
    return path


def private_file(path):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==os.geteuid() and not info.st_mode & 0o077,'Unsafe recovery file: '+str(path))
    return path


def private_json(path):
    return c.read_json(private_file(path))


def verify_recovered(q, root):
    """Validate the exact saved recovery result and current stopped catalog."""
    expected=q['preflight']; committed=q['committed']; host=q['host']
    require(expected['host']==committed['host']==host,'Recovery host mismatch')
    for key in ('plan_sha256','catalog_sha256','field_versions','logical_clock'):
        require(expected[key]==committed[key],'Recovery commit mismatch: '+key)
    require(expected['committed_catalog_preserved'] is True and expected['activation_ready'] is False and expected['production_modified'] is False and expected['legacy_fence_active'] is True,'Unsafe recovery record')
    base=private_state(Path.home()/'.local/state/picture-frame/migration')
    folder=Path(expected['private_directory'])
    require(folder.parent==base and folder.name.startswith('recovery-DB7c.1e.6b-') and folder.name.endswith('-'+host),'Wrong recovery directory')
    private_state(folder)
    require(private_json(folder/'result.json')==expected,'Saved host recovery record changed')
    require(private_json(folder/'verified-original-commit.json')==committed,'Saved commit changed')
    catalog,transfer,photos=c.p.config(root,host)
    m.local(catalog); m.local(photos)
    require(str(catalog)==expected['catalog_path'] and catalog.name==q['roster'][host],'Catalog route changed')
    with c.scanner_guard(catalog),c.restore.restore_guard(catalog):
        c.quiet(); c.fence_required()
        require(not os.path.lexists(gate.marker()),'Activation marker already exists')
        preserved=private_file(folder/'committed-catalog.db'); m.sidecars(preserved)
        require(m.sha(preserved)==committed['catalog_sha256'],'Preserved committed backup changed')
        if expected['original_backup_found'] is True:
            original=private_file(folder/'recovery.db'); m.sidecars(original)
            require(expected['original_backup_sha256']==committed['backup_sha256']==m.sha(original),'Original recovery backup changed')
        else:
            require(host=='raspad' and q.get('accept_missing_original') is True and expected['original_backup_found'] is False and expected['original_backup_sha256'] is None and committed['changed_paths']==0,'Missing original recovery backup not accepted')
            require(not os.path.lexists(folder/'recovery.db'),'Unexpected original recovery backup; review')
        pending=a.verify_catalog(catalog,committed,q['roster'])
        require(pending==expected['pending_by_recipient'],'Pending routes changed')
        c.imports(transfer,q['imports'])
        for name,item in q['imports'].items():
            saved=private_file(folder/('pending-'+name)); m.sidecars(saved)
            require(m.sha(saved)==item['sha256'],'Preserved import changed')
        require(a.proposed_settings(host,catalog,q['roster'],transfer,committed['plan_sha256'])==expected['proposal']==q['proposals'][host],'Transport or proposal changed')
        for name in NAMES:
            require(m.sha(private_file(folder/name))==expected['ini_sha256'][name]==m.sha(safe_ini(root,name)),'INI changed since recovery')
        require(c.p.config(root,host)==(catalog,transfer,photos),'Configuration changed during recovery check')
        c.quiet(); c.fence_required()
        require(m.sha(catalog)==committed['catalog_sha256'],'Catalog changed after recovery check')
    return catalog,transfer,photos


def execute(q,stage):
    host=q['host']; require(host in r.HOSTS and socket.gethostname()==host,'Wrong host')
    root=Path(q['checkout']).resolve(strict=True)
    for name,digest in q['source_sha256'].items(): require(m.sha(root/name)==digest,'Source mismatch: '+name)
    proposal=q['proposals'][host]; expected=q['preflight']; committed=q['committed']
    # Read catalog location from the backed-up or current section, not from a guessed path.
    state=c.gate._directory(); backup=state/('activation-'+committed['plan_sha256'][:16]+'-b1c-'+c.request_digest(q)[:16]);
    path=Path(proposal['SYNC_TRANSFER_DIR']); token=q['probe'].encode()
    c.quiet(); c.fence_required(); require(os.path.lexists(gate.marker())==(stage=='final'),'Unexpected activation marker state')
    if stage=='prepare':
        if q.get('recovered') is True:
            catalog,transfer,photos=verify_recovered(q,root)
        else:
            fresh=a.execute({k:q[k] for k in ('host','checkout','cutover_dir','committed','roster','imports','source_sha256')})
            require(fresh==expected,'Fresh activation preflight differs from saved proposal')
            catalog,transfer,photos=c.p.config(root,host)
        require(path.parent==transfer,'Transport path differs')
        backup.mkdir(mode=0o700,exist_ok=False)
        for name in NAMES:
            f=safe_ini(root,name); old=f.read_bytes(); require(hashlib.sha256(old).hexdigest()==expected['ini_sha256'][name],'INI changed since preflight')
            new=render(old,q['proposals'])
            for suffix,data in (('.original',old),('.proposed',new)):
                with (backup/(name+suffix)).open('xb') as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())
            typed(backup,name+'.proposed',host,catalog,proposal)
        c.durable_json(backup/'prepared.json',dict(catalog=str(catalog),request_sha256=c.request_digest(q)))
    else:
        prepared=c.read_json(backup/'prepared.json'); require(prepared['request_sha256']==c.request_digest(q),'Prepared activation request mismatch')
        catalog=Path(prepared['catalog']); m.local(catalog)
        with c.scanner_guard(catalog),c.restore.restore_guard(catalog):
            c.quiet(); c.fence_required(); a.verify_catalog(catalog,committed,q['roster']); c.imports(path.parent,q['imports'])
            if stage=='create':
                require(host=='raspad' and not os.path.lexists(path),'Transport creation must be new on raspad')
                require(m.sync_worker.filesystem_type(path.parent)=='fuse.rclone','Not rclone mount')
                path.mkdir();
                with (path/'activation-probe.json').open('xb') as stream: stream.write(token)
            elif stage=='probe':
                check_transport(path,token,all_hosts=False)
                with (path/('activation-probe-'+host+'.json')).open('xb') as stream: stream.write(token+host.encode())
            elif stage=='probe-all': check_transport(path,token)
            elif stage=='configure':
                check_transport(path,token)
                for name in NAMES:
                    f=safe_ini(root,name); old=(backup/(name+'.original')).read_bytes(); new=(backup/(name+'.proposed')).read_bytes()
                    require(hashlib.sha256(old).hexdigest()==expected['ini_sha256'][name] and new==render(old,q['proposals']),'Backup or proposal changed')
                    atomic_ini(f,old,new); typed(root,name,host,catalog,proposal)
                c.durable_json(backup/'configured.json',dict(request_sha256=c.request_digest(q)))
            elif stage in ('verify','authorize','final'):
                require(c.read_json(backup/'configured.json')['request_sha256']==c.request_digest(q),'Configuration stage missing')
                check_transport(path,token)
                for name in NAMES:
                    f=safe_ini(root,name); require(f.read_bytes()==(backup/(name+'.proposed')).read_bytes(),'INI changed after configuration'); settings=typed(root,name,host,catalog,proposal)
                if stage=='authorize':
                    c.durable_json(gate.marker(),dict(version=2,identity=gate.identity(settings,catalog),plan_sha256=committed['plan_sha256']))
                    os.chmod(gate.marker(),0o600)
                if stage in ('authorize','final'):
                    require(gate.require_activation(dict(proposal,SYNC_ENABLED=True),host,catalog)==settings,'Runtime permission failed')
            else: raise ValueError('Unknown activation stage')
    c.quiet(); c.fence_required()
    return dict(host=host,stage=stage,plan_sha256=committed['plan_sha256'],backup=str(backup),transport=str(path),authorized=stage in ('authorize','final'),catalog_unchanged=True)


def rpc(q,stage):
    host=q['host']
    if host==socket.gethostname():return execute(q,stage)
    code=('import os,sys,json,hashlib\nfrom pathlib import Path\nos.umask(0o077)\nq=json.loads('+repr(json.dumps(q,separators=(',',':')))+')\n'
          'root=Path(q["checkout"]).resolve(strict=True)\nfor n,d in q["source_sha256"].items():\n if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise SystemExit("source mismatch: "+n)\n'
          'sys.path.insert(0,str(root))\nfrom pictureframe.sync_activate import execute\nraw=json.dumps(execute(q,'+repr(stage)+'),sort_keys=True).encode()\nsys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+host,'python3 -B -']
    print(datetime.now().astimezone().isoformat(),' '.join(argv),stage,flush=True)
    result=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=600)
    digest,sep,raw=result.stdout.partition(b'\n'); require(sep and digest==hashlib.sha256(raw).hexdigest().encode(),'Remote response checksum mismatch')
    return json.loads(raw)


def coordinate(requests,output,*,call=rpc):
    require(set(requests)==set(r.HOSTS),'Unexpected online roster')
    m.local(output.parent); output.mkdir(mode=0o700,exist_ok=False)
    summary={}
    for stage in ('prepare','create','probe','probe-all','configure','verify','authorize','final'):
        for host in (('raspad',) if stage=='create' else r.HOSTS):
            q=requests[host]; c.durable_json(output/(stage+'-'+host+'-intent.json'),dict(host=host,stage=stage,request_sha256=c.request_digest(q)))
            value=call(q,stage)
            require(value['host']==host and value['stage']==stage and value['plan_sha256']==q['committed']['plan_sha256'] and value['authorized']==(stage in ('authorize','final')) and value['catalog_unchanged'] is True,'Unexpected activation result')
            c.durable_json(output/(stage+'-'+host+'.json'),value); print('PASS:',host,stage,flush=True)
            if stage=='final':summary[host]=value
    c.durable_json(output/'summary.json',summary)
    return summary
