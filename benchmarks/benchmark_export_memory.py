#!/usr/bin/env python3
"""Isolated Linux export RSS and ownership checks; synthetic files, no messaging."""
import argparse
from array import array
from contextlib import ExitStack, closing
import gc
import hashlib
import os
from pathlib import Path
import platform
import statistics
import subprocess  # nosec B404
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
import weakref

from PIL import Image, __version__ as pillow_version
import psutil
from benchmarks.benchmark_exports import fixture, inspect_file, web_candidate
from pictureframe import image_processing as images

MIB = 1024 ** 2
CASES = ('opaque', 'mixed', 'rgb')
OPERATIONS = ('thumbnail', 'full', 'mms', 'display-thumbnail', 'display-full',
              'failure', 'mms-failure')


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def high_water():
    with open('/proc/self/status', encoding='ascii') as status:
        for line in status:
            if line.startswith('VmHWM:'):
                return int(line.split()[1]) / 1024
    raise RuntimeError('Linux VmHWM unavailable')


def digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def noop(*args, **kwargs):
    pass


class Ownership:
    """Track only app-owned returned/saved images, without retaining the images."""
    def __init__(self):
        self.records = []
        self.checked = 0
        self.fail_save = False
        self.save_count = 0
        self.close = Image.Image.close
        self.save = Image.Image.save

    def remember(self, image, explicit=True):
        for record in self.records:
            if record[0]() is image:
                return
        self.records.append([weakref.ref(image), explicit, False])

    def close_image(self, image):
        self.close(image)
        for record in self.records:
            if record[0]() is image:
                record[2] = True

    def save_image(self, image, filename, *args, **kwargs):
        self.save_count += 1
        self.remember(image)
        if self.fail_save:
            # Exercise cleanup after a partial write, not just before encoding.
            Path(filename).write_bytes(b'incomplete export')
            raise OSError('injected export failure')
        return self.save(image, filename, *args, **kwargs)

    def check(self, borrowed):
        for ref, explicit, closed in self.records:
            if any(ref() is image for image in borrowed):
                require(not closed, 'borrowed image closed')
            else:
                require(not explicit or closed, 'owned export image not explicitly closed')
                require(ref() is None, 'temporary image retained after cycle')
                self.checked += 1
        self.records.clear()


class Workload:
    def __init__(self, args, paths, root, stack):
        self.args, self.paths, self.root = args, paths, root
        self.ownership = Ownership()
        self.sources = {}
        self.loads = self.errors = self.failures = self.retries = 0
        self.factor = 1
        self.rotation = args.rotation
        self.display = None
        self.is_display = args.operation.startswith('display-') or args.operation == 'failure'
        self.thumbnail = args.operation not in ('full', 'display-full')
        self.mms = args.operation.startswith('mms')
        self.output = root / ('export.jpg' if self.mms else 'cur.png')
        if self.is_display:
            # Use the existing offline fixture to import the real Display class.
            # Replace all hot-path Mocks with non-recording callables.
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
            from test_support import make_display
            m, d = make_display()
            self.module, self.display = m, d
            m.LOCAL_DIR = str(next(iter(paths.values())).parent)
            m.WEB_DIR = str(root) + os.sep
            m.START_WEBSERVER = True
            m.THUMBNAIL = self.thumbnail
            m.COLOR_BACKGROUND = False
            d.writeToWebServer = noop
            m.logger = SimpleNamespace(debug=noop, info=noop, warning=noop, error=noop)
            m.logException = self.log_error
            d.canvas = SimpleNamespace(winfo_width=lambda: 800, winfo_height=lambda: 480, delete=noop)
            d.setImage = lambda *args: True  # exclude GUI rendering, retain actual slot ownership
            d.addShowingDayYear = noop
            d.currentImages = []
            d.collage = m.NO_COLLAGE.copy()
            d.showingThisDay = False
            d.lastSaved = None
            d.getBrightness = lambda: self.factor
            decode = images._open_decoded
            prepare = d._prepareRotatedPicture
            prepared = 0

            def tracked_decode(filename):
                nonlocal prepared
                prepared = 0
                self.loads += 1
                image = decode(filename)
                self.ownership.remember(image)
                return image

            def tracked_prepare(original, filename, rotation, brightness):
                nonlocal prepared
                prepared += 1
                image = prepare(original, filename, rotation, brightness)
                self.ownership.remember(image, explicit=prepared > 1)
                return image

            stack.enter_context(patch.object(images, '_open_decoded', tracked_decode))
            d._prepareRotatedPicture = tracked_prepare
        else:
            for case, path in paths.items():
                source = stack.enter_context(closing(Image.open(path)))
                source.load()
                self.sources[case] = source
        owner = self.ownership
        # No mock call histories, and no raising Pillow's stored closed-image
        # exception (which was the source of the animation benchmark cycle).
        stack.enter_context(patch.object(Image.Image, 'close', lambda image: owner.close_image(image)))
        stack.enter_context(patch.object(Image.Image, 'save', lambda image, *a, **k: owner.save_image(image, *a, **k)))

    def log_error(self, error, *args, **kwargs):
        if not self.ownership.fail_save or not isinstance(error, OSError) or str(error) != 'injected export failure':
            raise RuntimeError('unexpected application error') from error
        self.errors += 1

    def loads_in_call(self):
        return self.loads - self.start_loads

    def open_display(self, expected_publish):
        d = self.display
        previous = weakref.ref(d.currentImage()) if d.currentImages else None
        self.start_loads = self.loads
        before = self.ownership.save_count
        require(d.openImage(), 'display load failed')
        require(self.loads_in_call() == 1, 'unexpected decode count')
        require(self.ownership.save_count == before + 1, 'expected one save attempt')
        require(previous is None or previous() is None, 'previous display image retained')
        if expected_publish:
            require(d.lastSaved == d.currentImageData and self.output.is_file(), 'publication failed')
        self.ownership.check((d.currentImage(),))

    def direct(self, case):
        source = self.sources[case]
        if self.mms:
            images.save_mms_picture(source, self.output)
        elif self.args.worker == 'native':
            web_candidate(source, self.output, self.thumbnail)
        else:
            images.save_web_picture(source, self.output, self.thumbnail)

    def cycle(self, index):
        case = tuple(self.paths)[index % len(self.paths)]
        self.last_case = case
        if self.is_display:
            d = self.display
            self.factor = {'neutral': 1, 'dim': 0.3, 'alternating': (1, 0.3, 0, 1.5)[index % 4]}[self.args.brightness]
            d.currentImageData = dict(id=index, path=self.paths[case].name, rotation=self.rotation,
                                      year=2026, month=1, day=1, show=True)
            # Each index is a fresh navigation; deliberately retry the same row on failure.
            if self.args.operation == 'failure' and self.output.exists():
                before, saved, errors = digest(self.output), d.lastSaved, self.errors
                self.ownership.fail_save = True
                try:
                    self.open_display(False)
                finally:
                    self.ownership.fail_save = False
                require(self.errors == errors + 1 and d.lastSaved == saved, 'failure was not isolated')
                require(digest(self.output) == before, 'failed save altered published PNG')
                self.failures += 1
                self.open_display(True)
                self.retries += 1
            else:
                self.open_display(True)
        else:
            if self.args.operation == 'mms-failure':
                self.ownership.fail_save = True
                try:
                    self.direct(case)
                except OSError as error:
                    require(str(error) == 'injected export failure', 'unexpected MMS error')
                else:
                    raise AssertionError('MMS failure did not propagate')
                finally:
                    self.ownership.fail_save = False
                self.ownership.check(tuple(self.sources.values()))
                self.failures += 1
                self.direct(case)
                self.retries += 1
            else:
                self.direct(case)
            self.ownership.check(tuple(self.sources.values()))

    def verify_output(self, index):
        """Run decoded equivalence outside measured HWM/timing, for every case/factor."""
        self.cycle(index)
        path = self.paths[self.last_case]
        reference = self.root / ('reference.jpg' if self.mms else 'reference.png')
        with closing(Image.open(path)) as original:
            original.load()
            if self.is_display:
                with closing(original.convert('RGBA')) as rgba:
                    with closing(rgba.rotate(self.rotation, expand=True)) as rotated:
                        web_candidate(rotated, reference, self.thumbnail)
                        # Verify display and browser pixels independently. The
                        # display test uses actual production brightness rules.
                        with closing(images.load_picture(path, lambda: self.factor, self.log_error)) as adjusted:
                            with closing(adjusted.rotate(self.rotation, expand=True)) as expected:
                                require(self.display.currentImage().tobytes() == expected.tobytes(), 'display brightness differs')
            elif self.mms:
                with closing(original.convert('RGB')) as jpg:
                    jpg.thumbnail((500, 500))
                    jpg.save(reference)
            else:
                web_candidate(original, reference, self.thumbnail)
            if not self.is_display:
                source = self.sources[self.last_case]
                require((source.mode, source.size, source.info, source.tobytes()) ==
                        (original.mode, original.size, original.info, original.tobytes()), 'source image modified')
        require(inspect_file(self.output) == inspect_file(reference), 'decoded export differs from reference')
        # Reference outputs are not part of measured ownership counters.
        self.ownership.records.clear()


def worker(args):
    cases = CASES if args.case == 'alternating' else (args.case,)
    paths = {case: Path(args.fixture_dir) / (case + '.png') for case in cases}
    with tempfile.TemporaryDirectory(prefix='frame-export-memory-worker-') as directory, ExitStack() as stack:
        work = Workload(args, paths, Path(directory), stack)
        times = array('d', [0.0]) * args.iterations
        process = psutil.Process()
        cold = process.memory_info().rss / MIB, high_water()
        for i in range(args.warmup):
            work.cycle(i)
        gc.collect()  # one baseline collection, never during measured cycles
        base = process.memory_info().rss / MIB
        warm_hwm = high_water()
        fds, threads = process.num_fds(), process.num_threads()
        loads, checked, failures, retries = work.loads, work.ownership.checked, work.failures, work.retries
        peak = base
        print(f'  cold RSS/HWM={cold[0]:.3f}/{cold[1]:.3f}; warm RSS/HWM={base:.3f}/{warm_hwm:.3f} MiB', flush=True)
        for i in range(args.iterations):
            start = time.perf_counter_ns()
            work.cycle(args.warmup + i)
            times[i] = (time.perf_counter_ns() - start) / 1e6
            if i == 0 or (i+1) % args.sample_every == 0 or i+1 == args.iterations:
                rss = process.memory_info().rss / MIB
                peak = max(peak, rss)
                require(process.num_fds() == fds and process.num_threads() == threads, 'FD/thread growth')
                print(f'  {i+1:6d} RSS={rss:.3f} delta={rss-base:+.3f} MiB; FDs={fds} threads={threads}', flush=True)
        final, hwm = process.memory_info().rss / MIB, high_water()
        print(f'  median={statistics.median(times):.3f} ms/cycle; final RSS/HWM={final:.3f}/{hwm:.3f}; '
              f'net={final-base:+.3f}; sampled peak growth={peak-base:+.3f} MiB', flush=True)
        print(f'  measured loads={work.loads-loads}; released tracked temporaries={work.ownership.checked-checked}; '
              f'failures/retries={work.failures-failures}/{work.retries-retries}', flush=True)
        collected = gc.collect()
        print(f'  after GC RSS={process.memory_info().rss/MIB:.3f} MiB; collected={collected}', flush=True)
        # With three image cases and four brightness factors, twelve cycles
        # cover every pair. Verification is deliberately after RSS/HWM capture.
        checks = len(cases) * (4 if work.is_display and args.brightness == 'alternating' else 1)
        for i in range(checks):
            work.verify_output(args.warmup + args.iterations + i)
        require(process.num_fds() == fds and process.num_threads() == threads, 'FD/thread growth after verification')
        print('PASS: decoded output, source ownership, explicit temporary cleanup, sampled FD/thread stability', flush=True)
        if work.display is not None:
            work.display.currentImage().close()
            work.display.currentImages.clear()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', type=int, nargs=2, default=(3000, 2000))
    parser.add_argument('--case', choices=(*CASES, 'alternating', 'all'), default='all')
    parser.add_argument('--operation', choices=OPERATIONS, default='thumbnail')
    parser.add_argument('--brightness', choices=('neutral', 'dim', 'alternating', 'both'), default='both')
    parser.add_argument('--rotation', type=int, choices=(0, 90, 180, 270), default=0)
    parser.add_argument('--texture', choices=('smooth', 'noise'), default='smooth')
    parser.add_argument('--iterations', type=int, default=32)
    parser.add_argument('--warmup', type=int, default=8)
    parser.add_argument('--sample-every', type=int, default=8)
    parser.add_argument('--worker', choices=('native', 'current'), help=argparse.SUPPRESS)
    parser.add_argument('--fixture-dir', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if min(*args.size, args.iterations, args.warmup, args.sample_every) < 1:
        parser.error('positive sizes and counts required')
    if args.worker:
        if not args.fixture_dir or args.case == 'all' or args.brightness == 'both':
            parser.error('invalid internal worker arguments')
        worker(args)
        return
    cases = CASES if args.case == 'all' else (args.case,)
    is_display = args.operation.startswith('display-') or args.operation == 'failure'
    factors = ('neutral', 'dim') if is_display and args.brightness == 'both' else (args.brightness if args.brightness != 'both' else 'neutral',)
    methods = ('native', 'current') if args.operation in ('thumbnail', 'full') else ('current',)
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}; '
          f'{tuple(args.size)}, {args.texture}, {args.operation}, {args.iterations} cycles, {args.warmup} warmup', flush=True)
    with tempfile.TemporaryDirectory(prefix='frame-export-memory-fixtures-') as directory:
        names = CASES if args.case in ('all', 'alternating') else cases
        paths = {case: Path(directory) / (case + '.png') for case in names}
        for case, path in paths.items():
            with closing(fixture(tuple(args.size), case, args.texture)) as source:
                source.save(path, compress_level=1)
        initial = {case: digest(path) for case, path in paths.items()}
        for case in cases:
            for brightness in factors:
                for method in methods:
                    print(f'{case} / {brightness} / {method}:', flush=True)
                    subprocess.run([sys.executable, '-m', 'benchmarks.benchmark_export_memory',  # nosec B603
                                    '--worker', method, '--fixture-dir', directory,
                                    '--case', case, '--operation', args.operation, '--brightness', brightness,
                                    '--rotation', str(args.rotation), '--iterations', str(args.iterations),
                                    '--warmup', str(args.warmup), '--sample-every', str(args.sample_every)], check=True)
        require(initial == {case: digest(path) for case, path in paths.items()}, 'fixture files changed')
    print('PASS: all isolated export workloads; RSS/HWM observational, not a leak threshold')


if __name__ == '__main__':
    main()
