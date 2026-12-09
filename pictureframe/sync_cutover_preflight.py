"""Fresh production cutover prerequisites. No live writes or persistent fence."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import hashlib
import json
import os
import shlex
import socket
import subprocess
import sys

from pictureframe import sync_baseline as b, sync_migration as m, sync_reconcile as r
from pictureframe import sync_orientation_audit as a, sync_interlock as gate


def differences(before, after):
    return {'added':len(after.keys()-before.keys()),
            'removed':len(before.keys()-after.keys()),
            'changed':sum(before[p]!=after[p] for p in before.keys() & after.keys())}


def config(checkout, host):
    from envconfigparser import EnvConfigParser
    pairs=[]
    for name in ('picture-frame.ini','picturesDB5.ini'):
        parser=EnvConfigParser()
        if not parser.read(str(checkout/name)):
            raise ValueError('Missing configuration')
        section=parser[host]
        if section.get('SYNC_ENABLED',False) not in (False,None,'False','false','0',''):
            raise ValueError('New synchronization must remain disabled')
        pairs.append(tuple(Path(section[k]).resolve(strict=True) for k in ('FRAME_DB','IMPORT_DIR','LOCAL_DIR')))
    if pairs[0]!=pairs[1]:
        raise ValueError('Frame and scanner configuration disagree')
    return pairs[0]


def process_counts():
    """Advisory process inventory, not a quiescence guarantee. No command args logged."""
    names={'picture-frame.py','picturesDB5.py','sync_framepi5.bash'}
    counts=Counter()
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal() or int(p.name)==os.getpid():
            continue
        try:
            args=(p/'cmdline').read_bytes().split(b'\0')
            found={os.path.basename(os.fsdecode(arg)) for arg in args} & names
            counts.update(found)
        except (OSError,ValueError):
            continue
    return dict(sorted(counts.items()))


def validate_host(request, *, checkout=None, resolve_config=config):
    host=request['host']
    if host not in r.HOSTS or socket.gethostname()!=host:
        raise ValueError('Wrong host')
    checkout=Path(checkout or request['checkout']).resolve(strict=True)
    for relative, digest in request['source_sha256'].items():
        f=checkout/relative
        if not f.is_file() or m.sha(f)!=digest:
            raise ValueError('Installed source mismatch: '+relative)
    catalog, transfer, photo_root=resolve_config(checkout,host)
    old=request['report']; evidence=request['evidence']
    if catalog.name!=old['catalog'] or evidence['host']!=host:
        raise ValueError('Catalog or evidence identity mismatch')
    m.local(catalog); m.local(photo_root)
    # Check the live runtime mode, not the normalized snapshot mode.
    from contextlib import closing
    with closing(m.open_read(catalog)) as conn:
        if conn.execute('PRAGMA journal_mode').fetchone()[0]!='delete':
            raise ValueError('Production catalog is not in DELETE mode')
    state=gate._state_dir()
    if os.path.lexists(state/'blocked'):
        raise ValueError('Legacy fence already active; stop for recovery review')
    output=Path(request['output']).absolute()
    m.local(output.parent)
    output.mkdir(mode=0o700,exist_ok=False)
    current=m.collect(catalog,transfer,output/'capture',host)
    local_delta=differences(old['local_rows'],current['local_rows'])
    import_delta=differences({n:(i['sha256'],i['rows']) for n,i in old['imports'].items()},
                             {n:(i['sha256'],i['rows']) for n,i in current['imports'].items()})
    fresh={p:a.photo(photo_root,p) for p in sorted(evidence['photos'])}
    image_delta=differences(evidence['photos'],fresh)
    # Recheck the import manifest and content after image reading, without opening SQLite remotely.
    if m.sync_worker.filesystem_type(transfer)!='fuse.rclone':
        raise ValueError('Transfer mount changed')
    if m.import_names(transfer)!=sorted(current['imports']):
        raise ValueError('Import manifest changed during preflight')
    for name,item in current['imports'].items():
        m.sidecars(transfer/name)
        if m.sha(transfer/name)!=item['sha256']:
            raise ValueError('Import changed during preflight')
    # Second online snapshot detects metadata changes during the image audit.
    final=output/'recheck.db'
    m.snapshot_live(catalog,final)
    end_delta=differences(current['local_rows'],m.metadata(final))
    ready=not any(v for delta in (local_delta,import_delta,image_delta,end_delta) for v in delta.values())
    result={'host':host,'plan_sha256':request['plan_sha256'],'metadata_delta':local_delta,
            'import_delta':import_delta,'photo_evidence_delta':image_delta,'during_preflight_delta':end_delta,
            'photo_paths_checked':len(fresh),'records':len(current['local_rows']),
            'fresh_backup_sha256':current['local_sha256'],'recheck_sha256':m.sha(final),
            'legacy_import_sha256':{n:i['sha256'] for n,i in current['imports'].items()},
            'source_sha256':request['source_sha256'],'process_counts':process_counts(),
            'legacy_fence_active':False,'production_modified':False,'activation_ready':False,
            'preflight_matches':ready,'private_directory':str(output)}
    r.write_json(output/'photo-evidence.json',fresh)
    r.write_json(output/'result.json',result)
    return result


def fetch(request):
    host=request['host']
    if host not in r.HOSTS:
        raise ValueError('Unexpected host')
    if host==socket.gethostname():
        return validate_host(request)
    # Code and request travel via authenticated SSH stdin, never command-line arguments.
    code=('import sys,json,hashlib,os\n'
          'os.umask(0o077)\n'
          'request=json.loads('+repr(json.dumps(request,separators=(',',':')))+')\n'
          'try:\n'
          ' from pathlib import Path\n'
          ' root=Path(request["checkout"]).resolve(strict=True)\n'
          ' for name,digest in request["source_sha256"].items():\n'
          '  if hashlib.sha256((root/name).read_bytes()).hexdigest()!=digest: raise ValueError("source mismatch")\n'
          ' sys.path.insert(0,str(root))\n'
          ' from pictureframe.sync_cutover_preflight import validate_host\n'
          ' result=validate_host(request)\n'
          ' data=json.dumps(result,sort_keys=True).encode()\n'
          ' sys.stdout.buffer.write(hashlib.sha256(data).hexdigest().encode()+b"\\n"+data)\n'
          'except Exception as exc:\n'
          ' raise SystemExit("Preflight stopped: "+type(exc).__name__) from None\n')
    argv=['ssh','-T','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+host,'python3 -B -']
    print(datetime.now().astimezone().isoformat(),shlex.join(argv),flush=True)
    proc=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=1200)
    header,sep,data=proc.stdout.partition(b'\n')
    if not sep or header!=r.digest(data).encode():
        raise ValueError('Remote preflight checksum mismatch')
    result=json.loads(data)
    if result['host']!=host or result['plan_sha256']!=request['plan_sha256'] or result['source_sha256']!=request['source_sha256']:
        raise ValueError('Remote preflight identity mismatch')
    return result


def run(checkout, review, audit, plan_file, output, *, digest, source_files):
    from pictureframe import sync_migration_plan as mp
    checkout=Path(checkout).absolute()
    plan,reports,roster=b.load(plan_file,review,digest,{'clevo':'.frame.dropbox.db'})
    _,verified_reports,evidence,_,_=mp.load_evidence(review,audit,expected_review=plan['review_sha256'],expected_evidence=plan['evidence_sha256'])
    if verified_reports!=reports:
        raise ValueError('Evidence inventory mismatch')
    hashes={name:m.sha(checkout/name) for name in source_files}
    output=Path(output).absolute(); m.local(output.parent); output.mkdir(mode=0o700,exist_ok=False)
    results={}
    for host in r.HOSTS:
        request={'host':host,'checkout':str(checkout),'report':reports[host],'evidence':evidence[host],
                 'plan_sha256':digest,'source_sha256':hashes,
                 'output':str(output.parent/(output.name+'-'+host))}
        try:
            result=fetch(request)
            if result['host']!=host or result['plan_sha256']!=digest:
                raise ValueError('Preflight route mismatch')
            results[host]=result
            r.write_json(output/(host+'.json'),result)
            print(('PASS' if result['preflight_matches'] else 'STOP')+': '+host+' fresh validation',flush=True)
        except Exception as exc:
            # No paths or photo details in the shared log.
            results[host]={'host':host,'preflight_matches':False,'error':type(exc).__name__}
            print('STOP: '+host+' '+type(exc).__name__,flush=True)
    summary={'format':1,'plan_sha256':digest,'hosts':results,'preflight_matches':all(x['preflight_matches'] for x in results.values()),
             'requires_quiescent_revalidation':True,'activation_ready':False,'production_modified':False,'replacement_hosts':['clevo']}
    r.write_json(output/'summary.json',summary)
    public=dict(summary,hosts={h:{k:v for k,v in item.items() if k!='source_sha256'} for h,item in results.items()})
    print(json.dumps(public,indent=2,sort_keys=True),flush=True)
    return summary
