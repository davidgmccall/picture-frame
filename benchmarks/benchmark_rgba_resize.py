#!/usr/bin/env python3
"""Synthetic, pixel-exact comparisons of public Pillow resize paths."""
import argparse
from contextlib import closing
import platform
import random
import statistics
import time

from PIL import Image, __version__ as pillow_version
from pictureframe.image_processing import resize_for_display


RESAMPLE = Image.Resampling.BILINEAR


def native(image, size):
    return image.resize(size, RESAMPLE)


def current(image, size):
    return resize_for_display(image, *size)


def opaque_rgb(image, size):
    """Only valid when opacity has already been established."""
    with image.convert('RGB') as rgb:
        with rgb.resize(size, RESAMPLE) as resized:
            return resized.convert('RGBA')


def legacy(image, size):
    """The v1.0.3 opaque RGBA path, for these RGBA resize scenarios."""
    opaque = image.getextrema()[3] == (255, 255)
    return opaque_rgb(image, size) if opaque else native(image, size)


def opacity_cost(image, rounds):
    """Measure detection costs separately from resizing."""
    def all_channels():
        return image.getextrema()[3] == (255, 255)

    def alpha_channel():
        with closing(image.getchannel('A')) as alpha:
            return alpha.getextrema() == (255, 255)

    assert all_channels() == alpha_channel()
    methods = [('all channels', all_channels), ('alpha channel', alpha_channel)]
    samples = {name: [] for name, _ in methods}
    for iteration in range(rounds):
        for name, method in methods[::1 if iteration % 2 == 0 else -1]:
            start = time.perf_counter_ns()
            method()
            samples[name].append((time.perf_counter_ns() - start) / 1e6)
    print('  opacity detection only:', flush=True)
    for name, values in samples.items():
        print(f'    {name:13} {statistics.median(values):8.3f} ms median', flush=True)


def compare(label, image, size, rounds):
    methods = [('native', native), ('v1.0.3', legacy), ('current', current)]
    original = image.tobytes()
    with closing(native(image, size)) as expected:
        expected_pixels = expected.tobytes()
        for name, method in methods:
            result = method(image, size)
            assert result is not image, f'{label}: {name} borrowed resized source'
            with closing(result):
                assert result.mode == expected.mode and result.size == expected.size
                assert result.tobytes() == expected_pixels, f'{label}: {name} pixels differ'
    assert image.tobytes() == original, f'{label}: source changed'
    del original, expected_pixels
    print(f'\n{label}: {image.size} -> {size} ({rounds} rounds)', flush=True)
    opacity_cost(image, rounds)
    for extract in (False, True):
        samples = {name: [] for name, _ in methods}
        for iteration in range(rounds):
            order = methods[iteration % len(methods):] + methods[:iteration % len(methods)]
            for name, method in order:
                start = time.perf_counter_ns()
                with closing(method(image, size)) as result:
                    if extract:
                        result.tobytes()
                samples[name].append((time.perf_counter_ns() - start) / 1e6)
        baseline = statistics.median(samples['native'])
        print('  resize + bytes + close' if extract else '  resize + close', flush=True)
        for name, values in samples.items():
            median = statistics.median(values)
            print(f'    {name:12} {median:9.3f} ms median  '
                  f'{min(values):9.3f} min {max(values):9.3f} max  '
                  f'{baseline / median:.2f}x native', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=6)
    args = parser.parse_args()
    if args.rounds < 3:
        parser.error('--rounds must be at least 3')
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}', flush=True)
    with Image.new('RGBA', (4000, 3000), 'steelblue') as image:
        compare('Opaque solid downscale', image, (1920, 1440), args.rounds)
    with Image.frombytes('RGB', (4000, 3000), random.Random(17).randbytes(4000 * 3000 * 3)) as rgb:
        with rgb.convert('RGBA') as image:
            compare('Opaque varied downscale', image, (1920, 1440), args.rounds)
            compare('Opaque strong downscale', image, (640, 480), args.rounds)
            image.putpixel((1999, 1499), (125, 80, 190, 254))
            compare('Single nonopaque pixel downscale', image, (1920, 1440), args.rounds)
    with Image.frombytes('RGBA', (640, 480), random.Random(18).randbytes(640 * 480 * 4)) as image:
        compare('Mixed alpha upscale', image, (1920, 1440), args.rounds)
        image.putalpha(255)
        compare('Opaque varied upscale', image, (1920, 1440), args.rounds)
    print('\nPASS: All compared output pixels match Pillow; sources unchanged before timing.')


if __name__ == '__main__':
    main()
