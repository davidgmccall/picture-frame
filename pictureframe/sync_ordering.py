"""Logical versions for dormant metadata synchronization, using local SQLite only."""
import uuid
from pictureframe import sync_messages as sm, sync_delivery


def _schema(connection):
    connection.execute('''CREATE TABLE IF NOT EXISTS sync_logical_clock (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), counter INTEGER NOT NULL)''')
    connection.execute('INSERT OR IGNORE INTO sync_logical_clock VALUES (1,0)')
    connection.execute('''CREATE TABLE IF NOT EXISTS sync_field_versions (
        path TEXT NOT NULL, field TEXT NOT NULL, counter INTEGER NOT NULL,
        sender TEXT NOT NULL, event_id TEXT NOT NULL, value BLOB NOT NULL,
        PRIMARY KEY(path,field))''')


def _groups(changes):
    if 'rotation' in changes:
        yield 'rotation', {'rotation': changes['rotation'], 'rotation_mirror': changes['rotation_mirror']}
    for field in ('show', 'keep_text'):
        if field in changes:
            yield field, {field: changes[field]}


def _write(connection, path, field, changes):
    if field == 'rotation':
        connection.execute('UPDATE pictures SET rotation=?, rotation_mirror=? WHERE path=?',
                           (changes['rotation'], changes['rotation_mirror'], path))
    elif field == 'show':
        connection.execute('UPDATE pictures SET show=? WHERE path=?', (changes['show'], path))
    else:
        connection.execute('INSERT OR IGNORE INTO text_keeps(path) VALUES (?)', (path,))


def apply_fields(connection, path, body):
    """Apply inside the consumer's transaction; receipts are committed separately within it.

    V1 messages keep arrival-order semantics only for fields without a V2 version.
    V2 order is (Lamport counter, sender, event UUID), independent of wall time.
    """
    if not connection.in_transaction:
        raise ValueError('Field updates require an active transaction')
    _schema(connection)
    version = None
    if body['version'] == 2:
        version = (body['logical_clock'], body['sender'], body['event_id'])
        connection.execute('UPDATE sync_logical_clock SET counter=max(counter,?) WHERE singleton=1', (version[0],))
    for field, changes in _groups(body['changes']):
        previous = connection.execute('SELECT counter,sender,event_id,value FROM sync_field_versions WHERE path=? AND field=?', (path, field)).fetchone()
        if version is None:
            if previous is None:
                _write(connection, path, field, changes)
            continue
        value = sm._canonical(changes)
        if previous is not None:
            prior = tuple(previous[:3])
            if version == prior and previous[3] != value:
                raise ValueError('Conflicting values for the same field version')
            if version <= prior:
                continue
        _write(connection, path, field, changes)
        connection.execute('''INSERT INTO sync_field_versions(path,field,counter,sender,event_id,value)
            VALUES (?,?,?,?,?,?) ON CONFLICT(path,field) DO UPDATE SET
            counter=excluded.counter,sender=excluded.sender,event_id=excluded.event_id,value=excluded.value''',
            (path, field, *version, value))


def queue_edit(connection, *, sender, recipients, path, changes):
    """Commit local metadata, logical version and durable fan-out as a unit.

    recipients maps configured hostnames (including offline hosts) to catalog
    basenames. No transport or host discovery happens in this transaction.
    Caller supplies an idle local connection with a bounded busy timeout.
    """
    with sync_delivery._transaction(connection):
        return queue_edit_in_transaction(connection, sender=sender, recipients=recipients,
                                         path=path, changes=changes)


def queue_edit_in_transaction(connection, *, sender, recipients, path, changes):
    """Queue an edit inside the caller's transaction (caller owns rollback)."""
    from pictureframe.sync_consumer import _resolve_photo
    if not connection.in_transaction:
        raise ValueError('Edit requires an active transaction')
    if not sm._HOST_PATTERN.fullmatch(sender):
        raise ValueError('Invalid sender')
    sync_delivery._file_catalog(connection)
    if not isinstance(recipients, dict) or not recipients:
        raise ValueError('Configured recipients required')
    resolved = _resolve_photo(connection, path)
    if resolved is None:
        raise ValueError('Photo not found')
    _schema(connection)
    clock = connection.execute('SELECT counter FROM sync_logical_clock WHERE singleton=1').fetchone()[0] + 1
    event = uuid.uuid4().hex
    messages = [sm.new_message(sender=sender, recipient=recipient, catalog=target,
                               path=resolved, changes=changes, logical_clock=clock, event_id=event)
                for recipient, target in sorted(recipients.items())]
    apply_fields(connection, resolved, sm.decode_message(messages[0]))
    for data in messages:
        sync_delivery.enqueue(connection, data, sender=sender)
    return messages
