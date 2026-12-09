"""Transactional baseline rehearsal on verified, private catalog copies only."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import uuid

from pictureframe import sync_migration as m, sync_reconcile as r
from pictureframe import sync_ordering as so, sync_delivery as sd, sync_messages as sm
from pictureframe import sync_registry as sr


def load(plan_file, review_dir, expected_digest, replacement_catalogs):
    data = Path(plan_file).read_bytes()
    if r.digest(data) != expected_digest:
        raise ValueError('Plan digest mismatch')
    plan = json.loads(data)
    if plan['format'] != 1 or plan['executable'] is not False or plan['production_modified'] is not False:
        raise ValueError('Expected preliminary non-executable plan')
    if set(plan['catalogs']) != set(r.HOSTS) or set(plan['replacement_hosts']) != set(replacement_catalogs) or set(r.HOSTS) & set(replacement_catalogs):
        raise ValueError('Unexpected roster')
    roster = dict(plan['catalogs'], **replacement_catalogs)
    for h, c in roster.items():
        sr._host(h); sr._catalog(c)
    reports = {}
    for h in r.HOSTS:
        raw = (Path(review_dir)/(h+'.json')).read_bytes()
        if r.digest(raw) != plan['inventory_sha256'][h]:
            raise ValueError('Inventory digest mismatch')
        report = r.decode(raw,h)
        if report['catalog'] != roster[h] or {n:i['sha256'] for n,i in report['imports'].items()} != plan['legacy_import_sha256']:
            raise ValueError('Inventory route or imports mismatch')
        reports[h] = report
    review = m.review(list(reports.values()),migrating=r.HOSTS,replacements=plan['replacement_hosts'])
    expected = {p:dict(v) for p,v in review['uncontested'].items()}
    decisions = {(d['path'],d['field']):d for d in plan['decisions']}
    if len(decisions)!=len(plan['decisions']) or set(decisions)!={(c['path'],c['field']) for c in review['conflicts']}:
        raise ValueError('Incomplete decisions')
    for c in review['conflicts']:
        d=decisions[c['path'],c['field']]
        if any(d[k]!=v for k,v in c.items()) or d['selected'] not in [o['value'] for o in c['options']]:
            raise ValueError('Decision mismatch')
        expected.setdefault(c['path'],{})[c['field']]=d['selected']
    if expected != plan['baseline']:
        raise ValueError('Baseline differs from reviewed decisions')
    for h, report in reports.items():
        edits, absent = {}, {}
        for path, fields in expected.items():
            old=report['local_rows'].get(path,{})
            if 'rotation' not in old:
                absent[path]=fields
            else:
                delta={f:v for f,v in fields.items() if old.get(f)!=v}
                if delta: edits[path]={'expected':old,'desired':delta}
        if edits!=plan['changes'][h] or absent!=plan['deferred'][h]:
            raise ValueError('Plan delta mismatch')
    return plan,reports,roster


def _rows(conn):
    """Same metadata semantics as inventory, inside the write transaction."""
    columns={row[1] for row in conn.execute('PRAGMA table_info(pictures)')}
    if not {'path','rotation','rotation_mirror','show'} <= columns:
        raise ValueError('Current catalog schema required')
    rows, paths = {}, {}
    for path, rotation, mirror, show in conn.execute('SELECT path,rotation,rotation_mirror,show FROM pictures'):
        key=m.canonical_path(path)
        if key in paths or type(show) is not int or show not in (0,1):
            raise ValueError('Ambiguous or invalid catalog row')
        paths[key]=path
        rows[key]={'rotation':[rotation,mirror],'show':bool(show),'keep_text':False}
    for path, in conn.execute('SELECT path FROM text_keeps'):
        rows.setdefault(m.canonical_path(path),{})['keep_text']=True
    r.read_rows(rows)
    return rows,paths


def _changes(fields):
    changes={}
    if 'rotation' in fields:
        angle, mirror=fields['rotation']
        changes.update(rotation=angle,rotation_mirror=None if mirror is None else bool(mirror))
    for f in ('show','keep_text'):
        if f in fields: changes[f]=fields[f]
    return changes


def _event(digest,path):
    # Stable UUID4-shaped identifier from approved baseline + canonical path.
    return uuid.UUID(bytes=hashlib.sha256((digest+'\0'+path).encode()).digest()[:16],version=4).hex


def _initialize(conn,host,roster):
    # Same schemas as registry, consumer and delivery; no nested transactions.
    conn.execute('CREATE TABLE sync_registry_identity (singleton INTEGER PRIMARY KEY CHECK(singleton=1), hostname TEXT NOT NULL, catalog TEXT NOT NULL)')
    conn.execute('INSERT INTO sync_registry_identity VALUES (1,?,?)',(host,roster[host]))
    conn.execute('CREATE TABLE sync_host_registry (hostname TEXT PRIMARY KEY, catalog TEXT NOT NULL)')
    conn.executemany('INSERT INTO sync_host_registry VALUES (?,?)',[(h,c) for h,c in sorted(roster.items()) if h!=host])
    conn.execute('''CREATE TABLE sync_message_receipts (recipient TEXT NOT NULL, catalog TEXT NOT NULL, message_id TEXT NOT NULL, sha256 TEXT NOT NULL, sender TEXT NOT NULL, created_ns INTEGER NOT NULL, PRIMARY KEY(recipient,catalog,message_id))''')
    conn.execute('''CREATE TABLE sync_message_outbox (message_id TEXT PRIMARY KEY, sender TEXT NOT NULL, data BLOB NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, acknowledged INTEGER NOT NULL DEFAULT 0 CHECK(acknowledged IN (0,1)))''')
    so._schema(conn)
    conn.execute('UPDATE sync_logical_clock SET counter=1 WHERE singleton=1')


def _apply(conn,host,plan,reports,roster,digest,*,checkpoint=lambda:None,precondition=lambda:None):
    """Transaction engine; production caller must hold cutover safeguards."""
    if sd._file_catalog(conn)!=roster[host] or conn.execute('PRAGMA journal_mode').fetchone()[0]!='delete':
        raise ValueError('Wrong catalog identity or journal mode')
    with sd._transaction(conn):
        precondition()
        if any(n.lower().startswith('sync_') for n, in conn.execute('SELECT name FROM sqlite_master')):
            raise ValueError('Existing synchronization history')
        rows, paths = _rows(conn)
        if rows != reports[host]['local_rows']:
            raise ValueError('Stale plan: catalog metadata changed')
        _initialize(conn,host,roster)
        versions, queued = [], 0
        for path, fields in sorted(plan['baseline'].items()):
            changes=_changes(fields)
            owners=sorted(h for h in r.HOSTS if 'rotation' in reports[h]['local_rows'].get(path,{}))
            if not owners:
                raise ValueError("No catalog contains baseline photo; review required")
            owner=owners[0] if owners else sorted(r.HOSTS)[0]
            event=_event(digest,path)
            # Validate protocol values including path and grouped rotation/mirror.
            target=next(h for h in roster if h!=owner)
            sm.new_message(sender=owner,recipient=target,catalog=roster[target],path=path,changes=changes,logical_clock=1,event_id=event)
            if path in paths:
                actual=paths[path]
                for field, values in so._groups(changes):
                    if rows[path].get(field)!=fields[field]:
                        so._write(conn,actual,field,values)
                    versions.append((actual,field,1,owner,event,sm._canonical(values)))
            if host==owner:
                for recipient in r.HOSTS:
                    if recipient!=host and path in plan['deferred'][recipient]:
                        data=sm.new_message(sender=host,recipient=recipient,catalog=roster[recipient],path=path,changes=changes,logical_clock=1,event_id=event)
                        sd.enqueue(conn,data,sender=host); queued+=1
        # Keep-only orphans already present are preserved; no phantom photo rows.
        conn.executemany('INSERT INTO sync_field_versions VALUES (?,?,?,?,?,?)',versions)
        current,_ = _rows(conn)
        if set(current)!=set(rows) or any(current[p].get(f)!=v for p in paths for f,v in plan['baseline'][p].items()):
            raise ValueError('Baseline verification failed')
        if conn.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('Catalog integrity or foreign key check failed')
        checkpoint()
    return {'changed_paths':len(plan['changes'][host]),'deferred_paths':len(plan['deferred'][host]),'field_versions':len(versions),'outbox_messages':queued,'logical_clock':1}


def rehearse_host(source,output,*,host,plan,reports,roster,digest):
    """Copy a preserved snapshot into a NEW private directory; never edit source."""
    source,output=Path(source),Path(output).absolute()
    m.local(source); m.local(output.parent)
    m.sidecars(source)
    if source.is_symlink() or not source.is_file() or m.sha(source)!=reports[host]['local_sha256']:
        raise ValueError('Preserved snapshot digest mismatch')
    output.mkdir(mode=0o700,exist_ok=False)
    backup=output/'recovery.db'
    shutil.copyfile(source,backup)
    os.chmod(backup,0o600)
    if m.sha(backup)!=reports[host]['local_sha256'] or m.metadata(backup)!=reports[host]['local_rows']:
        raise ValueError('Recovery backup verification failed')
    staged=output/roster[host]
    if staged==backup or staged.name=='result.json':
        raise ValueError('Reserved rehearsal filename')
    shutil.copyfile(backup,staged); os.chmod(staged,0o600)
    with closing(sqlite3.connect(staged.as_uri()+'?mode=rw',uri=True,timeout=.25)) as conn:
        result=_apply(conn,host,plan,reports,roster,digest)
    m.sidecars(staged)
    if m.sha(source)!=reports[host]['local_sha256'] or m.sha(backup)!=reports[host]['local_sha256']:
        raise ValueError('Preserved backup changed')
    result.update(host=host,backup_sha256=m.sha(backup),staged_sha256=m.sha(staged),production_modified=False)
    r.write_json(output/'result.json',result)
    return result
