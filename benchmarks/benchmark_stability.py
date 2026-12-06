#!/usr/bin/env python3
"""Headless repeated image/database operations with current RSS, FD and thread samples."""
import argparse
import gc
import tempfile
import datetime
import sys
from pathlib import Path
from unittest.mock import Mock

import psutil
from PIL import Image
from pictureframe import image_processing as images

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tests'))
from test_support import load_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iterations', type=int, default=200)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error('--iterations must be positive')
    process = psutil.Process()
    db = load_database()
    db.logger = Mock()
    cutoff = datetime.datetime(2026, 1, 1)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = str(root / 'stability.db')
        with db.Connection(path, copy=False, import_db=False) as conn:
            conn.conn.executemany('insert into pictures values (?,?,?,?,?,?,?,?,?)', (
                (i, str(i), '2025-01-01 00:00:00', 2025, 1, 1, 0, 1, None)
                for i in range(1, 1001)))
            conn.conn.commit()
        source = root / 'source.jpg'
        with Image.new('RGB', (1200, 900), 'steelblue') as image:
            image.save(source)
        def cycle():
            image = images.load_picture(source, lambda: 0.8, lambda exc: (_ for _ in ()).throw(exc))
            try:
                resized = images.resize_for_display(image, 800, 600)
                try:
                    images.background_color(resized)
                    images.save_web_picture(resized, root / 'thumb.png', True)
                    images.save_mms_picture(resized, root / 'mms.jpg')
                finally:
                    if resized is not image:
                        resized.close()
            finally:
                image.close()
            db.choose_older_than(path, cutoff, lambda count: (count // 2, 'middle'))
            db.logger.reset_mock()
        def sample(n):
            gc.collect()
            rss = process.memory_info().rss / 1024**2
            fds = process.num_fds()
            threads = process.num_threads()
            print(f'{n:10d} {rss:12.2f} {fds:8d} {threads:8d}', flush=True)
            return rss, fds, threads
        for _ in range(10):
            cycle()
        print(f'{"Cycles":>10} {"RSS MiB":>12} {"FDs":>8} {"Threads":>8}')
        base = sample(0)
        peak = base
        for n in range(1, args.iterations + 1):
            cycle()
            if n % max(1, args.iterations // 4) == 0 or n == args.iterations:
                last = sample(n)
                peak = tuple(max(a, b) for a, b in zip(peak, last, strict=True))
        print(f'Net RSS change: {last[0]-base[0]:+.2f} MiB; FD change: {last[1]-base[1]:+d}')
        print(f'Peak sampled RSS growth: {peak[0]-base[0]:+.2f} MiB; '
              f'peak FD growth: {peak[1]-base[1]:+d}; '
              f'peak thread growth: {peak[2]-base[2]:+d}')
        if peak[1] > base[1]:
            raise SystemExit('File descriptor count increased at a checkpoint')
        if peak[2] > base[2]:
            raise SystemExit('Thread count increased at a checkpoint')


if __name__ == '__main__':
    main()
