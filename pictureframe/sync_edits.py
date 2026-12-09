"""Local metadata transaction adapter; transport is deliberately not involved."""
from pathlib import Path

from pictureframe import sync_delivery, sync_ordering, sync_registry

# Activation requires legacy migration, restoration protection and worker tests.
_APPLICATION_ACTIVATION_READY = False


def application_settings(section, hostname, path):
    """Keep old INIs untouched; fail closed on premature activation."""
    if not sync_registry._boolean(section.get('SYNC_ENABLED', False)):
        return None
    if not _APPLICATION_ACTIVATION_READY:
        from pictureframe.sync_activation_gate import require_activation
        return require_activation(section, hostname, path)
    return sync_registry.load_settings(section, hostname=hostname, catalog=Path(path).name)


def edit_picture(connection, settings, pict_id, operation, *values):
    """Resolve the ID, compare values and fan out under one write transaction.

    Caller supplies a local, idle connection with bounded timeout and Row factory.
    The persisted registry is authoritative, including absent/offline peers.
    """
    if not settings.enabled:
        raise ValueError('Synchronization is disabled')
    from pictureframe.sync_restore import connection_path, restore_guard
    with restore_guard(connection_path(connection), exclusive=False), sync_delivery._transaction(connection):
        peers = sync_registry.recipients(connection, settings)
        row = connection.execute('SELECT * FROM pictures WHERE id=?', (pict_id,)).fetchone()
        if row is None:
            return None
        path = row['path']
        if operation == 'manual_rotation':
            rotation, mirrored = values
            if type(rotation) is not int or rotation not in (-90, 0, 90, 180, 270, -180, -270):
                raise ValueError('Invalid rotation')
            changes = {'rotation': rotation, 'rotation_mirror': bool(mirrored)}
            changed = (row['rotation'] != rotation or row['rotation_mirror'] != int(bool(mirrored)))
        elif operation == 'show':
            (show,) = values
            changes = {'show': bool(show)}
            changed = row['show'] != int(bool(show))
        elif operation == 'keep_text':
            if values:
                raise ValueError('Unexpected keep arguments')
            eligible = connection.execute('''SELECT path FROM pictures WHERE id=? AND show=1
                AND text_only IS 1 AND text_scan_stamp IS NOT NULL AND NOT EXISTS
                (SELECT 1 FROM text_keeps WHERE text_keeps.path=pictures.path)''', (pict_id,)).fetchone()
            if eligible is None:
                return None
            changes, changed = {'keep_text': True}, True
        else:
            raise ValueError('Unsupported metadata edit')
        if changed:
            sync_ordering.queue_edit_in_transaction(connection, sender=settings.hostname,
                recipients=peers, path=path, changes=changes)
        query = 'SELECT path FROM pictures WHERE id=?' if operation == 'keep_text' else 'SELECT * FROM pictures WHERE id=?'
        return connection.execute(query, (pict_id,)).fetchone()
