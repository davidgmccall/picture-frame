"""Opt-in WAL creation, without changing the journal mode of existing catalogs."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile


def prepare_wal_catalog(path):
    """Publish a closed, new WAL database atomically, never replacing a file.

    All ordinary opens (including the sync worker) use SQLite's persisted mode.
    A racing creator wins without having its database converted by this one.
    """
    target = Path(path).absolute()
    if os.path.lexists(target):
        return
    from pictureframe.sync_worker import filesystem_type, _LOCAL_FILESYSTEMS
    if filesystem_type(target.parent) not in _LOCAL_FILESYSTEMS:
        raise ValueError('WAL catalog creation requires a local filesystem')
    if any(os.path.lexists(str(target) + suffix) for suffix in ('-wal', '-shm', '-journal')):
        raise sqlite3.DatabaseError('Orphan SQLite sidecar: refusing new WAL catalog')
    with tempfile.TemporaryDirectory(prefix='.picture-wal-', dir=target.parent) as scratch:
        staged = Path(scratch) / 'catalog.db'
        with closing(sqlite3.connect(staged)) as conn:
            if conn.execute('PRAGMA journal_mode=WAL').fetchone()[0].lower() != 'wal':
                raise sqlite3.OperationalError('Unable to create WAL catalog')
        if any(os.path.lexists(str(staged) + suffix) for suffix in ('-wal', '-shm', '-journal')):
            raise sqlite3.DatabaseError('New WAL catalog has unexpected sidecars')
        try:
            os.link(staged, target)
        except FileExistsError:
            return
