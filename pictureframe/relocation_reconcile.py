"""Reconcile one verified relocation in a legacy clevo catalog, explicitly applied.

Never merges a second indexed identity or changes photos/remote storage.
"""
import argparse
from contextlib import ExitStack, closing
import json
import math
import os
from pathlib import Path
import re
import sqlite3

from . import relocation_receipt as receipt
from . import missing_file_cleanup as cleanup
from . import missing_file_audit as audit

PICTURE_COLUMNS = {'id','path','timestamp','year','month','day','rotation','show',
                   'lastShownTS','width','height','dimensions_file_stamp','rotation_mirror',
                   'text_only','text_scan_stamp','face_scan_key','face_bounds'}

def file_stamp(value):
    return f'{value[3]}:{value[4]}:{value[2]}'


def valid_bounds(value):
    if value is None:
        return True
    try:
        bounds = json.loads(value)
        return (isinstance(bounds,list) and len(bounds)==4 and
                all(type(v) in (int,float) and math.isfinite(v) for v in bounds) and
                0 <= bounds[0] < bounds[2] <= 1 and 0 <= bounds[1] < bounds[3] <= 1)
    except (TypeError, ValueError, OverflowError):
        return False


def changes(conn, row, record, actual):
    old = file_stamp(record['content']['stamp']); new = file_stamp(actual['stamp'])
    result = {'path': record['destination']}
    dims = (row['dimensions_file_stamp'] == old and
            all(type(row[k]) is int and row[k] > 0 for k in ('width','height')))
    result['dimensions_file_stamp'] = new if dims else None
    result['text_scan_stamp'] = new if row['text_scan_stamp']==old and row['text_only'] in (0,1) else None
    result['face_scan_key'] = None
    try:
        key = json.loads(row['face_scan_key'])
    except (TypeError, ValueError):
        key = None
    if (dims and isinstance(key,list) and len(key)==4 and
        key[:3]==[old,row['rotation'],row['rotation_mirror']] and
        isinstance(key[3],str) and re.fullmatch('[0-9a-f]{64}',key[3]) and valid_bounds(row['face_bounds'])):
        result['face_scan_key'] = conn.execute('SELECT json_array(?,?,?,?)',
            (new,row['rotation'],row['rotation_mirror'],key[3])).fetchone()[0]
    return result


def reconcile(root, dropbox, db, runtime, record, output, *, apply=False, _locks_held=False):
    db = db.resolve(strict=True)
    if not runtime.is_dir() or runtime.is_symlink():
        raise ValueError('Detection runtime unavailable')
    output.mkdir(mode=0o700, exist_ok=False)
    with ExitStack() as stack:
        for lock in (() if _locks_held else (runtime/'operation.lock', Path(str(db)+'.scan.lock'), Path(str(db)+'.sync-restore.lock'))):
            stack.enter_context(cleanup.lock(lock))
        con = stack.enter_context(closing(sqlite3.connect(db.as_uri()+'?mode=rw',uri=True,timeout=15)))
        con.execute('PRAGMA foreign_keys=ON')
        con.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
        try:
            schema = cleanup.schema(con)
            cleanup.check(con)
            columns = [r[1] for r in con.execute('PRAGMA table_info(pictures)')]
            if set(columns)!=PICTURE_COLUMNS:
                raise ValueError('Unexpected pictures columns')
            if [r[1] for r in con.execute('PRAGMA table_info(text_keeps)')]!=['path']:
                raise ValueError('Unexpected text_keeps columns')
            evidence = receipt.verify(root,dropbox,db,record)
            row_id, old_path = evidence['catalog']['source_rows'][0]
            dest = record['destination']
            report = {'version':1,'id':row_id,'source':old_path,'destination':dest,
                      'applied':False,'backup':None,'classification':'verified','apply_requested':apply}
            if evidence['catalog']['destination_rows']:
                report.update(classification='destination_already_indexed',conflicts=evidence['catalog']['destination_rows'])
                con.rollback(); cleanup.write_report(output/'result.json',report); return report
            row = dict(zip(columns, con.execute('SELECT * FROM pictures WHERE id=? AND path=?',(row_id,old_path)).fetchone()))
            # Preserve exact path-based override; reject ambiguous alias overrides.
            source_aliases = receipt.aliases(old_path); dest_aliases = receipt.aliases(dest)
            keys = [r[0] for r in con.execute('SELECT path FROM text_keeps WHERE path IN ('+','.join('?' for _ in source_aliases+dest_aliases)+')',source_aliases+dest_aliases)]
            if any(k in dest_aliases or k!=old_path for k in keys):
                report.update(classification='text_keep_conflict',conflicts=keys)
                con.rollback(); cleanup.write_report(output/'result.json',report); return report
            actual = receipt.digest(root,dropbox,dest,False)
            if any(actual[k]!=record['content'][k] for k in ('sha256','size')):
                raise ValueError('Destination changed')
            updates = changes(con,row,record,actual)
            report['cache_rebound'] = [k for k in updates if k!='path' and updates[k] is not None]
            report['text_keep_moved'] = bool(keys)
            if not apply:
                con.rollback(); cleanup.write_report(output/'result.json',report); return report
            before = cleanup.snapshot(con)
            backup = output/'before-relocation.db'
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=15)) as src, closing(sqlite3.connect(backup)) as dst:
                src.backup(dst); cleanup.check(dst)
                if cleanup.schema(dst)!=schema or cleanup.snapshot(dst)!=before:
                    raise ValueError('Backup differs from locked catalog')
            with backup.open('rb') as stream: os.fsync(stream.fileno())
            report['backup']={'path':str(backup),'sha256':cleanup.sha256(backup)}
            cleanup.write_report(output/'intent.json',report)
            fd=os.open(output,os.O_RDONLY|os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
            # Recheck file bytes and both storage/catalog identities after backup.
            fresh=receipt.verify(root,dropbox,db,record)
            if {k:v for k,v in fresh.items() if k!='verified'}!={k:v for k,v in evidence.items() if k!='verified'}:
                raise ValueError('Evidence changed')
            if receipt.digest(root,dropbox,dest,False)!=actual:
                raise ValueError('Destination changed during backup')
            cur=con.execute('UPDATE pictures SET '+','.join(k+'=?' for k in updates)+' WHERE id=? AND path=?',(*updates.values(),row_id,old_path))
            if cur.rowcount!=1:
                raise ValueError('Original row changed')
            if keys:
                if con.execute('UPDATE text_keeps SET path=? WHERE path=?',(dest,old_path)).rowcount!=1:
                    raise ValueError('Text keep changed')
            expected=dict(before)
            expected['pictures']=[tuple(updates.get(k,v) for k,v in zip(columns,r)) if r[columns.index('id')]==row_id else r for r in before['pictures']]
            # text_keeps uses an ordinary rowid table; update preserves its rowid.
            expected['text_keeps']=[(dest,) if r==(old_path,) else r for r in before['text_keeps']]
            cleanup.check(con)
            if cleanup.schema(con)!=schema or cleanup.snapshot(con)!=expected:
                raise ValueError('Unexpected catalog changes')
            if (receipt.identity(db)!=record['catalog_before']['identity'] or
                receipt.identity(root)!=record['root_identity'] or
                receipt.identity(dropbox)!=record['dropbox_identity'] or
                receipt.mapped(root,dropbox,record['source'],True)[1]!=record['source_anchor'] or
                receipt.mapped(root,dropbox,old_path,True)[1]!=record['source_anchor'] or
                receipt.mapped(root,dropbox,dest,False)[1]!=record['destination_anchor'] or
                audit.probe(root,record['source'])!='missing' or
                receipt.digest(root,dropbox,dest,False)!=actual):
                raise ValueError('Storage changed before commit')
            con.commit(); report.update(applied=True,classification='reconciled')
            cleanup.write_report(output/'result.json',report); return report
        except BaseException:
            if con.in_transaction: con.rollback()
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('receipt',type=Path); parser.add_argument('output',type=Path)
    parser.add_argument('--apply',action='store_true'); args=parser.parse_args()
    os.umask(0o077)
    import socket
    if socket.gethostname().split('.')[0]!='clevo':
        raise SystemExit('clevo only')
    home=Path.home(); runtime=Path(os.environ.get('XDG_STATE_HOME',home/'.local/state'))/'picture-frame/detection-runtime'
    result=reconcile(home/'Pictures',home/'Dropbox',home/'Pictures/.frame.dropbox.db',runtime,receipt.read_receipt(args.receipt),args.output,apply=args.apply)
    print(json.dumps(result,ensure_ascii=True,sort_keys=True))
    print('REPORT:',args.output/'result.json')
    if args.apply and not result['applied']: raise SystemExit(3)

if __name__=='__main__': main()
