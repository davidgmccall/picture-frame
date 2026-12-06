#!/usr/bin/env python3
"""Compare the frozen pre-17e.1b baseline, copy avoidance and production in fresh processes."""
import argparse
from contextlib import closing, nullcontext
from functools import lru_cache
import gc
import json
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil
from PIL import Image, ImageEnhance, __version__ as pillow_version
from PIL.PngImagePlugin import PngInfo
from benchmarks.benchmark_rgba_memory import digest, peak_rss, MIB
from pictureframe import image_processing as fi

CASES = {'jpeg-dim': ('RGB', 'jpg', 0.6), 'jpeg-neutral': ('RGB', 'jpg', 1.0),
         'rgba-dim': ('RGBA', 'png', 0.6), 'rgba-neutral': ('RGBA', 'png', 1.0),
         'gray-dim': ('L', 'png', 0.6)}
METHODS = ('baseline', 'reuse', 'current')


@lru_cache(maxsize=32)
def baseline_rgb_table(factor):
    """Freeze the RGB lookup table used before Phase 17e.1b."""
    with Image.new('RGB', (256, 1)) as ramp:
        ramp.putdata([(value, value, value) for value in range(256)])
        with ImageEnhance.Brightness(ramp).enhance(factor) as adjusted:
            table = list(adjusted.tobytes()[::3])
    return tuple(table * 3)


def baseline_open(path):
    """Freeze opening and decoding of valid benchmark fixtures."""
    source = Image.open(path)
    try:
        source.load()
    except BaseException:
        source.close()
        raise
    return source


def adjust(source, factor, method):
    """Compare the frozen baseline with the actual production RGBA adjustment."""
    if factor == 1 and source.mode in ('RGB', 'RGBA', 'L'):
        return source.convert('RGBA')
    if source.mode == 'RGB' and 'transparency' not in source.info:
        adjusted = (fi._adjust_rgb(source, factor) if method == 'current'
                    else source.point(baseline_rgb_table(factor)))
    elif method == 'current' and source.mode == 'RGBA' and 0 <= factor <= 2:
        return fi._adjust_rgba(source, factor)
    else:
        adjusted = ImageEnhance.Brightness(source).enhance(factor)
    if method == 'reuse' and adjusted.mode == 'RGBA':
        return adjusted
    with closing(adjusted):
        return adjusted.convert('RGBA')


def fail(error):
    raise error


def load(path, factor, method):
    if method == 'current':
        return fi.load_picture(path, lambda: factor, fail)
    if method == 'baseline':
        # Keep the Phase 17b-c load path independent of production load_picture.
        with baseline_open(path) as source:
            return adjust(source, factor, method)
    with closing(baseline_open(path)) as source:
        return adjust(source, factor, method)


def fixture(path, mode, size):
    rng = random.Random(171)
    with closing(Image.frombytes(mode, (256, 256), rng.randbytes(256 * 256 * len(mode)))) as tile:
        with closing(Image.new(mode, size)) as source:
            for y in range(0, size[1], 256):
                for x in range(0, size[0], 256):
                    source.paste(tile, (x, y))
            if path.suffix == '.png':
                info = PngInfo()
                info.add_text('Comment', 'synthetic benchmark fixture')
                source.save(path, pnginfo=info)
            else:
                source.save(path, quality=90)


def verify_candidates():
    rng = random.Random(172)
    for mode in ('RGB', 'RGBA', 'L', 'LA'):
        with closing(Image.frombytes(mode, (127, 93), rng.randbytes(127 * 93 * len(mode)))) as source:
            source.info['comment'] = 'metadata test'
            if mode == 'RGB':
                source.info['transparency'] = (1, 2, 3)
            original = source.tobytes(), source.info.copy()
            for factor in (-0.5, 0, 0.1, 0.6, 1, 1.2, 2, 2.5):
                with closing(adjust(source, factor, 'baseline')) as expected:
                    for method in METHODS[1:]:
                        with closing(adjust(source, factor, method)) as actual:
                            assert actual is not source
                            assert (actual.size, actual.mode, actual.tobytes(), actual.info) == (
                                expected.size, expected.mode, expected.tobytes(), expected.info), (mode, factor, method)
                assert (source.tobytes(), source.info) == original


def measure(path, case, method, stage, rounds):
    _, _, factor = CASES[case]
    process = psutil.Process()

    def sample():
        return process.memory_info().rss, process.num_fds(), process.num_threads()

    context = closing(fi._open_decoded(path)) if stage == 'adjust' else nullcontext()
    with context as source:
        if source is not None:
            original = digest(source)
            def operation():
                return adjust(source, factor, method)
        else:
            def operation():
                return load(path, factor, method)
        gc.collect()
        base = sample()
        pre_peak = peak_rss()
        timings, samples = [], []
        for i in range(rounds + 3):
            start = time.perf_counter_ns()
            with closing(operation()) as result:
                assert result.mode == 'RGBA' and result is not source
            elapsed = (time.perf_counter_ns() - start) / 1e6
            if i == 2:
                warm = sample()
            elif i > 2:
                timings.append(elapsed)
                samples.append(sample())
        high = peak_rss()
        assert all(s[1] <= base[1] and s[2] <= base[2] for s in [warm, *samples]), 'FD/thread growth'
        if source is not None:
            assert digest(source) == original, 'source pixels changed'
        with closing(operation()) as result:
            output_hash = digest(result)
            metadata = repr(sorted(result.info.items()))
        return {'ms': statistics.median(timings), 'peak': high, 'pre_peak': pre_peak,
                'growth': max(s[0] for s in [warm, *samples]) - warm[0],
                'hash': output_hash, 'metadata': metadata}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=7)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--size', nargs=2, type=int, default=(3000, 2000))
    parser.add_argument('--cases', nargs='+', choices=CASES, default=list(CASES))
    parser.add_argument('--stages', nargs='+', choices=('load', 'adjust'), default=['load', 'adjust'])
    parser.add_argument('--worker', nargs=4, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if min(args.rounds, args.repeats, *args.size) <= 0 or sys.platform != 'linux':
        parser.error('positive rounds, repeats and dimensions; Linux required')
    if args.worker:
        print(json.dumps(measure(*args.worker, args.rounds)))
        return
    verify_candidates()
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}', flush=True)
    print(f'{args.size[0]}x{args.size[1]}, 3 warmups + {args.rounds} cycles, {args.repeats} fresh processes per method', flush=True)
    print('PASS: Candidate preflight pixel, metadata and source ownership checks', flush=True)
    with tempfile.TemporaryDirectory() as directory:
        for case in args.cases:
            mode, ext, factor = CASES[case]
            path = Path(directory) / f'{case}.{ext}'
            fixture(path, mode, tuple(args.size))
            for stage in args.stages:
                print(f'\n{case}: {stage}, factor={factor}', flush=True)
                results = {name: [] for name in METHODS}
                expected = None
                for repeat in range(args.repeats):
                    offset = repeat % len(METHODS)
                    order = METHODS[offset:] + METHODS[:offset]
                    for method in order:
                        command = [sys.executable, '-m', 'benchmarks.benchmark_image_loading',
                                   '--worker', str(path), case, method, stage, '--rounds', str(args.rounds)]
                        result = json.loads(subprocess.check_output(command, text=True, timeout=max(60, args.rounds * 5)))
                        key = result['hash'], result['metadata']
                        if expected is None:
                            expected = key
                        assert key == expected, (case, stage, method, 'output differs')
                        results[method].append(result)
                baseline = statistics.median(x['ms'] for x in results['baseline'])
                for method, trials in results.items():
                    ms = statistics.median(x['ms'] for x in trials)
                    peak = statistics.median(x['peak'] for x in trials) / MIB
                    pre = statistics.median(x['pre_peak'] for x in trials) / MIB
                    grow = max(x['growth'] for x in trials) / MIB
                    print(f'  {method:9} {ms:9.3f} ms  {baseline/ms:5.2f}x  preHWM {pre:7.2f}  HWM {peak:7.2f} MiB  max growth {grow:+.2f} MiB', flush=True)
            path.unlink()
    print('\nPASS: All measured output hashes and metadata match; no sampled FD/thread growth.', flush=True)


if __name__ == '__main__':
    main()
