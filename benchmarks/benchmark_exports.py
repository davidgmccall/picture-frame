#!/usr/bin/env python3
"""Offline web PNG and MMS JPEG export comparison; no provider calls."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import math
from pathlib import Path
import platform
import random
import statistics
import tempfile
import time

from PIL import Image, __version__ as pillow_version
import psutil
from pictureframe import image_processing as fi


def thumbnail_size(image, limit):
    width, height = image.size
    if max(width, height) <= limit:
        return image.size
    aspect = width / height
    if width <= height:
        n = limit * aspect
        return max(1, min(math.floor(n), math.ceil(n),
                          key=lambda x: abs(aspect - x / limit))), limit
    n = limit / aspect
    return limit, max(1, min(math.floor(n), math.ceil(n),
                             key=lambda y: abs(aspect - limit / y) if y else 0))


@contextmanager
def web_pixels(source, thumbnail, opaque_rgb=False):
    size = thumbnail_size(source, 600) if thumbnail else source.size
    if size == source.size:
        yield source
        return
    if opaque_rgb and source.mode == 'RGBA' and 'transparency' not in source.info:
        with closing(source.getchannel('A')) as alpha:
            opaque = alpha.getextrema() == (255, 255)
        if opaque:
            # Native RGBA bicubic resize uses premultiplied alpha and does
            # not forward reducing_gap. Do not enable RGB pre-reduction here.
            with closing(source.convert('RGB')) as rgb:
                with closing(rgb.resize(size, Image.Resampling.BICUBIC)) as resized:
                    with closing(resized.convert('RGBA')) as output:
                        yield output
            return
    with closing(source.resize(size, Image.Resampling.BICUBIC,
                               reducing_gap=2.0)) as output:
        yield output


def web_candidate(source, path, thumbnail, *, opaque_rgb=False, fast_png=False):
    with web_pixels(source, thumbnail, opaque_rgb) as output:
        options = {'compress_level': 1} if fast_png else {}
        output.save(path, 'PNG', quality=55, exif='', **options)
        return output.size


def mms_reordered(source, path):
    """Experimental only: resizing before dropping alpha may change pixels."""
    size = thumbnail_size(source, 500)
    with closing(source.resize(size, Image.Resampling.BICUBIC,
                               reducing_gap=2.0)) as resized:
        with closing(resized.convert('RGB')) as output:
            output.save(path, 'JPEG')


def fixture(size, case, texture):
    rng = random.Random(173)
    tile_size = size if texture == 'noise' else (min(256, size[0]), min(256, size[1]))
    with closing(Image.frombytes('RGB', tile_size, rng.randbytes(math.prod(tile_size) * 3))) as tile:
        with closing(tile.resize(size, Image.Resampling.BICUBIC)) as rgb:
            source = rgb.copy() if case == 'rgb' else rgb.convert('RGBA')
    if case == 'mixed':
        with closing(Image.frombytes('L', (256, 1), bytes(range(256)))) as ramp:
            with closing(ramp.resize(size, Image.Resampling.BILINEAR)) as alpha:
                source.putalpha(alpha)
    source.info['dpi'] = (96, 96)
    source.info['exif'] = Image.Exif().tobytes()
    return source


def fingerprint(source):
    return source.mode, source.size, hashlib.sha256(source.tobytes()).digest(), dict(source.info)


def inspect_file(path):
    with Image.open(path) as image:
        image.load()
        return image.format, fingerprint(image)


def measure(operations, rounds):
    """Alternate method order to reduce systematic timing bias."""
    process = psutil.Process()
    fds, threads = process.num_fds(), process.num_threads()
    times = {name: [] for name in operations}
    for index in range(rounds + 1):
        order = list(operations)
        if index % 2:
            order.reverse()
        for name in order:
            start = time.perf_counter_ns()
            operations[name]()
            elapsed = (time.perf_counter_ns() - start) / 1e6
            if index:
                times[name].append(elapsed)
    if process.num_fds() != fds or process.num_threads() != threads:
        raise AssertionError('FD/thread count changed during timed operations')
    return {name: statistics.median(values) for name, values in times.items()}


def check_web(source, directory, thumbnail, rounds):
    methods = {
        'native': lambda p: web_candidate(source, p, thumbnail),
        'current': lambda p: fi.save_web_picture(source, p, thumbnail),
        'opaque-rgb': lambda p: web_candidate(source, p, thumbnail, opaque_rgb=True),
        'fast-png': lambda p: web_candidate(source, p, thumbnail, fast_png=True),
        'combined': lambda p: web_candidate(source, p, thumbnail, opaque_rgb=True, fast_png=True),
    }
    paths = {name: directory / (name + '.png') for name in methods}
    sizes = {name: op(paths[name]) for name, op in methods.items()}
    expected = inspect_file(paths['native'])
    baseline_length = paths['native'].stat().st_size
    for name, path in paths.items():
        if sizes[name] != sizes['native'] or inspect_file(path) != expected:
            raise AssertionError(('PNG decoded pixels, mode, size or metadata differ', name))
    timings = measure({name: lambda op=op, p=paths[name]: op(p)
                       for name, op in methods.items()}, rounds)
    print(f'  web {"thumbnail" if thumbnail else "full"}: {sizes["current"]}, exact decoded pixels/metadata')
    for name, ms in timings.items():
        length = paths[name].stat().st_size
        print(f'    {name:12s} {ms:9.3f} ms  {timings["native"]/ms:5.2f}x  '
              f'{length:9d} bytes  {(length/baseline_length-1)*100:+7.2f}%')
    # Separately time resize-only (including explicit cleanup) and PNG encoding
    # on the already resized output; independent stage medians need not sum.
    def resize_only(fast):
        with web_pixels(source, thumbnail, fast):
            pass
    with web_pixels(source, thumbnail) as output:
        stage = measure({'resize-native': lambda: resize_only(False),
                         'resize-rgb': lambda: resize_only(True),
                         'encode-native': lambda: output.save(directory/'stage.png', 'PNG', quality=55, exif=''),
                         'encode-fast': lambda: output.save(directory/'stage.png', 'PNG', quality=55, exif='', compress_level=1)}, rounds)
    print('    stages: ' + ', '.join(f'{name}={ms:.3f} ms' for name, ms in stage.items()))


def check_mms(source, directory, rounds):
    path = directory/'current.jpg'
    alt = directory/'reordered.jpg'
    fi.save_mms_picture(source, path)
    mms_reordered(source, alt)
    same = path.read_bytes() == alt.read_bytes()
    pixels_same = inspect_file(path) == inspect_file(alt)
    def convert_resize():
        with closing(source.convert('RGB')) as output:
            output.thumbnail((500, 500))
    with closing(source.convert('RGB')) as output:
        output.thumbnail((500, 500))
        timings = measure({'current': lambda: fi.save_mms_picture(source, path),
                           'convert-resize': convert_resize,
                           'encode': lambda: output.save(directory/'stage.jpg', 'JPEG')}, rounds)
        print(f'  MMS: {output.size}, {path.stat().st_size} bytes; ' +
              ', '.join(f'{name}={ms:.3f} ms' for name, ms in timings.items()))
    print(f'    resize-before-convert experiment: bytes equal={same}, decoded pixels/metadata equal={pixels_same}; not accepted as a general replacement')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', type=int, nargs=2, default=(3000, 2000))
    parser.add_argument('--rounds', type=int, default=5)
    parser.add_argument('--texture', choices=('smooth', 'noise'), default='smooth')
    parser.add_argument('--case', choices=('all', 'opaque', 'mixed', 'rgb'), default='all')
    parser.add_argument('--full-web', action='store_true')
    args = parser.parse_args()
    if min(args.size) < 1 or args.rounds < 1:
        parser.error('dimensions and rounds must be positive')
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}; {tuple(args.size)}, {args.texture}, {args.rounds} rounds')
    cases = ('opaque', 'mixed', 'rgb') if args.case == 'all' else (args.case,)
    with tempfile.TemporaryDirectory(prefix='frame-export-benchmark-') as tmp:
        for case in cases:
            with closing(fixture(tuple(args.size), case, args.texture)) as source:
                original = fingerprint(source)
                print(f'{case}:', flush=True)
                check_web(source, Path(tmp), True, args.rounds)
                if args.full_web:
                    check_web(source, Path(tmp), False, args.rounds)
                check_mms(source, Path(tmp), args.rounds)
                if fingerprint(source) != original:
                    raise AssertionError('source image changed')
    print('PASS: PNG equivalence, source ownership and sampled FD/thread checks; MMS reorder is exploratory only.')


if __name__ == '__main__':
    main()
