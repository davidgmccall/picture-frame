"""Isolated Linux RSS and lifecycle stress comparison for grow transitions."""
import argparse
from array import array
from contextlib import ExitStack
import gc
import hashlib
import json
import platform
import statistics
import subprocess  # nosec B404
import sys
import time
from types import SimpleNamespace

import psutil
from PIL import ImageTk, __version__ as pillow_version
from pictureframe import image_transitions as animation
from benchmarks.benchmark_animation import (
    MemoryCanvas, MemoryPhoto, baseline_transition, candidate_photo, source_image,
)

MIB = 1024 * 1024
METHODS = ('native', 'current')
CASES = ('opaque', 'mixed', 'churn')


def high_water():
    # VmHWM belongs to this executable memory map, not the parent process.
    with open("/proc/self/status", encoding="ascii") as status:
        for line in status:
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024
    raise RuntimeError("Linux VmHWM unavailable")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_closed(image):
    if image is not None:
        try:
            image.getpixel((0, 0))
        except ValueError as error:
            # Pillow stores this exception on the closed image. Do not leave
            # a traceback referencing the image through the getpixel frame.
            error.__traceback__ = None
            return
        raise AssertionError('Transition-owned RGB image remains open')


def prepared_copy(display):
    state = vars(display).get('_transition_prepared')
    return None if state is None else state[2]


class Workload:
    def __init__(self, args, root, sources):
        self.args = args
        self.root = root
        self.sources = sources
        if root is None:
            self.canvas = MemoryCanvas(*args.canvas)
            self.factory = MemoryPhoto
        else:
            from tkinter import Canvas
            self.canvas = Canvas(root, width=args.canvas[0], height=args.canvas[1],
                                 highlightthickness=0, borderwidth=0)
            self.canvas.pack()
            self.factory = ImageTk.PhotoImage
        self.display = SimpleNamespace(canvas=self.canvas, transitionId=0,
                                       idToDelete=0, transitionImage=None)
        self.display.haveCurrentImage = lambda: True
        self.display.currentResizedImage = lambda: self.source
        self.errors = []
        self.set_size(*args.canvas)
        self.tk_initial = self.tk_names()

    def tk_names(self):
        return set(self.root.tk.call('image', 'names')) if self.root else set()

    def set_size(self, width, height):
        if self.root is None:
            self.canvas.width, self.canvas.height = width, height
        else:
            self.canvas.configure(width=width, height=height)
            self.root.update_idletasks()
        require((self.canvas.winfo_width(), self.canvas.winfo_height()) == (width, height),
                'Canvas size mismatch; use a sufficiently large X display')

    def tick(self):
        kwargs = dict(steps=self.args.steps, view_duration=20,
                      log_exception=self.errors.append)
        if self.args.worker == 'current':
            animation.transition(self.display, **kwargs)
        else:
            baseline_transition(self.display, **kwargs, render=self.render)
        if self.errors:
            raise RuntimeError('Transition failed') from self.errors[0]

    def render(self, image, size=None):
        return candidate_photo(image, size, 'native', None, self.factory)

    def cleanup(self):
        d = self.display
        old = prepared_copy(d)
        animation.clear_prepared(d)
        check_closed(old)
        if self.root is not None:
            self.canvas.delete('all')
        d.transitionImage = None
        d.transitionId = d.idToDelete = 0
        if self.root is not None:
            self.root.update_idletasks()
        require('_transition_prepared' not in vars(d), 'Prepared cache retained')
        require(self.tk_names() == self.tk_initial, 'Retained Tk image names')

    def cycle(self, index):
        # Alternate source opacity and vary the interruption point. Resize and
        # replacement deliberately happen while a grow transition is active.
        d = self.display
        case = self.args.case
        source_index = (index // 4) % len(self.sources)
        self.source = self.sources[source_index]
        action = ('complete', 'cancel', 'replace', 'resize')[index % 4] if case == 'churn' else 'complete'
        self.kind = 8 + index % 9
        self.set_size(*self.args.canvas)
        start = time.perf_counter_ns()
        ticks = 0
        try:
            self.tick()
            ticks += 1
            require(d.transitionId != 0, 'Transition did not start')
            if action != 'complete':
                for _ in range(1 + (index // 4) % 2):
                    self.tick()
                    ticks += 1
                    require(d.transitionId != 0, 'Transition completed before interruption')
                old = prepared_copy(d)
                if action == 'cancel':
                    d.transitionId = 0
                    animation.clear_prepared(d)
                else:
                    if action == 'replace':
                        self.source = self.sources[1 - source_index]
                    else:
                        self.set_size(self.args.canvas[0] - 8, self.args.canvas[1] - 8)
                    self.tick()
                    ticks += 1
                check_closed(old)
                del old
            for _ in range(max(self.args.steps * 5, 100)):
                if not d.transitionId:
                    break
                old = prepared_copy(d)
                self.tick()
                ticks += 1
                if not d.transitionId:
                    check_closed(old)
                del old
            else:
                raise AssertionError('Transition did not finish')
            require('_transition_prepared' not in vars(d), 'Cache retained after completion')
        finally:
            self.cleanup()
        return (time.perf_counter_ns() - start) / 1e6, ticks, action


def worker(args):
    with ExitStack() as stack:
        cases = (True, False) if args.case == 'churn' else (args.case == 'opaque',)
        sources = [stack.enter_context(source_image(tuple(args.size), opaque)) for opaque in cases]
        hashes = [hashlib.sha256(image.tobytes()).digest() for image in sources]
        root = None
        if args.tk:
            from tkinter import Tk
            root = Tk()
            stack.callback(root.destroy)
        workload = Workload(args, root, sources)
        # Replace functions directly instead of mocks: Mock call histories can
        # retain closed images and distort sustained-memory measurements.
        original_random, original_photo = animation.secrets.randbelow, animation.ImageTk.PhotoImage
        stack.callback(setattr, animation.secrets, 'randbelow', original_random)
        stack.callback(setattr, animation.ImageTk, 'PhotoImage', original_photo)
        animation.secrets.randbelow = lambda limit: workload.kind
        animation.ImageTk.PhotoImage = workload.factory
        stack.callback(workload.cleanup)
        process = psutil.Process()
        gc.collect()
        cold_rss = process.memory_info().rss / MIB
        cold_hwm = high_water()
        for i in range(args.warmup):
            workload.cycle(i)
        # Reserve the exact timing/tick buffers and sample slots before the
        # baseline. No per-cycle result tuples accumulate during measurement.
        durations = array('d', [0.0]) * args.iterations
        ticks = array('Q', [0]) * args.iterations
        actions = ('complete', 'cancel', 'replace', 'resize')
        counts = dict.fromkeys(actions, 0)
        sample_cycles = sorted({1, args.iterations, *range(args.sample_every,
                                                         args.iterations + 1,
                                                         args.sample_every)})
        sample_rss = array('d', [0.0]) * len(sample_cycles)
        sample_fds = array('Q', [0]) * len(sample_cycles)
        sample_threads = array('Q', [0]) * len(sample_cycles)
        sample_index = 0
        gc.collect()
        baseline = process.memory_info().rss / MIB
        warm_hwm = high_water()
        initial_fds, initial_threads = process.num_fds(), process.num_threads()
        peak_rss, peak_fds, peak_threads = baseline, initial_fds, initial_threads
        for i in range(args.iterations):
            duration, count, action = workload.cycle(i)
            durations[i] = duration
            ticks[i] = count
            counts[action] += 1
            rss = process.memory_info().rss / MIB
            fds, threads = process.num_fds(), process.num_threads()
            peak_rss, peak_fds, peak_threads = max(peak_rss, rss), max(peak_fds, fds), max(peak_threads, threads)
            if i == 0 or (i + 1) % args.sample_every == 0 or i + 1 == args.iterations:
                sample_rss[sample_index] = rss
                sample_fds[sample_index] = fds
                sample_threads[sample_index] = threads
                sample_index += 1
        gc.collect()
        final_rss = process.memory_info().rss / MIB
        final_hwm = high_water()
        final_fds, final_threads = process.num_fds(), process.num_threads()
        # Hash after recording HWM: verification itself allocates image bytes.
        require([hashlib.sha256(image.tobytes()).digest() for image in sources] == hashes,
                'Source pixels changed')
        require(final_fds == initial_fds and peak_fds == initial_fds, 'FD growth')
        require(final_threads == initial_threads and peak_threads == initial_threads, 'Thread growth')
        require(sample_index == len(sample_cycles), 'Sample count mismatch')
        # Expand output and sort for the exact median only after RSS/HWM
        # measurements, so reporting allocations cannot inflate those values.
        samples = [[cycle, round(rss, 3), fds, threads]
                   for cycle, rss, fds, threads in zip(sample_cycles, sample_rss,
                                                      sample_fds, sample_threads, strict=True)]
        summary = dict(cold_rss=cold_rss, cold_hwm=cold_hwm, baseline=baseline,
                       warm_hwm=warm_hwm, hwm=final_hwm, final_rss=final_rss,
                       growth=final_rss-baseline, sampled_growth=peak_rss-baseline,
                       fds=[initial_fds, final_fds, peak_fds],
                       threads=[initial_threads, final_threads, peak_threads], samples=samples,
                       median_ms=statistics.median(durations),
                       counts=[counts[action] for action in actions],
                       ticks=list(ticks))
        print(json.dumps(summary), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', nargs=2, type=int, default=(1440, 1080))
    parser.add_argument('--canvas', nargs=2, type=int, default=(1920, 1080))
    parser.add_argument('--steps', type=int, default=12)
    parser.add_argument('--iterations', type=int, default=100)
    parser.add_argument('--warmup', type=int, default=8)
    parser.add_argument('--sample-every', type=int, default=25)
    parser.add_argument('--trials', type=int, default=1)
    parser.add_argument('--cases', nargs='+', choices=CASES, default=CASES)
    parser.add_argument('--tk', action='store_true')
    parser.add_argument('--worker', choices=METHODS, help=argparse.SUPPRESS)
    parser.add_argument('--case', choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('Linux is required for VmHWM and FD semantics')
    if (min(*args.size, *args.canvas) < 64 or not 8 <= args.steps <= min(args.size)//2
            or min(args.iterations, args.sample_every, args.trials) < 1 or args.warmup < 8):
        parser.error('Use dimensions >=64, steps >=8 and <=half shortest source dimension, warmup >=8, positive counts')
    if args.worker:
        worker(args)
        return
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}', flush=True)
    print(f'{tuple(args.size)} -> {tuple(args.canvas)}, {args.steps} steps, {args.iterations} measured cycles, '
          f'{args.warmup} warmup, {args.trials} fresh processes per method/case; '
          f'{"real Tk" if args.tk else "simulated canvas"}', flush=True)
    for case in args.cases:
        rows = {method: [] for method in METHODS}
        for trial in range(args.trials):
            for method in METHODS[::1 if trial % 2 == 0 else -1]:
                command = [sys.executable, '-m', 'benchmarks.benchmark_animation_memory',
                           '--worker', method, '--case', case, '--size', *map(str, args.size),
                           '--canvas', *map(str, args.canvas), '--steps', str(args.steps),
                           '--iterations', str(args.iterations), '--warmup', str(args.warmup),
                           '--sample-every', str(args.sample_every)]
                if args.tk:
                    command.append('--tk')
                row = json.loads(subprocess.check_output(command, text=True))  # nosec B603
                rows[method].append(row)
                print(f'\n{case} {method} trial {trial+1}: {row["median_ms"]:.3f} ms/cycle; '
                      f'cold RSS/HWM {row["cold_rss"]:.2f}/{row["cold_hwm"]:.2f} MiB; '
                      f'warm RSS/HWM {row["baseline"]:.2f}/{row["warm_hwm"]:.2f}; '
                      f'final RSS/HWM {row["final_rss"]:.2f}/{row["hwm"]:.2f}; '
                      f'net RSS {row["growth"]:+.2f}; sampled peak growth {row["sampled_growth"]:+.2f} MiB', flush=True)
                print(f'  FDs (start/end/peak): {row["fds"]}; threads: {row["threads"]}; '
                      f'complete/cancel/replace/resize: {row["counts"]}; ticks: {sum(row["ticks"])}', flush=True)
                print(f'  Cycle/RSS MiB/FDs/threads: {row["samples"]}', flush=True)
            require(rows['native'][-1]['ticks'] == rows['current'][-1]['ticks'], 'Tick count mismatch')
            require(rows['native'][-1]['counts'] == rows['current'][-1]['counts'], 'Action count mismatch')
        def median(method, key, rows=rows):
            return statistics.median(row[key] for row in rows[method])
        print(f'  {case} median HWM native/current: {median("native", "hwm"):.2f}/{median("current", "hwm"):.2f} MiB; '
              f'current minus native: {median("current", "hwm")-median("native", "hwm"):+.2f} MiB; '
              f'speedup {median("native", "median_ms")/median("current", "median_ms"):.2f}x', flush=True)
    print('\nPASS: Tick counts, source ownership, prepared-image cleanup and sampled FD/thread stability verified.'
          + (' Tk image names returned to baseline each cycle.' if args.tk else ''), flush=True)
    print('RSS/HWM are observations, not a pass/fail memory threshold.', flush=True)


if __name__ == '__main__':
    main()
