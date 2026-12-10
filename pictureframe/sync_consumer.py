"""Dormant recipient-side transactional application of metadata messages."""
import hashlib
from pathlib import Path
import sqlite3

from pictureframe import sync_messages, sync_ordering

APPLIED = 'applied'
DUPLICATE = 'duplicate'
DEFERRED = 'deferred'


class MessageConflict(ValueError):
    """A previously received ID was reused with a different payload."""


def _resolve_photo(connection, path):
    """Prefer exact paths; recognize the existing Camera Uploads alias."""
    if path.startswith('Camera Uploads/'):
        alternate = 'CameraUploads/' + path.removeprefix('Camera Uploads/')
    elif path.startswith('CameraUploads/'):
        alternate = 'Camera Uploads/' + path.removeprefix('CameraUploads/')
    else:
        alternate = path
    row = connection.execute(
        'SELECT path FROM pictures WHERE path IN (?, ?) ORDER BY path = ? DESC LIMIT 1',
        (path, alternate, path)).fetchone()
    return None if row is None else row[0]


def consume_message(connection, data, *, recipient, catalog):
    """Apply one validated message to an idle, caller-owned LOCAL catalog.

    Caller must supply a real local SQLite connection with a bounded busy
    timeout, not a connection to Dropbox. Never deletes the transport file.
    Return applied, duplicate or deferred only after the transaction ends.
    A deferred message has no receipt and can be retried after a scan.
    """
    body = sync_messages.decode_message(data)
    if body['recipient'] != recipient or body['catalog'] != catalog:
        raise ValueError('Message is not addressed to this recipient/catalog')
    if connection.in_transaction:
        raise ValueError('Consumer requires an idle connection')
    # Guard against accidentally applying a message to a different catalog.
    main = next(row[2] for row in connection.execute('PRAGMA database_list') if row[1] == 'main')
    if not main or Path(main).name != catalog:
        raise ValueError('Connection is not the addressed file-backed catalog')
    digest = hashlib.sha256(data).hexdigest()
    key = (recipient, catalog, body['id'])
    # Receipts are immutable and retained across guarded catalog restores.
    # An exact committed receipt needs no write lock; the slow path rechecks
    # after BEGIN IMMEDIATE in case another consumer committed meanwhile.
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_message_receipts'").fetchone():
        receipt = connection.execute('''SELECT sha256 FROM sync_message_receipts
            WHERE recipient=? AND catalog=? AND message_id=?''', key).fetchone()
        if receipt is not None:
            if receipt[0] != digest:
                raise MessageConflict('Message ID reused with different content')
            return DUPLICATE
    connection.execute('BEGIN IMMEDIATE')
    try:
        connection.execute('''CREATE TABLE IF NOT EXISTS sync_message_receipts (
            recipient TEXT NOT NULL, catalog TEXT NOT NULL, message_id TEXT NOT NULL,
            sha256 TEXT NOT NULL, sender TEXT NOT NULL, created_ns INTEGER NOT NULL,
            PRIMARY KEY(recipient, catalog, message_id))''')
        receipt = connection.execute('''SELECT sha256 FROM sync_message_receipts
            WHERE recipient=? AND catalog=? AND message_id=?''', key).fetchone()
        if receipt is not None:
            if receipt[0] != digest:
                raise MessageConflict('Message ID reused with different content')
            result = DUPLICATE
        else:
            path = _resolve_photo(connection, body['path'])
            if path is None:
                # Roll back even the lazy schema creation on a deferred message.
                connection.execute('ROLLBACK')
                return DEFERRED
            sync_ordering.apply_fields(connection, path, body)
            connection.execute('''INSERT INTO sync_message_receipts
                (recipient, catalog, message_id, sha256, sender, created_ns) VALUES (?, ?, ?, ?, ?, ?)''',
                               (*key, digest, body['sender'], body['created_ns']))
            result = APPLIED
        # SQL COMMIT also works on Python connections with autocommit=True.
        connection.execute('COMMIT')
        return result
    except BaseException as error:
        if connection.in_transaction:
            try:
                connection.execute('ROLLBACK')
            except sqlite3.Error as rollback_error:
                error.add_note(f'Consumer rollback failed: {rollback_error}')
        raise


def consume_file(connection, path, *, recipient, catalog):
    """Validate a final filename and its exact bytes; leave the file untouched."""
    path = Path(path)
    if not sync_messages.NAME_PATTERN.fullmatch(path.name):
        raise ValueError('Not a published message filename')
    with path.open('rb') as stream:
        data = stream.read(sync_messages.MAX_BYTES + 1)
    if sync_messages.message_name(data) != path.name:
        raise ValueError('Message filename does not match content')
    return consume_message(connection, data, recipient=recipient, catalog=catalog)
