"""Read-only orientation and missing-path evidence; never select or apply changes."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shlex
import socket
import stat
import subprocess
import sys

# Transform is (counterclockwise angle, horizontal mirror before rotation).
EXIF = {1:(0,False),2:(0,True),3:(180,False),4:(180,True),
        5:(90,True),6:(270,False),7:(270,True),8:(90,False)}


def effective(value, tag):
    angle, mirror = value
    if angle == 0 and mirror is None:
        return EXIF.get(tag)  # Unknown/malformed tags are not evidence of upright.
    return angle % 360, bool(mirror)


def stat_key(info):
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns


def photo(root, path):
    from PIL import Image
    from pictureframe import sync_migration as m
    if m.canonical_path(path) != path:
        raise ValueError('Noncanonical path')
    variants = [path]
    if path.startswith('CameraUploads/'):
        variants.append('Camera Uploads/'+path.removeprefix('CameraUploads/'))
    found = []
    for name in variants:
        p = root/name
        try:
            resolved = p.resolve(strict=True)
            if not resolved.is_relative_to(root):
                return {'status':'outside_root'}
            if not stat.S_ISREG(resolved.stat().st_mode):
                return {'status':'not_regular'}
            m.local(resolved)
            found.append(resolved)
        except FileNotFoundError:
            continue
        except (OSError,ValueError,RuntimeError):
            return {'status':'unreadable_or_nonlocal'}
    if not found:
        return {'status':'missing'}
    if len(found)>1 and not found[0].samefile(found[1]):
        return {'status':'ambiguous_alias'}
    try:
        with found[0].open('rb') as stream:
            before = stat_key(os.fstat(stream.fileno()))
            with Image.open(stream) as im:
                raw = im.getexif().get(274)
                tag = raw if type(raw) is int and raw in EXIF else None
                tag_state = 'absent' if raw is None else ('valid' if tag else 'invalid')
                size = list(im.size)
            stream.seek(0)
            digest = hashlib.file_digest(stream,'sha256').hexdigest()
            if before != stat_key(os.fstat(stream.fileno())) or before != stat_key(found[0].stat()):
                return {'status':'changed_during_read'}
        return {'status':'ok','exif':tag,'tag_state':tag_state,'size':size,'sha256':digest}
    except (OSError,ValueError,TypeError,RuntimeError,Image.DecompressionBombError):
        return {'status':'image_unreadable'}


def collect(request):
    """Run on photo host; verify preserved inventory and its local snapshot."""
    checkout = Path(request['checkout']).resolve(strict=True)
    sys.path.insert(0,str(checkout))
    from pictureframe import sync_migration as m
    from envconfigparser import EnvConfigParser
    host = request['host']
    if host not in ('raspad','raspad5','framepi5') or socket.gethostname()!=host:
        raise ValueError('Wrong host')
    inventory = Path(request['inventory']).resolve(strict=True)
    m.local(inventory)
    data = inventory.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest!=request['inventory_sha256']:
        raise ValueError('Preserved inventory differs')
    report = json.loads(data)
    if report.get('format')!=1 or report.get('host')!=host:
        raise ValueError('Invalid preserved inventory identity')
    db = inventory.parent/'local.db'
    m.local(db)
    if m.sha(db)!=report['local_sha256']:
        raise ValueError('Preserved catalog checksum differs')
    # Also check the saved pending import copies, never their live cloud files.
    for item in report['imports'].values():
        name = item['file']
        if Path(name).name != name:
            raise ValueError('Invalid preserved copy name')
        p = inventory.parent/name
        m.local(p)
        if m.sha(p)!=item['sha256']:
            raise ValueError('Preserved import checksum differs')
    roots=[]
    for ini in ('picture-frame.ini','picturesDB5.ini'):
        parser=EnvConfigParser()
        if not parser.read(str(checkout/ini)):
            raise ValueError('Missing INI')
        roots.append(Path(parser[host]['LOCAL_DIR']).resolve(strict=True))
    if roots[0]!=roots[1] or not roots[0].is_dir():
        raise ValueError('Photo roots differ or are unavailable')
    m.local(roots[0])
    paths=request['paths']
    if len(paths)!=len(set(paths)) or any(m.canonical_path(p)!=p for p in paths):
        raise ValueError('Invalid request paths')
    return {'host':host,'inventory_sha256':digest,'snapshot_sha256':report['local_sha256'],
            'photos':{p:photo(roots[0],p) for p in paths}}


def fetch(request):
    """Execute identical agent locally or through SSH stdin; private paths never logged."""
    host=request['host']
    if host==socket.gethostname():
        return collect(request)
    if host not in ('raspad','raspad5','framepi5'):
        raise ValueError('Unexpected remote host')
    # Send source via stdin: no installation, no remote temporary files.
    source=Path(__file__).read_text()
    code=source+'\ntry:\n    result=collect('+repr(request)+')\n    data=json.dumps(result,sort_keys=True).encode()\n    sys.stdout.buffer.write(hashlib.sha256(data).hexdigest().encode()+b"\\n"+data)\nexcept Exception as exc:\n    raise SystemExit("Audit stopped: "+type(exc).__name__) from None\n'
    args=['ssh','-T','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2',f'dgmpi@{host}','python3 -B -']
    print(datetime.now().astimezone().isoformat(),shlex.join(args),flush=True)
    result=subprocess.run(args,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=900)
    header,sep,data=result.stdout.partition(b'\n')
    if not sep or header!=hashlib.sha256(data).hexdigest().encode():
        raise ValueError('Remote evidence checksum mismatch')
    return json.loads(data)


def summarize(review, evidence):
    pairs=Counter(); minority=Counter(); majority_kind=Counter(); matches=Counter(); equivalence=Counter()
    photo_status={h:Counter(v['status'] for v in e['photos'].values()) for h,e in evidence.items()}
    missing_status=Counter(); details=[]
    tag_states={h:Counter(v['tag_state'] for v in e['photos'].values() if v['status']=='ok') for h,e in evidence.items()}
    majority_exif=Counter(); minority_exif=Counter()
    for conflict in review['conflicts']:
        if conflict['field']!='rotation':
            continue
        path=conflict['path']
        votes={s[5:]:o['value'] for o in conflict['options'] for s in o['sources'] if s.startswith('host:')}
        groups={tuple((v[0]%360,v[1])):sorted(h for h,x in votes.items() if (x[0]%360,x[1])==(v[0]%360,v[1])) for v in votes.values()}
        winner=next((v for v,hosts in groups.items() if len(hosts)==2),None) if len(votes)==3 else None
        if winner is not None:
            pair=groups[winner]; pairs['+'.join(pair)]+=1
            minority.update(set(votes)-set(pair))
            majority_kind['exif_dependent_zero' if winner==(0,None) else 'stored_override']+=1
        images={h:e['photos'][path] for h,e in evidence.items()}
        transforms={}; statuses={}
        for h,v in votes.items():
            im=images[h]
            if im['status']!='ok' or im['tag_state']!='valid':
                statuses[h]='no_valid_exif_evidence'; continue
            tag=im['exif']; transform=effective(v,tag); transforms[h]=transform
            statuses[h]='matches_exif' if transform==EXIF[tag] else 'differs_from_exif'
        for h,s in statuses.items():
            matches[h+':'+s]+=1
            if winner is not None:
                (majority_exif if h in groups[winner] else minority_exif)[s]+=1
        if len(votes)!=3 or any(images[h]['status']!='ok' for h in votes):
            category='incomplete_image_evidence'
        elif len({images[h]['sha256'] for h in votes})!=1:
            category='different_photo_bytes'
        elif len(transforms)!=3:
            category='no_valid_exif_evidence'
        elif len(set(transforms.values()))==1:
            category='same_effective_orientation'
        else:
            category='different_effective_orientation'
        equivalence[category]+=1
        details.append({'path':path,'votes':votes,'majority':list(winner) if winner is not None else None,'category':category,'exif_comparison':statuses,'effective':transforms})
    missing=[]
    for path,hosts in review['missing'].items():
        item={h:evidence[h]['photos'][path]['status'] for h in hosts}
        for h,s in item.items():
            missing_status[h+':'+s]+=1
        missing.append({'path':path,'absent_catalog_hosts':hosts,'photo_status':item})
    summary={'rotation_conflicts':len(details),'majority_host_pairs':dict(pairs),'minority_hosts':dict(minority),
             'majority_kind':dict(majority_kind),'effective_orientation_categories':dict(equivalence),
             'exif_comparison_by_host':dict(matches),'majority_vote_exif_comparison':dict(majority_exif),
             'minority_vote_exif_comparison':dict(minority_exif),'exif_tag_states_by_host':{h:dict(c) for h,c in tag_states.items()},'photo_status_by_host':{h:dict(c) for h,c in photo_status.items()},
             'missing_paths':len(missing),'missing_catalog_photo_status':dict(missing_status),
             'approved':0,'production_modified':False,'preliminary':True,'replacement_hosts':review['replacements']}
    return summary,details,missing


def analyze(checkout, directory, output):
    from pictureframe import sync_migration as m, sync_reconcile as r, sync_rotation_review as rr
    review,review_hash,hashes=rr.load_review(directory)
    paths=sorted({c['path'] for c in review['conflicts'] if c['field']=='rotation'}|set(review['missing']))
    output=Path(output); m.local(output.parent); output.mkdir(mode=0o700,exist_ok=False)
    evidence={}
    for h in r.HOSTS:
        request={'host':h,'checkout':str(checkout),'inventory':r.DEFAULTS[h],
                 'inventory_sha256':hashes[h],'paths':paths}
        result=fetch(request)
        expected=r.decode((Path(directory)/(h+'.json')).read_bytes(),h)
        if (result['host']!=h or result['inventory_sha256']!=hashes[h] or result['snapshot_sha256']!=expected['local_sha256'] or set(result['photos'])!=set(paths)):
            raise ValueError('Invalid host evidence')
        for im in result['photos'].values():
            if im['status']=='ok' and (not r.valid_digest(im['sha256']) or im['tag_state'] not in ('absent','invalid','valid') or (im['tag_state']=='valid' and im['exif'] not in EXIF)):
                raise ValueError('Invalid photo evidence')
        evidence[h]=result
        r.write_json(output/(h+'-evidence.json'),result)
        print(f'PASS: {h}: preserved copies verified; {len(paths)} photo paths inspected',flush=True)
    summary,details,missing=summarize(review,evidence)
    summary.update(format=1,review_sha256=review_hash,inventory_sha256=hashes,
                   evidence_sha256={h:m.sha(output/(h+'-evidence.json')) for h in r.HOSTS})
    r.write_json(output/'orientation-details.json',details)
    r.write_json(output/'missing-details.json',missing)
    r.write_json(output/'summary.json',summary)
    return summary
