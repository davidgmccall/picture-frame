"""Dormant durable delivery helpers for immutable synchronization messages.

All SQLite connections must refer to local catalogs. Transport paths may be
on rclone. A local publication is never counted as recipient delivery.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile

from pictureframe import sync_messages as sm


@contextmanager
def _transaction(connection):
    if connection.in_transaction:
        raise ValueError('Delivery requires an idle connection')
    connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        connection.execute('COMMIT')
    except BaseException:
        if connection.in_transaction:
            connection.execute('ROLLBACK')
        raise


def _file_catalog(connection):
    path = next(row[2] for row in connection.execute('PRAGMA database_list') if row[1] == 'main')
    if not path:
        raise ValueError('Delivery requires a file-backed local catalog')
    return Path(path).name


def _has_table(connection, name):
    return connection.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?', (name,)).fetchone() is not None


def enqueue(connection, data, *, sender):
    """Queue exact message bytes in the caller's active transaction.

    The caller must commit or roll back both the local edit and this enqueue.
    No transport operations occur here. Reusing an ID with other bytes fails.
    """
    body = sm.decode_message(data)
    if body['sender'] != sender:
        raise ValueError('Incorrect outbox sender')
    if not connection.in_transaction:
        raise ValueError('Enqueue requires a caller-owned transaction')
    _file_catalog(connection)
    connection.execute('''CREATE TABLE IF NOT EXISTS sync_message_outbox (
        message_id TEXT PRIMARY KEY, sender TEXT NOT NULL,
        data BLOB NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        acknowledged INTEGER NOT NULL DEFAULT 0 CHECK(acknowledged IN (0,1)))''')
    existing = connection.execute('SELECT data FROM sync_message_outbox WHERE message_id=?', (body['id'],)).fetchone()
    if existing is not None:
        if existing[0] != data:
            raise ValueError('Outbox message ID reused with different content')
        return False
    connection.execute('INSERT INTO sync_message_outbox(message_id,sender,data) VALUES (?,?,?)',
                       (body['id'], sender, data))
    return True


def acknowledgement_bytes(data):
    """Deterministic expected acknowledgement, not evidence of delivery by itself."""
    body = sm.decode_message(data)
    ack = dict(version=1, kind='receipt', id=body['id'], sender=body['recipient'],
               recipient=body['sender'], catalog=body['catalog'],
               message_sha256=hashlib.sha256(data).hexdigest())
    canonical = json.dumps(ack, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    envelope = dict(body=ack, sha256=hashlib.sha256(canonical).hexdigest())
    return json.dumps(envelope, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii') + b'\n'


def acknowledgement_name(data):
    body = sm.decode_message(data)
    return f"pf-ack-v1-{body['id']}-{hashlib.sha256(data).hexdigest()}.json"


def _read(path):
    with Path(path).open('rb') as stream:
        return stream.read(sm.MAX_BYTES + 1)


def _publish_ack(directory, data):
    destination = Path(directory) / acknowledgement_name(data)
    expected = acknowledgement_bytes(data)
    if destination.exists():
        if _read(destination) != expected:
            raise ValueError('Existing acknowledgement has unexpected content')
        return destination
    fd, temporary = tempfile.mkstemp(prefix='.pf-ack-', suffix='.part', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(expected)
        if destination.exists():
            if _read(destination) != expected:
                raise ValueError('Existing acknowledgement has unexpected content')
        else:
            os.replace(temporary, destination)
        return destination
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def publish_receipt(connection, directory, data, *, recipient, catalog):
    """Publish only after finding the exact committed recipient receipt.

    Returns None for a message that has not been applied. Retry this operation
    after a lost acknowledgement, including after duplicate consumption.
    """
    body = sm.decode_message(data)
    if (body['recipient'], body['catalog']) != (recipient, catalog):
        raise ValueError('Incorrect receipt routing')
    if connection.in_transaction or _file_catalog(connection) != catalog:
        raise ValueError('Receipt requires the addressed idle local catalog')
    if not _has_table(connection, 'sync_message_receipts'):
        return None
    receipt = connection.execute('''SELECT sha256,sender,created_ns FROM sync_message_receipts
        WHERE recipient=? AND catalog=? AND message_id=?''',
        (recipient, catalog, body['id'])).fetchone()
    if receipt is None:
        return None
    if tuple(receipt) != (hashlib.sha256(data).hexdigest(), body['sender'], body['created_ns']):
        raise ValueError('Committed receipt does not match message')
    return _publish_ack(directory, data)


def status(connection, *, sender):
    """Return local counts; acknowledged means matching receipt file observed."""
    if not _has_table(connection, 'sync_message_outbox'):
        return {'pending': 0, 'acknowledged': 0, 'attempts': 0}
    pending, delivered, attempts = connection.execute('''SELECT
        COALESCE(SUM(1-acknowledged),0),COALESCE(SUM(acknowledged),0),COALESCE(SUM(attempts),0)
        FROM sync_message_outbox WHERE sender=?''', (sender,)).fetchone()
    return dict(pending=pending, acknowledged=delivered, attempts=attempts)


def deliver_pending(connection, directory, *, sender, limit=32):
    """Attempt one bounded batch; caller schedules retries outside the GUI.

    No SQLite write transaction is held during transport I/O. Pending records
    are retained even after successful publication. Failed items rotate behind
    less-attempted items. A matching receipt, not publication, marks delivery.
    Neither local outbox records nor remote messages/acks are deleted.
    """
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError('Invalid delivery batch size')
    if connection.in_transaction:
        raise ValueError('Delivery requires an idle connection')
    _file_catalog(connection)
    result = dict(published=0, acknowledged=0, errors={})
    if not _has_table(connection, 'sync_message_outbox'):
        return result
    # No pending work is a read-only observation, not a reservation. A new
    # enqueue after this check will be discovered on the next worker cycle.
    if connection.execute('''SELECT 1 FROM sync_message_outbox
            WHERE sender=? AND acknowledged=0 LIMIT 1''', (sender,)).fetchone() is None:
        return result
    with _transaction(connection):
        batch = connection.execute('''SELECT message_id,data FROM sync_message_outbox
            WHERE sender=? AND acknowledged=0 ORDER BY attempts,rowid LIMIT ?''', (sender, limit)).fetchall()
        connection.executemany('UPDATE sync_message_outbox SET attempts=attempts+1 WHERE message_id=?',
                               [(row[0],) for row in batch])
    for identifier, data in batch:
        try:
            body = sm.decode_message(data)
            if body['id'] != identifier or body['sender'] != sender:
                raise ValueError('Outbox row does not match message')
            try:
                ack = _read(Path(directory) / acknowledgement_name(data))
            except FileNotFoundError:
                sm.publish_message(directory, data)
                result['published'] += 1
                continue
            if ack != acknowledgement_bytes(data):
                raise ValueError('Invalid acknowledgement content')
        except (OSError, ValueError) as error:
            result['errors'][identifier] = str(error)
            continue
        with _transaction(connection):
            updated = connection.execute('''UPDATE sync_message_outbox SET acknowledged=1
                WHERE message_id=? AND sender=? AND data=? AND acknowledged=0''',
                (identifier, sender, data))
            result['acknowledged'] += updated.rowcount
    return result
