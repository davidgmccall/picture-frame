#!/usr/bin/env python3
"""Compare isolated Linux resize peak RSS and post-close resource stability."""
import argparse
from contextlib import closing
import gc
import hashlib
import json
import platform
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

import psutil
from PIL import Image, __version__ as pillow_version
from benchmarks.benchmark_rgba_resize import native, legacy, current

MIB = 1024 ** 2
METHODS = {'native': native, 'v1.0.3': legacy, 'current': current}
CASES = {
    'solid': ((4000, 3000), (1920, 1440)),
    'varied': ((4000, 3000), (1920, 1440)),
    'strong': ((4000, 3000), (640, 480)),
    'sparse-alpha': ((4000, 3000), (1920, 1440)),
    'mixed-up': ((640, 480), (1920, 1440)),
    'opaque-up': ((640, 480), (1920, 1440)),
}


def peak_rss():
    """Linux process high-water RSS, including native Pillow allocations."""
    for line in Path('/proc/self/status').read_text().splitlines():
        if line.startswith('VmHWM:'):
            return int(line.split()[1]) * 1024
    raise RuntimeError('Linux VmHWM is unavailable')


def make_image(case):
    """Avoid a large transient allocation during synthetic fixture creation."""
    size, _ = CASES[case]
    image = Image.new('RGBA', size, 'steelblue')
    if case != 'solid':
        rng = random.Random(17)
        mode = 'RGBA' if case == 'mixed-up' else 'RGB'
        with closing(Image.frombytes(mode, (256, 256), rng.randbytes(256 * 256 * len(mode)))) as tile:
            for y in range(0, size[1], 256):
                for x in range(0, size[0], 256):
                    image.paste(tile, (x, y))
    if case == 'sparse-alpha':
        image.putpixel((1999, 1499), (125, 80, 190, 254))
    return image


def digest(image):
    """Hash rows in bounded chunks, not a full-sized bytes allocation."""
    value = hashlib.sha256()
    for y in range(0, image.height, 64):
        with closing(image.crop((0, y, image.width, min(y + 64, image.height)))) as strip:
            value.update(strip.tobytes())
    return value.hexdigest()


def measure(case, method, iterations, extract):
    process = psutil.Process()
    size = CASES[case][1]
    resize = METHODS[method]

    def sample():
        return (process.memory_info().rss, process.num_fds(), process.num_threads())

    with closing(make_image(case)) as source:
        original = digest(source)
        gc.collect()
        base = sample()
        pre_peak = peak_rss()

        def cycle():
            start = time.perf_counter_ns()
            result = resize(source, size)
            if result is source:
                raise AssertionError('Resized result borrowed the source')
            with closing(result):
                assert result.size == size and result.mode == 'RGBA'
                if extract:
                    result.tobytes()
            return (time.perf_counter_ns() - start) / 1e6

        first_ms = cycle()
        first_peak = peak_rss()
        cycle()
        cycle()
        gc.collect()
        warm = sample()
        timings = []
        samples = []
        for _ in range(iterations):
            timings.append(cycle())
            samples.append(sample())
        final = samples[-1]
        high = peak_rss()
        assert all(s[1] <= base[1] and s[2] <= base[2] for s in [warm, *samples]), 'FD/thread growth'
        assert digest(source) == original, 'Source pixels changed'
        # Verification is after the measured high-water mark.
        with closing(resize(source, size)) as output:
            output_hash = digest(output)
        return {
            'case': case, 'method': method, 'base': base, 'pre_peak': pre_peak,
            'first_peak': first_peak, 'high': high, 'warm': warm, 'final': final,
            'retained_max': max(s[0] for s in [warm, *samples]),
            'first_ms': first_ms, 'median_ms': statistics.median(timings),
            'source_hash': original, 'output_hash': output_hash,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iterations', type=int, default=12)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--cases', nargs='+', choices=CASES, default=list(CASES))
    parser.add_argument('--extract-pixels', action='store_true', help='Include output tobytes() in measured cycles')
    parser.add_argument('--worker', nargs=2, metavar=('CASE', 'METHOD'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.iterations < 1 or args.repeats < 1:
        parser.error('iterations and repeats must be positive')
    if sys.platform != 'linux':
        parser.error('Linux /proc is required for VmHWM and descriptor sampling')
    if args.worker:
        print(json.dumps(measure(*args.worker, args.iterations, args.extract_pixels)))
        return
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}', flush=True)
    print(f'Fresh process per trial; 3 warm-up cycles + {args.iterations} measured cycles; '
          f'{args.repeats} trials; resize + close' + (' + pixel extraction' if args.extract_pixels else ''), flush=True)
    print('RSS in MiB: base=current before resize; preHWM=peak before resize; '
          'coldHWM=peak after first resize; HWM=peak after all cycles.', flush=True)
    for case in args.cases:
        results = {name: [] for name in METHODS}
        expected = None
        print(f'\n{case}: {CASES[case][0]} -> {CASES[case][1]}', flush=True)
        print(f'{"Method":10} {"Trial":>5} {"Base":>8} {"PreHWM":>8} {"ColdHWM":>8} {"HWM":>8} '
              f'{"Warm":>8} {"Final":>8} {"Net":>8} {"MaxGrow":>8} {"ms/cycle":>9}', flush=True)
        for repeat in range(args.repeats):
            names = list(METHODS)
            names = names[repeat % len(names):] + names[:repeat % len(names)]
            for method in names:
                command = [sys.executable, '-m', 'benchmarks.benchmark_rgba_memory',
                           '--worker', case, method, '--iterations', str(args.iterations)]
                if args.extract_pixels:
                    command.append('--extract-pixels')
                trial = json.loads(subprocess.check_output(command, text=True, timeout=max(60, 5 * args.iterations)))
                results[method].append(trial)
                hashes = (trial['source_hash'], trial['output_hash'])
                if expected is None:
                    expected = hashes
                assert hashes == expected, f'{case}: {method} pixels differ'
                values = [trial['base'][0], trial['pre_peak'], trial['first_peak'], trial['high'],
                          trial['warm'][0], trial['final'][0], trial['final'][0] - trial['warm'][0],
                          trial['retained_max'] - trial['warm'][0]]
                print(f'{method:10} {repeat + 1:5d} ' + ' '.join(f'{v / MIB:8.2f}' for v in values)
                      + f' {trial["median_ms"]:9.3f}', flush=True)
        print('  Median process HWM and post-warm-up maximum retained RSS growth:', flush=True)
        for method, trials in results.items():
            peak = statistics.median(t['high'] for t in trials) / MIB
            growth = max(t['retained_max'] - t['warm'][0] for t in trials) / MIB
            print(f'    {method:10} HWM {peak:8.2f} MiB; max retained growth {growth:+.2f} MiB', flush=True)
    print('\nPASS: Output and source hashes agree across trials; no sampled FD/thread growth.', flush=True)
    print('RSS is reported, not subject to a universal pass threshold; compare trends on the target hardware.', flush=True)


if __name__ == '__main__':
    main()
