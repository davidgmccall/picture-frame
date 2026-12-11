"""Compare journal modes on disposable local SQLite catalogs only."""
import argparse
import multiprocessing as mp
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path


def writer(path, ready, release):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute('BEGIN EXCLUSIVE')
        conn.execute('UPDATE pictures SET value=2')
        ready.set()
        if not release.wait(30):
            raise RuntimeError('writer release timed out')
        conn.commit()


def trial(directory, mode, reads):
    path = str(directory / 'catalog.db')
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute('PRAGMA journal_mode=' + mode).fetchone()[0] == mode.lower()
        conn.execute('CREATE TABLE pictures(value INTEGER)')
        conn.execute('INSERT INTO pictures VALUES (1)')
        conn.commit()
        conn.execute('PRAGMA wal_autocheckpoint=0')
        ctx = mp.get_context('spawn')
        ready, release = ctx.Event(), ctx.Event()
        process = ctx.Process(target=writer, args=(path, ready, release))
        process.start()
        successes = busy = 0
        try:
            if not ready.wait(15):
                raise RuntimeError('writer did not start')
            start = time.perf_counter()
            with closing(sqlite3.connect(path, timeout=0)) as reader:
                for _ in range(reads):
                    try:
                        assert reader.execute('SELECT value FROM pictures').fetchone() == (1,)
                        successes += 1
                    except sqlite3.OperationalError as exc:
                        if exc.sqlite_errorcode & 255 != sqlite3.SQLITE_BUSY:
                            raise
                        busy += 1
                try:
                    reader.execute('BEGIN IMMEDIATE')
                except sqlite3.OperationalError as exc:
                    assert exc.sqlite_errorcode & 255 == sqlite3.SQLITE_BUSY
                else:
                    raise AssertionError('second writer unexpectedly acquired lock')
            elapsed = time.perf_counter() - start
        finally:
            release.set()
            process.join(15)
            if process.is_alive():
                process.terminate()
                process.join()
        assert process.exitcode == 0
        assert conn.execute('SELECT value FROM pictures').fetchone() == (2,)
        snapshot = directory / 'snapshot.db'
        with closing(sqlite3.connect(snapshot)) as target:
            conn.backup(target)
            assert target.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',)
            assert target.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert snapshot.read_bytes()[18:20] == b'\x01\x01'
        assert not any(Path(str(snapshot) + s).exists() for s in ('-wal', '-shm', '-journal'))
        with closing(sqlite3.connect(snapshot.as_uri() + '?mode=ro', uri=True)) as target:
            assert target.execute('SELECT value FROM pictures').fetchone() == (2,)
        assert successes == (reads if mode == 'WAL' else 0)
        print(f'{mode}: reads={successes}/{reads} busy={busy} elapsed_ms={elapsed*1000:.3f}; second writer blocked; snapshot PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reads', type=int, default=1000)
    args = parser.parse_args()
    if args.reads < 1:
        parser.error('--reads must be positive')
    print(f'SQLite {sqlite3.sqlite_version}')
    for mode in ('DELETE', 'WAL'):
        with tempfile.TemporaryDirectory(prefix='picture-wal-benchmark-') as tmp:
            trial(Path(tmp), mode, args.reads)
    print('PASS: DB8d.4c.1 synthetic contention benchmark')


if __name__ == '__main__':
    main()
