#!/usr/bin/env python3
"""Isolated Linux peak RSS measurements, including native Pillow buffers."""
import argparse
import resource
import subprocess
import sys
import tempfile
from pathlib import Path
from PIL import Image
from pictureframe import image_processing

CASES = ('background-old', 'background-new', 'thumbnail-old', 'thumbnail-new',
         'resize', 'collage-4', 'collage-5')


def peak_mib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def run_case(case):
    image = Image.new('RGBA', (4000, 3000), 'steelblue')
    baseline = peak_mib()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'thumb.png'
        if case == 'background-old':
            sample = image.copy()
            sample.thumbnail((1, 1))
        elif case == 'background-new':
            image_processing.background_color(image)
        elif case == 'thumbnail-old':
            sample = image.copy()
            sample.thumbnail((600, 600))
            sample.save(path, 'PNG', quality=55, exif='')
        elif case == 'thumbnail-new':
            image_processing.save_web_picture(image, path, True)
        elif case == 'resize':
            sample = image_processing.resize_for_display(image, 1920, 1440)
        else:
            count = int(case[-1])
            originals = [image] + [Image.new('RGBA', image.size, 'steelblue') for _ in range(count - 1)]
            # Keep every resized image alive through the peak measurement.
            _resized = [image_processing.resize_for_display(item, 960, 720) for item in originals]
        peak = peak_mib()
        print(f'{case:16s} {baseline:10.1f} {peak:10.1f} {peak-baseline:10.1f}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=CASES)
    args = parser.parse_args()
    if args.case:
        run_case(args.case)
    else:
        print(f'{"Operation":16s} {"Base MiB":>10s} {"Peak MiB":>10s} {"Extra MiB":>10s}', flush=True)
        for case in CASES:
            subprocess.run([sys.executable, '-m', 'benchmarks.benchmark_memory', '--case', case], check=True)


if __name__ == '__main__':
    main()
