"""Disposable SQLite benchmark; never opens an existing catalog."""
import argparse
import multiprocessing as mp
from queue import Empty
import sqlite3
import tempfile
import time
from pathlib import Path


def stats(values):
    values = sorted(values)
    if not values:
        return 'no samples'
    return ' '.join(f'{name}={values[int((len(values)-1)*q)]:.3f}' for name, q in
                    [('p50', .5), ('p95', .95), ('p99', .99), ('max', 1)])


def worker(path, role, seconds, start, ready, results):
    db = sqlite3.connect(path, timeout=10)
    db.execute('PRAGMA synchronous=FULL')
    db.execute('PRAGMA busy_timeout=0')
    ready.put(role)
    start.wait()
    end = time.monotonic() + seconds
    latencies, commits, waits = [], [], []
    busy = retries = failures = 0
    while time.monotonic() < end:
        began = time.monotonic()
        for attempt in range(40 if role != 'reader' else 1):
            try:
                if role == 'reader':
                    db.execute('SELECT payload FROM photos WHERE id BETWEEN 100 AND 120').fetchall()
                else:
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('UPDATE photos SET revision=revision+1 WHERE id=?', (1 if role == 'scanner' else 2,))
                    commit_start = time.monotonic()
                    db.commit()
                    commits.append((time.monotonic()-commit_start)*1000)
                latencies.append((time.monotonic()-began)*1000)
                if attempt:
                    waits.append((time.monotonic()-began)*1000)
                break
            except sqlite3.OperationalError as exc:
                db.rollback()
                if getattr(exc, 'sqlite_errorcode', 0) & 255 not in (5, 6):
                    raise
                busy += 1
                if attempt == (39 if role != 'reader' else 0):
                    failures += 1
                else:
                    retries += 1
                    time.sleep(.05)
        time.sleep(.008 if role == 'scanner' else .02 if role == 'reader' else .1)
    db.close()
    results.put((role, len(latencies), busy, retries, failures, stats(latencies), stats(commits), stats(waits)))


def receive(queue, processes, timeout, stage):
    deadline = time.monotonic() + timeout
    while True:
        for process in processes:
            if process.exitcode not in (None, 0):
                raise RuntimeError(f'{stage}: {process.name} exited {process.exitcode}')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f'{stage}: timed out waiting for worker')
        try:
            return queue.get(timeout=min(.1, remaining))
        except Empty:
            continue


def run(parent, mode, seconds):
    with tempfile.TemporaryDirectory(prefix='picture-frame-benchmark-', dir=parent) as folder:
        path = str(Path(folder)/'synthetic.sqlite')
        db = sqlite3.connect(path)
        assert db.execute('PRAGMA journal_mode='+mode).fetchone()[0].upper() == mode
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE photos(id INTEGER PRIMARY KEY, payload TEXT, revision INTEGER DEFAULT 0)')
        db.executemany('INSERT INTO photos(id,payload) VALUES (?,?)', ((i, 'x'*512) for i in range(1, 10001)))
        db.commit()
        db.close()
        ctx = mp.get_context('spawn')
        start, ready, results = ctx.Event(), ctx.Queue(), ctx.Queue()
        processes = [ctx.Process(target=worker, args=(path, role, seconds, start, ready, results)) for role in ('reader','scanner','sync')]
        try:
            for p in processes: p.start()
            for p in processes: receive(ready, processes, 30, "initialization")
            start.set()
            rows = [receive(results, processes, seconds+35, "workload") for p in processes]
            for p in processes:
                p.join(10)
                assert p.exitcode == 0
            print(mode, flush=True)
            for role, ok, busy, retries, failures, latency, commits, waits in sorted(rows):
                print(f'  {role}: success={ok} busy={busy} retries={retries} exhausted={failures}\n    operation_ms: {latency}\n    commit_ms: {commits}\n    recovered_operation_ms: {waits}', flush=True)
            db = sqlite3.connect(path)
            try:
                assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
                assert db.execute('SELECT sum(revision) FROM photos').fetchone()[0] == sum(r[1] for r in rows if r[0] != 'reader')
                print('  integrity and committed update counts PASS', flush=True)
            finally:
                db.close()
        finally:
            for p in processes:
                if p.is_alive(): p.terminate()
                if p.pid is not None:
                    p.join(5)
                    if p.is_alive():
                        p.kill()
                        p.join()
            ready.close()
            results.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=20)
    args = parser.parse_args()
    if not args.directory.is_dir() or not 1 <= args.seconds <= 120:
        parser.error('existing directory and 1–120 seconds required')
    print(f'SQLite {sqlite3.sqlite_version}; directory={args.directory.resolve()}; seconds per mode={args.seconds}', flush=True)
    for mode in ('DELETE','WAL'):
        run(args.directory, mode, args.seconds)
    print('PASS: DB8d.4c.1b.1 sustained benchmark')


if __name__ == '__main__':
    main()
