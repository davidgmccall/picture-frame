"""Geometry, lifecycle and optional real-Tk coverage for scene wipes."""
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageTk
from pictureframe import image_transitions as animation


NEW_KINDS = (animation.WIPE_DOWN, animation.WIPE_UP,
             animation.WIPE_CENTER_OUT, animation.WIPE_EDGES_IN)


class WipeGeometryTests(unittest.TestCase):
    def test_every_pixel_revealed_exactly_once(self):
        for kind in animation._WIPE_KINDS:
            for width, height in ((1, 1), (1, 9), (9, 1), (7, 10), (10, 7), (13, 11)):
                for steps in (1, 2, 3, 60):
                    with self.subTest(kind=kind, size=(width, height), steps=steps):
                        extent = height if kind in (animation.WIPE_UP, animation.WIPE_DOWN) else width
                        if kind in (animation.WIPE_CENTER_OUT, animation.WIPE_EDGES_IN):
                            extent = (extent + 1) // 2
                        frames = min(steps, extent)
                        seen = set()
                        for frame in range(1, frames + 1):
                            regions = list(animation._wipe_regions(kind, (width, height), frame, frames))
                            self.assertTrue(regions)
                            for left, top, right, bottom in regions:
                                self.assertTrue(0 <= left < right <= width)
                                self.assertTrue(0 <= top < bottom <= height)
                                pixels = {(x, y) for x in range(left, right)
                                          for y in range(top, bottom)}
                                self.assertFalse(seen & pixels)
                                seen.update(pixels)
                        self.assertEqual(len(seen), width * height)

    def test_reveal_directions_at_halfway(self):
        expected = {
            animation.WIPE_DOWN: [(0, 0, 10, 4)],
            animation.WIPE_UP: [(0, 4, 10, 8)],
            animation.WIPE_CENTER_OUT: [(3, 0, 5, 8), (5, 0, 7, 8)],
            animation.WIPE_EDGES_IN: [(0, 0, 2, 8), (8, 0, 10, 8)],
        }
        for kind, regions in expected.items():
            with self.subTest(kind=kind):
                self.assertEqual(list(animation._wipe_regions(kind, (10, 8), 1, 2)), regions)


class WipeLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.d = Mock()
        self.d.transitionId = 0
        self.d.canvas.winfo_width.return_value = 101
        self.d.canvas.winfo_height.return_value = 7
        self.d.canvas.winfo_rgb.return_value = (0, 0, 0)
        self.d.canvas.cget.return_value = 'black'
        self.d.canvas.create_image.return_value = 12
        self.log = Mock()
        self.source = Image.new('RGBA', (7, 5), (255, 0, 0, 128))
        self.addCleanup(self.source.close)
        self.d.currentResizedImage.return_value = self.source
        animation.retain_outgoing(self.d, [
            {'canvasID': 2, 'canvas': object(), 'canvasSource': self.source}])

    def tick(self):
        animation.transition(self.d, steps=100, view_duration=50, log_exception=self.log)

    def test_new_wipes_start_finish_and_cap_frames(self):
        for kind in NEW_KINDS:
            with self.subTest(kind=kind), \
                 patch.object(animation.secrets, 'randbelow', return_value=kind), \
                 patch.object(animation.ImageTk, 'PhotoImage', return_value='incoming') as incoming, \
                 patch.object(animation, 'PhotoImage') as overlay:
                animation.retain_outgoing(self.d, [
                    {'canvasID': 2, 'canvas': object(), 'canvasSource': self.source}])
                self.tick()
                frames = 7 if kind in (animation.WIPE_DOWN, animation.WIPE_UP) else 51
                self.assertEqual(self.d._transition_wipe[3:], (frames, kind))
                self.assertEqual(self.d.animationDuration, 1000 // frames)
                for _ in range(frames):
                    self.tick()
                incoming.assert_called_once()
                overlay.assert_called_once()
                self.assertEqual((self.d.transitionId, self.d.idToDelete), (0, 12))
                self.assertNotIn('_transition_wipe', vars(self.d))
                animation.clear_outgoing(self.d)
                self.assertNotIn('_transition_outgoing', vars(self.d))
        self.log.assert_not_called()
        self.assertEqual(self.source.getpixel((0, 0)), (255, 0, 0, 128))

    def test_resize_cancel_and_copy_error(self):
        for action in ('resize', 'cancel', 'error'):
            with self.subTest(action=action), \
                 patch.object(animation.secrets, 'randbelow', return_value=animation.WIPE_CENTER_OUT), \
                 patch.object(animation.ImageTk, 'PhotoImage'), \
                 patch.object(animation, 'PhotoImage') as overlay:
                self.log.reset_mock()
                animation.retain_outgoing(self.d, [
                    {'canvasID': 2, 'canvas': object(), 'canvasSource': self.source}])
                self.tick()
                if action == 'resize':
                    self.d.canvas.winfo_width.return_value = 102
                    self.tick()
                    self.d.canvas.winfo_width.return_value = 101
                    overlay.return_value.tk.call.assert_not_called()
                elif action == 'cancel':
                    animation.cancel_scene_transition(self.d)
                    overlay.return_value.tk.call.assert_not_called()
                else:
                    error = RuntimeError('copy failed')
                    overlay.return_value.tk.call.side_effect = error
                    self.tick()
                    self.log.assert_called_once_with(error)
                self.assertEqual((self.d.transitionId, self.d.idToDelete), (0, 12))
                self.assertNotIn('_transition_wipe', vars(self.d))
                animation.clear_outgoing(self.d)


class WipeTkTests(unittest.TestCase):
    def test_real_tk_overlay_pixels_and_transparency(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f'Tk display unavailable: {exc}')
        root.withdraw()  # No visible window during verification.
        self.addCleanup(root.destroy)
        canvas = tk.Canvas(root, bg='blue')
        size = (11, 9)
        with Image.new('RGB', (5, 3), 'red') as source:
            for kind in NEW_KINDS:
                with self.subTest(kind=kind):
                    d = Mock()
                    d.canvas = canvas
                    d.transitionId = 0
                    outgoing = ImageTk.PhotoImage(source, master=canvas)
                    old_id = canvas.create_image(5, 4, image=outgoing)
                    animation.retain_outgoing(d, [
                        {'canvasID': old_id, 'canvas': outgoing, 'canvasSource': source}])
                    animation._start_wipe(d, canvas, source, size, 3, 20, kind)
                    target = d.transitionImage
                    self.assertTrue(target.transparency_get(0, 0))
                    seen = set()
                    for frame in range(1, 4):
                        animation._wipe_transition(d, size)
                        for left, top, right, bottom in animation._wipe_regions(kind, size, frame, 3):
                            seen.update((x, y) for x in range(left, right) for y in range(top, bottom))
                        for y in range(size[1]):
                            for x in range(size[0]):
                                self.assertEqual(target.transparency_get(x, y), (x, y) not in seen)
                    with animation._incoming_scene(canvas, size, source) as expected:
                        for y in range(size[1]):
                            for x in range(size[0]):
                                self.assertEqual(target.get(x, y), expected.getpixel((x, y)))
                    self.assertEqual(d.transitionId, 0)
                    animation.clear_outgoing(d)
                    canvas.delete(d.idToDelete)
                    self.assertFalse(canvas.find_all())
