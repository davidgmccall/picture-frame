#!/usr/bin/env python3
"""Standalone, disposable WAL capability probe; no production catalog is opened."""
import argparse
from contextlib import closing
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile

LOCAL = frozenset(('ext2', 'ext3', 'ext4', 'xfs', 'btrfs', 'f2fs', 'tmpfs', 'overlay', 'zfs'))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def filesystem(directory):
    return subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '--target', str(directory)],
                                   text=True, timeout=10).strip()


def mode(conn):
    return conn.execute('PRAGMA journal_mode').fetchone()[0]


def values(conn):
    return conn.execute('SELECT value FROM probe ORDER BY value').fetchall()


def integrity(conn):
    require(conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integrity check failed')


def probe(directory):
    directory = Path(directory).resolve(strict=True)
    require(directory.is_dir(), 'Specify the existing directory containing the active local catalog')
    kind = filesystem(directory)
    print(f'Host: {socket.gethostname()}\nPython: {sys.version.split()[0]}\nSQLite: {sqlite3.sqlite_version}\nDirectory: {directory}\nFilesystem: {kind}', flush=True)
    require(kind in LOCAL, f'Unsupported or ambiguous local filesystem: {kind}')
    with tempfile.TemporaryDirectory(prefix='.picture-frame-wal-probe-', dir=directory) as scratch:
        path = Path(scratch) / 'probe.db'
        with closing(sqlite3.connect(path, timeout=1)) as conn:
            require(mode(conn) == 'delete', 'new catalog did not default to DELETE')
            conn.execute('CREATE TABLE probe(value INTEGER PRIMARY KEY)')
            conn.execute('INSERT INTO probe VALUES (1)')
            conn.commit()
            integrity(conn)
            require(conn.execute('PRAGMA journal_mode=WAL').fetchone() == ('wal',), 'explicit WAL conversion failed')
        print('PASS: DELETE default and explicit conversion of disposable database', flush=True)
        with closing(sqlite3.connect(path, timeout=1)) as reader:
            require(mode(reader) == 'wal', 'WAL mode did not persist')
            reader.execute('BEGIN')
            require(values(reader) == [(1,)], 'initial snapshot incorrect')
            # Separate OS process commits while the original reader remains pinned.
            subprocess.run([sys.executable, '-c', '''
import sqlite3, sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1], timeout=2)) as c:
    c.execute('INSERT INTO probe VALUES(2)'); c.commit()
    c.execute('INSERT INTO probe VALUES(3)'); c.rollback()
''', str(path)], check=True, timeout=15)
            require(values(reader) == [(1,)], 'pinned reader snapshot changed')
            with closing(sqlite3.connect(path, timeout=0)) as writer:
                require(values(writer) == [(1,), (2,)], 'committed or rolled-back data incorrect')
                result = writer.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                require(result[0] == 1, f'checkpoint should be blocked by reader: {result}')
                reader.rollback()
                require(values(reader) == [(1,), (2,)], 'reader did not see committed write')
                require(writer.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() == (0, 0, 0), 'checkpoint did not recover')
                integrity(writer)
        print('PASS: cross-process write, snapshot isolation, rollback and checkpoint recovery', flush=True)
        with closing(sqlite3.connect(path, timeout=1)) as conn:
            require(conn.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',), 'explicit DELETE rollback failed')
            integrity(conn)
        with closing(sqlite3.connect(path, timeout=1)) as conn:
            require(mode(conn) == 'delete' and values(conn) == [(1,), (2,)], 'DELETE mode or data did not persist')
            integrity(conn)
        require(not any(Path(str(path) + suffix).exists() for suffix in ('-wal', '-shm', '-journal')), 'unexpected sidecars after closing')
        print('PASS: explicit return to DELETE, data preserved, sidecars removed', flush=True)
    print('PASS: disposable WAL host probe; temporary directory removed', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='existing directory containing the local catalog (NOT the database file)')
    args = parser.parse_args()
    probe(args.directory)
