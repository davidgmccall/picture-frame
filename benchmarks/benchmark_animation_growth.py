"""Compare original and traceback-clearing cleanup probes in fresh processes."""
import argparse
from contextlib import ExitStack
import gc
import hashlib
import os
import platform
import sys
import tracemalloc
import weakref

import psutil
from PIL import Image, __version__ as pillow_version
from pictureframe import image_transitions as animation
from benchmarks import benchmark_animation_memory as stress


def legacy_probe(image):
    """Frozen faulty diagnostic, used only as an experimental control."""
    if image is not None:
        try:
            image.getpixel((0, 0))
        except ValueError:
            return
        raise AssertionError('Transition-owned RGB image remains open')


class Tracker:
    def __init__(self):
        self.live = {}
        self.created = self.closed = self.released = self.unclosed = 0

    def observe(self, image):
        key = id(image)
        if key not in self.live:
            def released(ref):
                _, closed = self.live.pop(key)
                self.released += 1
                self.unclosed += not closed
            self.live[key] = (weakref.ref(image, released), False)
            self.created += 1

    def record_close(self, image):
        key = id(image)
        entry = self.live.get(key)
        if entry is not None and not entry[1]:
            self.live[key] = (entry[0], True)
            self.closed += 1


def probe_demo():
    for name, probe in [('legacy', legacy_probe), ('cleared', stress.check_closed)]:
        gc.collect()
        image = Image.new('RGB', (8, 8))
        ref = weakref.ref(image)
        image.close()
        probe(image)
        del image
        before = ref() is not None
        collected = gc.collect()
        after = ref() is not None
        print(f'{name}: alive before GC={before}, after GC={after}; collected={collected}', flush=True)
        stress.require(not after, 'Image retained after collection')
        if name == 'cleared':
            stress.require(not before, 'Corrected probe retained image before collection')


def allocator_trim():
    """Resolve the optional diagnostic before taking resource baselines."""
    import ctypes
    trim = getattr(ctypes.CDLL(None), 'malloc_trim', None)
    if trim is not None:
        trim.argtypes = [ctypes.c_size_t]
        trim.restype = ctypes.c_int
    return trim


def fd_targets():
    """Describe open Linux descriptors, ignoring the transient listdir FD."""
    result = {}
    for name in os.listdir('/proc/self/fd'):
        try:
            result[name] = os.readlink('/proc/self/fd/' + name)
        except FileNotFoundError:
            continue
    return result


def run(args):
    trim = allocator_trim() if args.trim else None
    if trim is not None:
        # Exercise lazy initialization before warmup and resource baselines.
        print(f'Allocator preflight malloc_trim(0) returned {trim(0)}', flush=True)
    args.worker = 'native' if args.mode == 'native' else 'current'
    with ExitStack() as stack:
        cases = (True, False) if args.case == 'churn' else (args.case == 'opaque',)
        sources = [stack.enter_context(stress.source_image(tuple(args.size), opaque)) for opaque in cases]
        hashes = [hashlib.sha256(image.tobytes()).digest() for image in sources]
        root = None
        if args.tk:
            from tkinter import Tk
            root = Tk()
            stack.callback(root.destroy)
        workload = stress.Workload(args, root, sources)
        tracker = Tracker()
        original_prepare = animation._prepared_source
        original_close = Image.Image.close

        def prepare(display, image, canvas_size):
            prepared = original_prepare(display, image, canvas_size)
            if prepared is not None:
                tracker.observe(prepared)
            return prepared

        def close(image, *a, **kw):
            result = original_close(image, *a, **kw)
            tracker.record_close(image)
            return result

        def replace(obj, name, value):
            stack.callback(setattr, obj, name, getattr(obj, name))
            setattr(obj, name, value)

        replace(animation.secrets, 'randbelow', lambda limit: workload.kind)
        replace(animation.ImageTk, 'PhotoImage', workload.factory)
        replace(animation, '_prepared_source', prepare)
        replace(Image.Image, 'close', close)
        if args.mode == 'legacy':
            replace(stress, 'check_closed', legacy_probe)
        stack.callback(workload.cleanup)
        process = psutil.Process()
        if args.trace:
            tracemalloc.start(5)
            stack.callback(tracemalloc.stop)
        for index in range(args.warmup):
            workload.cycle(index)
        gc.collect()
        initial = tracker.created, tracker.closed, tracker.released
        initial_fds, initial_threads = process.num_fds(), process.num_threads()
        initial_fd_targets = fd_targets()
        before_trace = tracemalloc.take_snapshot() if args.trace else None
        baseline = process.memory_info().rss / stress.MIB
        traced_start = tracemalloc.get_traced_memory()[0] if args.trace else 0
        counts = dict.fromkeys(('complete', 'cancel', 'replace', 'resize'), 0)
        ticks = 0
        elapsed = 0.0
        max_live = 0

        def report(label):
            rss = process.memory_info().rss / stress.MIB
            traced = (tracemalloc.get_traced_memory()[0] - traced_start) / 1024 if args.trace else 0
            print(f'{label:>12} RSS={rss:.3f} MiB delta={rss-baseline:+.3f} HWM={stress.high_water():.3f} '
                  f'created/closed/released/live={tracker.created-initial[0]}/{tracker.closed-initial[1]}/'
                  f'{tracker.released-initial[2]}/{len(tracker.live)} GC={gc.get_count()} '
                  f'traced_delta={traced:+.1f} KiB', flush=True)
            current_fds = process.num_fds()
            if current_fds != initial_fds:
                print(f'FD baseline ({initial_fds}): {initial_fd_targets}', flush=True)
                print(f'FD current ({current_fds}): {fd_targets()}', flush=True)
            stress.require(current_fds == initial_fds, 'FD growth')
            stress.require(process.num_threads() == initial_threads, 'Thread growth')
            return rss

        report('warmup')
        for index in range(args.iterations):
            duration, count, action = workload.cycle(index)
            elapsed += duration
            ticks += count
            counts[action] += 1
            max_live = max(max_live, len(tracker.live))
            stress.require(tracker.created == tracker.closed, 'Prepared RGB copy not explicitly closed')
            stress.require(not tracker.unclosed, 'Prepared RGB copy released without close')
            if args.mode == 'cleared':
                stress.require(not tracker.live, 'Closed prepared RGB object retained after cycle')
            if (index + 1) % args.sample_every == 0 or index + 1 == args.iterations:
                report(str(index + 1))
        before_gc = report('before GC')
        collected = gc.collect()
        after_gc = report('after GC')
        stress.require(not tracker.live and tracker.created == tracker.closed == tracker.released,
                       'Prepared RGB object retained after collection')
        print(f'Collected={collected}; maximum live closed objects after cycle={max_live}; '
              f'RSS recovered by GC={before_gc-after_gc:+.3f} MiB; '
              f'mean={elapsed/args.iterations:.3f} ms/cycle; ticks={ticks}; actions={counts}', flush=True)
        if args.trim:
            # Optional diagnostic, not an application change.
            if trim is None:
                print('malloc_trim unavailable', flush=True)
            else:
                print(f'malloc_trim(0) returned {trim(0)}', flush=True)
                report('after trim')
        if before_trace is not None:
            after_trace = tracemalloc.take_snapshot()
            print('Largest retained Python allocation differences after GC:', flush=True)
            for stat in after_trace.compare_to(before_trace, 'lineno')[:12]:
                print(f'  {stat}', flush=True)
        stress.require([hashlib.sha256(image.tobytes()).digest() for image in sources] == hashes,
                       'Source pixels changed')
        print('PASS: source integrity, explicit close counts, weak-reference release after GC, '
              'sampled FD/thread checks and per-cycle canvas cleanup', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('native', 'legacy', 'cleared'), default='cleared')
    parser.add_argument('--case', choices=stress.CASES, default='opaque')
    parser.add_argument('--size', nargs=2, type=int, default=(128, 96))
    parser.add_argument('--canvas', nargs=2, type=int, default=(160, 96))
    parser.add_argument('--steps', type=int, default=12)
    parser.add_argument('--iterations', type=int, default=1000)
    parser.add_argument('--warmup', type=int, default=16)
    parser.add_argument('--sample-every', type=int, default=200)
    parser.add_argument('--tk', action='store_true')
    parser.add_argument('--trace', action='store_true')
    parser.add_argument('--trim', action='store_true')
    parser.add_argument('--probe-demo', action='store_true')
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('Linux required')
    if min(*args.size, *args.canvas) < 64 or not 8 <= args.steps <= min(args.size)//2 or min(args.iterations, args.sample_every) < 1 or args.warmup < 8:
        parser.error('Use dimensions >=64, 8<=steps<=half shortest image dimension, warmup>=8, positive counts')
    print(f'Python {platform.python_version()}, Pillow {pillow_version}; {args.mode}, {args.case}, '
          f'{tuple(args.size)} -> {tuple(args.canvas)}, {args.iterations} cycles; '
          f'Tk={args.tk}, tracemalloc={args.trace}', flush=True)
    if args.probe_demo:
        probe_demo()
    else:
        run(args)


if __name__ == '__main__':
    main()
