"""Compare existing grow transitions with a transition-local opaque RGB source.

Frozen native geometry loop plus actual production comparison. Run with --tk for real Tk canvas rendering (X display
required), or without it to isolate Pillow resizing and transition geometry.
"""
import argparse
from contextlib import closing, ExitStack
import hashlib
import platform
import random
import statistics
import time
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageTk, __version__ as pillow_version
from pictureframe import image_transitions as animation


METHODS = ('native', 'per-frame', 'prepared', 'current')


class MemoryPhoto:
    def __init__(self, image):
        self.size = image.size

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]


class MemoryCanvas:
    """Only the canvas methods exercised by transition()."""
    def __init__(self, width, height):
        self.width, self.height = width, height
        self.position = None

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height

    def create_image(self, x, y, **kwargs):
        self.position = x, y
        return 1

    def itemconfig(self, item, **kwargs):
        pass

    def move(self, item, dx, dy):
        x, y = self.position
        self.position = x + dx, y + dy

    def coords(self, item):
        return self.position

    def update_idletasks(self):
        pass


def source_image(size, opaque):
    # Deterministic varied pixels, including hidden RGB in transparent pixels.
    with closing(Image.frombytes('L', size, random.Random(1702).randbytes(size[0] * size[1]))) as gray:
        with closing(gray.transpose(Image.Transpose.FLIP_LEFT_RIGHT)) as other:
            with closing(Image.new('L', size, 255)) as solid:
                return Image.merge('RGBA', (gray, other, gray, solid if opaque else other))


def candidate_photo(image, size, method, prepared, factory):
    if size is None or size == image.size:
        return factory(image)
    if method == 'per-frame' and image.mode == 'RGBA':
        with closing(image.getchannel('A')) as alpha:
            opaque = alpha.getextrema() == (255, 255)
        if opaque:
            with closing(image.convert('RGB')) as rgb:
                return candidate_photo(image, size, 'prepared', rgb, factory)
    if prepared is not None:
        with closing(prepared.resize(size, Image.Resampling.BILINEAR)) as resized:
            with closing(resized.convert('RGBA')) as rgba:
                return factory(rgba)
    with closing(image.resize(size, Image.Resampling.BILINEAR)) as resized:
        return factory(resized)



def baseline_transition(self, *, steps, view_duration, log_exception, render):
    try:
        sc = self.canvas
        width  = sc.winfo_width()
        height = sc.winfo_height()
        if not self.haveCurrentImage():
            return
        image=self.currentResizedImage()
        (w,h) = image.size
        if self.transitionId == 0:
            transType=animation.secrets.randbelow(17)
            anchor, x, y, self.transitionSX, self.transitionSY, self.transitionSC = animation.transition_geometry(transType, width, height, w, h, steps)

            self.animationDuration = max(1,int(view_duration*50/steps))
            size = None
            if self.transitionSC:
                dimensions = int(self.transitionSX), int(self.transitionSY)
                if min(dimensions) > 0:
                    size = dimensions
            self.transitionImage = render(image, size)
            self.transitionId=sc.create_image(x,y,
                                              image=self.transitionImage,
                                              anchor=anchor)
        elif self.transitionSC:
            w = self.transitionImage.width()
            h = self.transitionImage.height()
            dimensions = int(w+self.transitionSX), int(h+self.transitionSY)
            size = dimensions if min(dimensions) > 10 else None
            photo = render(image, size)
            sc.itemconfig(self.transitionId,image=photo)
            self.transitionImage = photo
            if w >= width or h >= height:
                self.idToDelete = self.transitionId
                self.transitionId = 0
        else:
            # move transition image
            sc.move(self.transitionId,
                    self.transitionSX,
                    self.transitionSY)
            (x,y) = sc.coords(self.transitionId)
            if ((self.transitionSX >0 and x>=width/2) or
                    (self.transitionSX <0 and x<=width/2) or
                    (self.transitionSY >0 and y>=height/2) or
                    (self.transitionSY <0 and y<=height/2) or
                    x<0 or y<0 or y>height or x>width):
                self.idToDelete = self.transitionId
                self.transitionId = 0
        sc.update_idletasks()
    except Exception as e:
        self.idToDelete = self.transitionId
        self.transitionId = 0
        log_exception(e)


def sequence(source, width, height, steps, kind, method, *, root=None, verify=False):
    if root is None:
        canvas = MemoryCanvas(width, height)
        factory = MemoryPhoto
    else:
        from tkinter import Canvas
        canvas = Canvas(root, width=width, height=height, highlightthickness=0)
        canvas.pack()
        root.update_idletasks()
        if (canvas.winfo_width(), canvas.winfo_height()) != (width, height):
            canvas.destroy()
            raise RuntimeError("Tk canvas dimensions differ from requested size; use a larger X display")
        factory = ImageTk.PhotoImage
    display = SimpleNamespace(canvas=canvas, transitionId=0,
                              haveCurrentImage=lambda: True,
                              currentResizedImage=lambda: source)
    errors, frames, times, states = [], [], [], []

    def capture(image):
        if verify:
            frames.append((image.mode, image.size, hashlib.sha256(image.tobytes()).hexdigest()))
        return factory(image)

    try:
        with ExitStack() as stack:
            stack.enter_context(patch.object(animation.secrets, 'randbelow', return_value=kind))
            stack.enter_context(patch.object(animation.ImageTk, 'PhotoImage', side_effect=capture))
            # Capture original Tk factory before replacing the global reference.
            start = time.perf_counter_ns()
            prepared = None
            if method == 'prepared' and kind >= 8 and source.mode == 'RGBA':
                with closing(source.getchannel('A')) as alpha:
                    opaque = alpha.getextrema() == (255, 255)
                if opaque:
                    prepared = stack.enter_context(closing(source.convert('RGB')))
            setup = time.perf_counter_ns() - start
            start = time.perf_counter_ns()
            for _ in range(max(steps * 5, 100)):
                tick = time.perf_counter_ns()
                if method == 'current':
                    animation.transition(display, steps=steps, view_duration=20, log_exception=errors.append)
                else:
                    baseline_transition(display, steps=steps, view_duration=20, log_exception=errors.append,
                                        render=lambda image, size=None: candidate_photo(image, size, method, prepared, capture))
                times.append(time.perf_counter_ns() - tick)
                if errors:
                    raise RuntimeError('Transition failed') from errors[0]
                if verify:
                    item = display.transitionId or display.idToDelete
                    states.append((tuple(canvas.coords(item)), display.transitionImage.width(),
                                   display.transitionImage.height(), bool(display.transitionId), display.animationDuration))
                if display.transitionId == 0:
                    break
            else:
                raise RuntimeError('Transition did not complete')
            times[0] += setup
        elapsed = time.perf_counter_ns() - start + setup
        if method == 'current' and '_transition_prepared' in vars(display):
            raise AssertionError('Production transition retained its prepared source after completion')
        return elapsed / 1e6, max(times) / 1e6, len(times), frames, states
    finally:
        animation.clear_prepared(display)
        if root is not None:
            canvas.destroy()
        # Drop the last Tk image while its interpreter is still alive.
        display.transitionImage = None


def preflight(source, width, height, steps):
    original = hashlib.sha256(source.tobytes()).digest()
    for kind in range(17):
        expected = sequence(source, width, height, steps, kind, 'native', verify=True)[2:]
        for method in METHODS[1:]:
            actual = sequence(source, width, height, steps, kind, method, verify=True)[2:]
            if actual != expected:
                raise AssertionError(f'Pixel/geometry mismatch: {kind=} {method=}')
    if hashlib.sha256(source.tobytes()).digest() != original:
        raise AssertionError('Source pixels changed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', nargs=2, type=int, default=(1440, 1080))
    parser.add_argument('--canvas', nargs=2, type=int, default=(1920, 1080))
    parser.add_argument('--steps', type=int, default=12)
    parser.add_argument('--rounds', type=int, default=5)
    parser.add_argument('--cases', nargs='+', choices=('opaque', 'mixed'), default=('opaque', 'mixed'))
    parser.add_argument('--tk', action='store_true')
    args = parser.parse_args()
    if min(*args.size, *args.canvas, args.steps, args.rounds) <= 0 or args.steps > min(args.size) // 2:
        parser.error('Use positive dimensions and a step count no larger than half the shortest image dimension')
    print(f'Python {platform.python_version()}, Pillow {pillow_version}, {platform.machine()}', flush=True)
    print(f'{tuple(args.size)} -> canvas {tuple(args.canvas)}, {args.steps} steps, {args.rounds} rounds; '
          f'{"real Tk" if args.tk else "Pillow + simulated canvas"}', flush=True)
    root = None
    if args.tk:
        from tkinter import Tk
        root = Tk()
    try:
        for case in args.cases:
            # Small preflight covers all 17 transition geometries without timing overhead.
            with closing(source_image((96, 72), case == 'opaque')) as small:
                preflight(small, 128, 72, 6)
            with closing(source_image(tuple(args.size), case == 'opaque')) as source:
                digest = hashlib.sha256(source.tobytes()).digest()
                # Verify the timed geometry too, for both slide and grow.
                for kind in (0, 8):
                    expected = sequence(source, *args.canvas, args.steps, kind, 'native', verify=True)[2:]
                    for method in METHODS[1:]:
                        if sequence(source, *args.canvas, args.steps, kind, method, verify=True)[2:] != expected:
                            raise AssertionError(f'{case} geometry/pixels mismatch: {method}')
                print(f'\n{case}: PASS all 17 small transitions plus full-size slide/grow pixel and geometry equivalence', flush=True)
                for kind, label in ((0, 'slide'), (8, 'grow')):
                    results = {method: [] for method in METHODS}
                    for method in METHODS:
                        sequence(source, *args.canvas, args.steps, kind, method, root=root)
                    for index in range(args.rounds):
                        order = METHODS[index % len(METHODS):] + METHODS[:index % len(METHODS)]
                        for method in order:
                            results[method].append(sequence(source, *args.canvas, args.steps, kind, method, root=root)[:3])
                    baseline = statistics.median(row[0] for row in results['native'])
                    print(f'  {label}:', flush=True)
                    for method in METHODS:
                        rows = results[method]
                        total = statistics.median(row[0] for row in rows)
                        slow = statistics.median(row[1] for row in rows)
                        counts = {row[2] for row in rows}
                        if counts != {results['native'][0][2]}:
                            raise AssertionError('Frame count mismatch')
                        print(f'    {method:10} {total:9.3f} ms/transition {slow:8.3f} ms slowest tick (median) '
                              f'{counts.pop():3} ticks {baseline/total:5.2f}x native', flush=True)
                if hashlib.sha256(source.tobytes()).digest() != digest:
                    raise AssertionError('Source pixels changed')
        print('\nPASS: Pixel hashes, geometry, completion and source ownership verified.', flush=True)
    finally:
        if root is not None:
            root.destroy()


if __name__ == '__main__':
    main()
