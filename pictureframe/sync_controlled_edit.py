"""One reversible visibility test using the production ordering/outbox transaction."""
from contextlib import closing
from pathlib import Path
from datetime import datetime
import hashlib,json,os,socket,sqlite3,subprocess,time
from pictureframe import sync_live_audit as live, sync_startup_check as s
from pictureframe import sync_messages as sm, sync_ordering as so, sync_delivery as sd, sync_registry as sr, sync_restore as restore

HOSTS=live.HOSTS
require=s.require
PEERS={'raspad5','framepi5','clevo'}


def state(conn,path):
    row=conn.execute('SELECT show FROM pictures WHERE path=?',(path,)).fetchone()
    version=conn.execute("SELECT counter,sender,event_id,value FROM sync_field_versions WHERE path=? AND field='show'",(path,)).fetchone()
    if row is None or row[0] not in (0,1) or version is None or version[3]!=sm._canonical({'show':bool(row[0])}):return None
    return {'show':bool(row[0]),'version':list(version[:3])}


def candidates(conn,excluded):
    rows=conn.execute("SELECT p.path FROM pictures p JOIN sync_field_versions v ON p.path=v.path AND v.field='show' WHERE p.show=1 AND v.counter=1 AND substr(p.path,1,4)='all/' ORDER BY p.path LIMIT 500").fetchall()
    return [p for (p,) in rows if p.startswith('all/') and p not in excluded and state(conn,p) is not None]


def matching(views):
    for path in sorted(views['raspad']):
        v=views['raspad'][path]
        if v and v['show'] is True and all(views[h].get(path)==v for h in HOSTS):return {'path':path,'before':v}
    raise ValueError('No matching visible, versioned photo present on all three hosts')


def context(q):
    root=Path(q['checkout']).resolve(strict=True);s.check_sources(root,q['source_sha256']);catalog,settings=s.configuration(q,root)
    for i in range(5):
        identity=s.frame_process(root)
        if s.owns_worker_lock(identity[0],catalog):break
        time.sleep(.5)
    else:raise ValueError('Frame worker lock not owned')
    return root,catalog,settings,identity


def execute(q,stage):
    root,catalog,settings,identity=context(q)
    from envconfigparser import EnvConfigParser
    p=EnvConfigParser();require(bool(p.read(str(root/'picture-frame.ini'))),'Missing frame INI')
    photos=Path(p[q['host']]['LOCAL_DIR']).resolve(strict=True);s.m.local(photos)
    if stage=='candidates':
        require(q['host']=='raspad','Wrong candidate source')
        return live.with_read(catalog,lambda c:candidates(c,set(q['excluded'])))
    require(stage=='states','Unknown stage');paths=q['paths'];require(len(paths)<=500,'Too many candidates')
    values=live.with_read(catalog,lambda c:{path:state(c,path) for path in paths})
    return {path:v for path,v in values.items() if v is not None and live.photo_state(photos,path)=='present'}


def rpc(q,stage):
    if q['host']==socket.gethostname():return execute(q,stage)
    require(q['host'] in HOSTS,'Wrong host')
    code=('import sys,json,hashlib,os\nfrom pathlib import Path\nos.umask(0o077)\nq=json.loads('+repr(json.dumps(q))+')\nroot=Path(q["checkout"]).resolve(strict=True)\nfor n,d in q["source_sha256"].items():\n if hashlib.sha256((root/n).read_bytes()).hexdigest()!=d: raise SystemExit("source mismatch: "+n)\nsys.path.insert(0,str(root))\nfrom pictureframe.sync_controlled_edit import execute\nraw=json.dumps(execute(q,'+repr(stage)+'),sort_keys=True).encode()\nsys.stdout.buffer.write(hashlib.sha256(raw).hexdigest().encode()+b"\\n"+raw)\n')
    argv=['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2','dgmpi@'+q['host'],'python3 -B -']
    print(datetime.now().astimezone().isoformat(),' '.join(argv),stage,flush=True)
    r=subprocess.run(argv,input=code.encode(),stdout=subprocess.PIPE,check=True,timeout=180)
    digest,sep,raw=r.stdout.partition(b'\n');require(sep and digest==hashlib.sha256(raw).hexdigest().encode(),'Remote result checksum mismatch')
    return json.loads(raw)


def validate_intent(intent,path,show):
    bodies=[sm.decode_message(data.encode('ascii')) for data in intent['messages']]
    require(len(bodies)==3 and {b['recipient'] for b in bodies}==PEERS and len({b['id'] for b in bodies})==3,'Incorrect fan-out')
    first=bodies[0];require(all(b['version']==2 and b['sender']=='raspad' and b['path']==path and b['changes']=={'show':show} and b['event_id']==first['event_id'] and b['logical_clock']==first['logical_clock'] for b in bodies),'Incorrect event')
    return {'show':show,'version':[first['logical_clock'],first['sender'],first['event_id']]}


def write_event(conn,settings,path,expected,show,intent_path):
    """Private intent is durable before commit; never reissue an uncertain write."""
    require(settings.hostname=='raspad' and settings.enabled,'Wrong edit source')
    with restore.restore_guard(restore.connection_path(conn),exclusive=False),sd._transaction(conn):
        require(state(conn,path)==expected and expected['show'] is not show,'Photo changed since verification; do not overwrite')
        peers=sr.recipients(conn,settings);require(set(peers)==PEERS,'Unexpected registry')
        data=so.queue_edit_in_transaction(conn,sender=settings.hostname,recipients=peers,path=path,changes={'show':show})
        intent={'messages':[d.decode('ascii') for d in data],'path':path,'before':expected,'show':show}
        validate_intent(intent,path,show)
        s.c.durable_json(intent_path,intent)
    return intent


def committed_intent(conn,intent,path,show):
    expected=validate_intent(intent,path,show)
    for data in intent['messages']:
        raw=data.encode('ascii');b=sm.decode_message(raw)
        row=conn.execute('SELECT data FROM sync_message_outbox WHERE message_id=?',(b['id'],)).fetchone()
        require(row is not None and row[0]==raw,'Intent not fully committed; stop for review, do not reissue')
    require(state(conn,path)==expected,'Current photo version differs from test event; stop for review')
    return expected


def verify_exact(entries,report,intent,baseline):
    ids={sm.decode_message(d.encode('ascii'))['id']:d for d in intent['messages']}
    require(set(entries)-set(baseline)==set(ids),'Unexpected additional or missing messages; do not overwrite')
    require(all(entries[mid]['data']==data for mid,data in ids.items()),'Test message bytes changed')
    return live.verify_new_edit(entries,report,baseline)


def read_retry(q,stage):
    for _ in range(2):
        try:return live.rpc(q,stage)
        except (OSError,ValueError,sqlite3.OperationalError,subprocess.SubprocessError):
            print('Read-only observation retry:',q['host'],stage,flush=True);time.sleep(2)
    return live.rpc(q,stage)


def audit(requests,folder,baseline,intent=None):
    output=folder/('audit-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    summary=live.coordinate(requests,output,baseline=baseline if intent else None,call=read_retry)
    entries=s.a.private_json(output/'messages.json');report=s.a.private_json(output/'evidence.json')
    require(set(baseline)<=set(entries) and all(entries[k]['data']==v['data'] for k,v in baseline.items()),'Baseline changed')
    if intent is None:require(set(entries)==set(baseline),'Additional edits exist; start from reviewed baseline')
    bad={'transport_error','receipt_mismatch','ack_without_verified_receipt','field_value_mismatch'}
    require(not bad.intersection(summary['states']),'Inconsistent live audit evidence')
    return entries,report,summary


def wait_delivery(requests,folder,baseline,intent):
    deadline=time.monotonic()+360
    while True:
        entries,report,_=audit(requests,folder,baseline,intent)
        result=verify_exact(entries,report,intent,baseline)
        print(json.dumps(result,sort_keys=True),flush=True)
        if result['passed']:return entries,result
        if time.monotonic() >= deadline:
            raise RuntimeError('Delivery still pending; use --resume, not --run')
        time.sleep(15)


def open_source(q):
    _,catalog,settings,_=context(q)
    return sqlite3.connect(catalog.as_uri()+'?mode=rw',uri=True,timeout=.25),settings


def current_states(requests,paths):
    return {h:rpc(dict(requests[h],paths=paths),'states') for h in HOSTS}


def ensure_event(q,folder,name,path,before,show):
    p=folder/(name+'-intent.json');conn,settings=open_source(q)
    with closing(conn):
        if p.exists():
            intent=s.a.private_json(p)
            require(intent['before']==before and intent['path']==path and intent['show'] is show,'Saved intent differs from plan')
        else:intent=write_event(conn,settings,path,before,show,p)
        committed_intent(conn,intent,path,show)
    return intent


def run(requests,folder,baseline):
    q=requests['raspad'];planfile=folder/'plan.json'
    if not planfile.exists():
        audit(requests,folder,baseline)
        excluded=[sm.decode_message(r['data'].encode('ascii'))['path'] for r in baseline.values()]
        paths=rpc(dict(q,excluded=excluded),'candidates');plan=matching(current_states(requests,paths));s.c.durable_json(planfile,plan)
    else:plan=s.a.private_json(planfile)
    path=plan['path'];before=plan['before'];print('Test photo SHA256:',hashlib.sha256(path.encode()).hexdigest(),flush=True)
    if not (folder/'hide-intent.json').exists():
        require(all(v.get(path)==before for v in current_states(requests,[path]).values()),'Candidate changed before hide')
        audit(requests,folder,baseline)
    # Resume after a restoration intent must not revalidate the now-superseded hide state.
    if not (folder/'restore-intent.json').exists():
        hide=ensure_event(q,folder,'hide',path,before,False)
        hide_entries,hide_result=wait_delivery(requests,folder,baseline,hide)
        if not (folder/'hide-verified.json').exists():s.c.durable_json(folder/'hide-verified.json',{'messages':hide_entries,'result':hide_result})
        hidden=validate_intent(hide,path,False)
        require(all(v.get(path)==hidden for v in current_states(requests,[path]).values()),'Photo changed before restoration; stop for review')
    else:
        hide=s.a.private_json(folder/'hide-intent.json');hidden=validate_intent(hide,path,False)
    record=s.a.private_json(folder/'hide-verified.json');require(record['result']['passed'] is True,'Hide not verified')
    hide_entries=record['messages'];restored=ensure_event(q,folder,'restore',path,hidden,True)
    entries,result=wait_delivery(requests,folder,hide_entries,restored)
    require(all(v.get(path)==validate_intent(restored,path,True) for v in current_states(requests,[path]).values()),'Final visibility mismatch')
    summary={'hide':record['result'],'restore':result,'original_count':len(baseline),'new_messages':len(entries)-len(baseline),'visibility_restored':True,'clevo_contacted':False}
    if not (folder/'summary.json').exists():s.c.durable_json(folder/'summary.json',summary)
    return summary
