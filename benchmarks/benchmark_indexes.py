"""Compare selection indexes using a disposable synthetic SQLite database."""
import datetime
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

INDEXES = (
    'CREATE INDEX IF NOT EXISTS pictures_anniversary_idx ON pictures(month, day, lastShownTS, timestamp DESC) WHERE show = 1',
    'CREATE INDEX IF NOT EXISTS pictures_eligible_idx ON pictures(lastShownTS, timestamp DESC) WHERE show = 1',
)


def main():
    with tempfile.TemporaryDirectory() as directory:
        with sqlite3.connect(Path(directory) / 'index.db') as conn:
            conn.execute('CREATE TABLE pictures(id INTEGER PRIMARY KEY, path TEXT, timestamp TEXT, year INTEGER, month INTEGER, day INTEGER, rotation INTEGER, show BOOL, lastShownTS TEXT)')
            start = datetime.date(1900, 1, 1)
            def rows():
                for i in range(50000):
                    date = start + datetime.timedelta(days=i)
                    yield (i, str(i), date.isoformat(), date.year, date.month, date.day, 0, int(i % 10 != 0), None if i % 3 else '2025-02-01')
            conn.executemany('INSERT INTO pictures VALUES (?,?,?,?,?,?,?,?,?)', rows())
            conn.commit()
            queries = [('Anniversary', ' AND month=? AND day=?', ('2026-01-01', 1, 1)), ('Regular', '', ('2026-01-01',))]
            baseline = {}
            for label, indexes in [('Without indexes', ()), ('With indexes', INDEXES)]:
                for index in indexes:
                    conn.execute(index)
                print(label)
                for name, clause, params in queries:
                    query = 'SELECT * FROM pictures WHERE show=1 AND (lastShownTS < ? OR lastShownTS IS NULL)' + clause + ' ORDER BY lastShownTS ASC, timestamp DESC'
                    expected = conn.execute(query, params).fetchall()
                    if name in baseline:
                        assert expected == baseline[name]
                    else:
                        baseline[name] = expected
                    samples = []
                    for _ in range(10):
                        t = time.perf_counter()
                        result = conn.execute(query, params).fetchall()
                        samples.append((time.perf_counter()-t)*1000)
                        assert result == expected
                    print(name, f'{statistics.median(samples):.3f} ms', len(expected), 'rows', conn.execute('EXPLAIN QUERY PLAN '+query, params).fetchall())
        conn.close()


if __name__ == '__main__':
    main()
