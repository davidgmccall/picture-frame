#!/usr/bin/env python3
"""Headless synthetic benchmarks; never opens a production database."""
import datetime
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import Mock
from PIL import Image, ImageEnhance
from pictureframe import image_processing

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tests'))
from test_support import load_database


def measure(label, operation, count=20):
    operation()
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        operation()
        samples.append((time.perf_counter() - start) * 1000)
    print(f'{label}: {statistics.median(samples):.3f} ms median ({count} runs)')


def compare(label, reference, optimized, count=7):
    """Alternate execution order to reduce timing-order bias."""
    assert reference() == optimized(), f'{label}: results differ'
    samples = [[], []]
    operations = (reference, optimized)
    for iteration in range(count):
        for index in ((0, 1) if iteration % 2 == 0 else (1, 0)):
            start = time.perf_counter()
            operations[index]()
            samples[index].append((time.perf_counter() - start) * 1000)
    old, new = map(statistics.median, samples)
    print(f'{label}: reference {old:.3f} ms, optimized {new:.3f} ms '
          f'({old / new:.2f}x, {count} paired runs)')


def phase27_comparisons(db, image):
    timestamps = [f'2025-01-{i % 28 + 1:02d} 12:34:56'.encode()
                  for i in range(20000)]
    compare('Timestamp conversion (20000 standard values)',
            lambda: [datetime.datetime.strptime(v.decode(), '%Y-%m-%d %H:%M:%S') for v in timestamps],
            lambda: [db.convert_datetime(v) for v in timestamps])
    def pixels(operation):
        with operation() as result:
            return result.tobytes()
    compare('Opaque RGBA resize (including pixel extraction)',
            lambda: pixels(lambda: image.resize((1920, 1440), Image.Resampling.BILINEAR)),
            lambda: pixels(lambda: image_processing.resize_for_display(image, 1920, 1440)))
    with image.convert('RGB') as rgb:
        compare('RGB brightness (including pixel extraction)',
                lambda: pixels(lambda: ImageEnhance.Brightness(rgb).enhance(0.8)),
                lambda: pixels(lambda: image_processing._adjust_rgb(rgb, 0.8)))


def main():
    db = load_database()
    db.logger = Mock()
    cutoff = datetime.datetime(2026, 1, 1)
    with tempfile.TemporaryDirectory() as directory:
        path = str(Path(directory) / 'benchmark.db')
        with db.Connection(path, copy=False, import_db=False) as conn:
            conn.conn.executemany('insert into pictures values (?,?,?,?,?,?,?,?,?)', (
                (i, str(i), f'2025-01-{i % 28 + 1:02d} 00:00:00', 2025, i % 12 + 1, i % 28 + 1, 0, int(i % 10 != 0), None if i % 3 else '2025-02-01 00:00:00')
                for i in range(1, 20001)))
            conn.conn.commit()
            assert conn.fetchone("select count(*) from pictures")[0] == 20000
        def raw():
            with sqlite3.connect(path) as conn:
                conn.execute('select 1').fetchone()
            conn.close()
        def wrapped():
            with db.Connection(path, copy=False, import_db=False) as conn:
                conn.fetchone('select 1')
        measure('Raw SQLite connection + select 1', raw)
        measure('Application connection + select 1 (no backup/import)', wrapped)
        measure('Public anniversary query', lambda: db.get_this_day(path, cutoff, 1, 1))
        measure('Public regular selection query (all rows)', lambda: db.get_older_than(path, cutoff))
        measure('Public regular selection query (one row)', lambda: db.choose_older_than(path, cutoff, lambda count: (count // 2, 'middle')))
        with sqlite3.connect(path) as conn:
            print('Anniversary query plan:', conn.execute('explain query plan select * from pictures where show=1 and (lastShownTS < ? or lastShownTS is null) and month=? and day=? order by lastShownTS asc, timestamp desc', (cutoff.isoformat(), 1, 1)).fetchall())
        conn.close()
        image = Image.new('RGBA', (4000, 3000), 'steelblue')
        measure('Resize 4000x3000 to 1920x1440', lambda: image_processing.resize_for_display(image, 1920, 1440))
        measure('Background color 4000x3000', lambda: image_processing.background_color(image))
        filename = str(Path(directory) / 'image.jpg')
        image.convert('RGB').save(filename)
        measure('JPEG load + brightness + RGBA', lambda: image_processing.load_picture(filename, lambda: 0.8, lambda e: None))
        phase27_comparisons(db, image)
        image.close()


if __name__ == '__main__':
    main()
