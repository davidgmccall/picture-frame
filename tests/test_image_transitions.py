import unittest
from tkinter import TclError
from unittest.mock import Mock, PropertyMock, call, patch
from PIL import Image
from pictureframe import image_transitions as animation


class AnimationTests(unittest.TestCase):
    def test_slide_geometry(self):
        points = [(0,0),(50,0),(100,0),(100,40),(100,80),(50,80),(0,80),(0,40)]
        for kind, (x,y) in enumerate(points):
            with self.subTest(kind=kind):
                self.assertEqual(animation.transition_geometry(kind,100,80,60,40,10), ('center',x,y,(50-x)/10,(40-y)/10,0))

    def test_grow_geometry(self):
        for kind, anchor in enumerate(('center','nw','n','ne','e','se','s','sw','w'),8):
            with self.subTest(kind=kind):
                result = animation.transition_geometry(kind,100,80,60,40,10)
                self.assertEqual(result[0],anchor)
                self.assertEqual(result[3:],(6,4,1))

    def setUp(self):
        self.display = Mock()
        self.display.canvas.winfo_width.return_value = 100
        self.display.canvas.winfo_height.return_value = 80
        self.display.currentResizedImage.return_value = Image.new('RGB',(60,40))
        self.display.transitionId = 0
        self.log = Mock()

    def run_transition(self):
        animation.transition(self.display,steps=10,view_duration=20,log_exception=self.log)

    def test_no_image(self):
        self.display.haveCurrentImage.return_value = False
        self.run_transition()
        self.display.canvas.create_image.assert_not_called()

    @patch('pictureframe.image_transitions.ImageTk.PhotoImage')
    @patch('pictureframe.image_transitions.secrets.randbelow',return_value=8)
    def test_start_grow(self, random, photo):
        self.run_transition()
        self.assertEqual(photo.call_args.args[0].size,(6,4))
        self.assertEqual(self.display.animationDuration,100)
        self.log.assert_not_called()

    def test_slide_completion(self):
        d = self.display
        d.transitionId = 12
        d.transitionSC = 0
        d.transitionSX, d.transitionSY = 5,0
        d.canvas.coords.return_value = (50,40)
        self.run_transition()
        self.assertEqual(d.transitionId,0)
        self.assertEqual(d.idToDelete,12)
        d.canvas.move.assert_called_once_with(12,5,0)

    def test_error_resets_transition(self):
        self.display.transitionId = 12
        self.display.currentResizedImage.side_effect = ValueError('bad image')
        self.run_transition()
        self.assertEqual(self.display.transitionId,0)
        self.log.assert_called_once()
        self.display.canvas.update_idletasks.assert_not_called()

    def test_invalid_geometry(self):
        for kind in (-1, 17):
            with self.assertRaises(ValueError):
                animation.transition_geometry(kind, 100, 80, 60, 40, 10)

    @patch('pictureframe.image_transitions.ImageTk.PhotoImage')
    @patch('pictureframe.image_transitions.secrets.randbelow', return_value=0)
    def test_start_slide(self, random, photo):
        self.run_transition()
        self.assertEqual(photo.call_args.args[0].size, (60, 40))
        self.assertEqual(self.display.transitionSC, 0)

    def test_push_keeps_collage_slots_aligned_with_both_backdrops(self):
        d = self.display
        canvas = d.canvas
        canvas.winfo_width.return_value = 101
        canvas.create_image.return_value = 12
        canvas.create_rectangle.return_value = 11
        first, second = object(), object()
        for kind, direction in ((animation.PUSH_LEFT, 1), (animation.PUSH_RIGHT, -1)):
            with self.subTest(kind=kind):
                canvas.reset_mock()
                canvas.cget.return_value = 'white'
                self.assertTrue(animation.retain_outgoing(d, [
                    {'canvasID': 2, 'canvas': first},
                    {'canvasID': 3, 'canvas': second},
                    {'original': None},
                ]))
                canvas.cget.return_value = 'black'
                with patch.object(animation.secrets, 'randbelow', return_value=kind) as choose, \
                     patch.object(animation.ImageTk, 'PhotoImage') as photo:
                    self.run_transition()
                    choose.assert_called_once_with(19)
                    photo.assert_called_once_with(d.currentResizedImage())
                    canvas.create_image.assert_called_once_with(
                        50.5 + direction * 101, 40, image=photo.return_value,
                        anchor='center', tags=(animation._INCOMING,))
                    self.assertEqual([c.kwargs['fill'] for c in canvas.create_rectangle.call_args_list],
                                     ['white', 'black'])
                    canvas.tag_lower.assert_called_once_with(11)
                    self.assertEqual(canvas.addtag_withtag.call_args_list, [
                        call(animation._OUTGOING, 2), call(animation._OUTGOING, 3)])
                    for _ in range(10):
                        self.run_transition()
                    photo.assert_called_once()
                offsets = canvas.move.call_args_list[::2]
                self.assertEqual(sum(c.args[1] for c in offsets), -direction * 101)
                self.assertEqual(canvas.move.call_args_list[1::2], [
                    call(animation._INCOMING, c.args[1], 0) for c in offsets])
                self.assertEqual((d.transitionId, d.idToDelete), (0, 12))
                animation.clear_outgoing(d)
                canvas.delete.assert_called_once_with(animation._BACKDROP, 2, 3)
                self.assertNotIn('_transition_outgoing', vars(d))
        self.log.assert_not_called()

    def test_push_resize_interrupt_and_canvas_cleanup(self):
        d = self.display
        d.transitionId = 12
        animation.retain_outgoing(d, [{'canvasID': 2, 'canvas': object()}])
        d._transition_push = (101, 80), 10, 101
        self.run_transition()
        self.assertEqual((d.transitionId, d.idToDelete), (0, 12))
        d.canvas.move.assert_not_called()
        d.canvas.delete.side_effect = TclError('canvas destroyed')
        animation.clear_outgoing(d)
        self.assertNotIn('_transition_outgoing', vars(d))
        self.log.assert_not_called()

    def test_crossfade_blends_both_letterboxes_and_preserves_sources(self):
        d = self.display
        canvas = d.canvas
        canvas.cget.side_effect = ['blue', 'green']
        canvas.winfo_rgb.side_effect = [(0, 0, 65535), (0, 65535, 0)]
        canvas.bbox.return_value = (30, 0, 70, 80)
        canvas.create_image.return_value = 12
        with Image.new('RGB', (40, 80), 'red') as portrait, \
             Image.new('RGBA', (100, 40), (255, 255, 255, 128)) as landscape:
            animation.retain_outgoing(d, [
                {'canvasID': 2, 'canvas': object(), 'canvasSource': portrait},
            ])
            d.currentResizedImage.return_value = landscape
            with patch.object(animation.secrets, 'randbelow', return_value=animation.CROSSFADE) as choose, \
                 patch.object(animation.ImageTk, 'PhotoImage') as photo:
                frames = []
                photo.return_value.paste.side_effect = lambda frame: frames.append(
                    (frame.getpixel((0, 0)), frame.getpixel((50, 40))))
                animation.transition(d, steps=2, view_duration=30, log_exception=self.log)
                choose.assert_called_once_with(26)
                self.assertEqual(d.animationDuration, 500)
                start, end, _, _ = d._transition_fade
                self.assertEqual(start.getpixel((0, 0)), (0, 0, 255))
                self.assertEqual(end.getpixel((50, 40)), (128, 255, 128))
                for _ in range(2):
                    animation.transition(d, steps=2, view_duration=30, log_exception=self.log)
                self.assertEqual(frames, [
                    ((0, 127, 127), (191, 127, 64)),
                    ((0, 255, 0), (128, 255, 128)),
                ])
                self.assertEqual((d.transitionId, d.idToDelete), (0, 12))
                self.assertNotIn('_transition_fade', vars(d))
                for image in (start, end):
                    with self.assertRaises(ValueError):
                        image.getpixel((0, 0))
                self.assertEqual(portrait.getpixel((0, 0)), (255, 0, 0))
                self.assertEqual(landscape.getpixel((0, 0)), (255, 255, 255, 128))
        self.log.assert_not_called()

    def test_crossfade_caps_frames_and_releases_scenes_when_resized(self):
        d = self.display
        canvas = d.canvas
        canvas.winfo_rgb.return_value = (0, 0, 0)
        canvas.bbox.return_value = (0, 0, 60, 40)
        canvas.create_image.return_value = 12
        source = d.currentResizedImage()
        animation.retain_outgoing(d, [
            {'canvasID': 2, 'canvas': object(), 'canvasSource': source},
        ])
        with patch.object(animation.secrets, 'randbelow', return_value=animation.CROSSFADE), \
             patch.object(animation.ImageTk, 'PhotoImage') as photo:
            animation.transition(d, steps=200, view_duration=10, log_exception=self.log)
            start, end, _, frames = d._transition_fade
            self.assertEqual((frames, d.animationDuration), (24, 20))
            canvas.winfo_width.return_value = 101
            self.run_transition()
            self.assertEqual((d.transitionId, d.idToDelete), (0, 12))
            photo.return_value.paste.assert_not_called()
            for image in (start, end):
                with self.assertRaises(ValueError):
                    image.getpixel((0, 0))
        self.log.assert_not_called()

    def test_wipe_copies_adjacent_strips_in_both_directions(self):
        d = self.display
        canvas = d.canvas
        canvas.winfo_width.return_value = 101
        canvas.winfo_rgb.return_value = (65535, 0, 0)
        canvas.cget.return_value = 'red'
        canvas.create_image.return_value = 12
        source = d.currentResizedImage()
        for kind, edges in ((animation.WIPE_RIGHT, ((0, 33), (33, 67), (67, 101))),
                            (animation.WIPE_LEFT, ((68, 101), (34, 68), (0, 34)))):
            with self.subTest(kind=kind):
                animation.retain_outgoing(d, [
                    {'canvasID': 2, 'canvas': object(), 'canvasSource': source},
                ])
                with patch.object(animation.secrets, 'randbelow', return_value=kind), \
                     patch.object(animation.ImageTk, 'PhotoImage', return_value='incoming'), \
                     patch.object(animation, 'PhotoImage') as overlay:
                    for _ in range(4):
                        animation.transition(d, steps=3, view_duration=30, log_exception=self.log)
                    overlay.assert_called_once_with(master=canvas, width=101, height=80)
                    photo = overlay.return_value
                    self.assertEqual(photo.tk.call.call_args_list, [
                        call(str(photo), 'copy', 'incoming', '-from', lo, 0, hi, 80, '-to', lo, 0)
                        for lo, hi in edges
                    ])
                self.assertEqual((d.transitionId, d.idToDelete), (0, 12))
                self.assertEqual(d.animationDuration, 333)
                self.assertNotIn('_transition_wipe', vars(d))
                animation.clear_outgoing(d)
        self.log.assert_not_called()

    def test_wipe_resize_interrupts_without_copying_another_strip(self):
        d = self.display
        d.transitionId = 12
        d._transition_wipe = (101, 80), 'incoming', 1, 3, animation.WIPE_RIGHT
        self.run_transition()
        self.assertEqual((d.transitionId, d.idToDelete), (0, 12))
        self.assertNotIn('_transition_wipe', vars(d))
        self.log.assert_not_called()

    @patch('pictureframe.image_transitions.ImageTk.PhotoImage')
    def test_grow_progress_and_completion(self, photo):
        d = self.display
        d.transitionId = 12
        d.transitionSC = 1
        d.transitionSX, d.transitionSY = 6, 4
        d.canvas.coords.return_value = (50, 40)
        d.transitionImage.width.return_value = 20
        d.transitionImage.height.return_value = 20
        self.run_transition()
        self.assertEqual(photo.call_args.args[0].size, (26, 24))
        self.assertEqual(d.transitionId, 12)
        d.transitionImage.width.return_value = 100
        d.transitionImage.height.return_value = 80
        self.run_transition()
        self.assertEqual(d.transitionId, 0)
        self.assertEqual(d.idToDelete, 12)

    def test_slide_in_progress(self):
        d = self.display
        d.transitionId = 12
        d.transitionSC = 0
        d.transitionSX, d.transitionSY = 5, 0
        d.canvas.coords.return_value = (25, 40)
        self.run_transition()
        self.assertEqual(d.transitionId, 12)
        self.log.assert_not_called()

    def test_slide_completion_boundaries(self):
        # Exercise both axes, both directions, stationary axes and canvas exits.
        cases = (
            ((5, 0), (49, 40), False), ((5, 0), (50, 40), True),
            ((-5, 0), (51, 40), False), ((-5, 0), (50, 40), True),
            ((0, 4), (50, 39), False), ((0, 4), (50, 40), True),
            ((0, -4), (50, 41), False), ((0, -4), (50, 40), True),
            ((5, 4), (49, 40), True), ((-5, -4), (50, 41), True),
            ((0, 0), (0, 0), False), ((0, 0), (100, 80), False),
            ((0, 0), (-1, 40), True), ((0, 0), (50, -1), True),
            ((0, 0), (50, 81), True), ((0, 0), (101, 40), True),
        )
        d = self.display
        for increments, coords, finished in cases:
            with self.subTest(increments=increments, coords=coords):
                d.canvas.reset_mock()
                d.transitionId, d.idToDelete, d.transitionSC = 12, 99, 0
                d.transitionSX, d.transitionSY = increments
                d.canvas.coords.return_value = coords
                self.run_transition()
                self.assertEqual(d.transitionId, 0 if finished else 12)
                self.assertEqual(d.idToDelete, 12 if finished else 99)
                d.canvas.move.assert_called_once_with(12, *increments)
                d.canvas.update_idletasks.assert_called_once_with()
        self.log.assert_not_called()

    def test_growth_uses_previous_size_for_completion(self):
        d = self.display
        d.transitionId, d.idToDelete, d.transitionSC = 12, 99, 1
        d.transitionSX, d.transitionSY = 6, 4
        d.transitionImage.width.return_value = 94
        d.transitionImage.height.return_value = 76
        previous = d.transitionImage
        with patch.object(animation.ImageTk, 'PhotoImage') as photo:
            self.run_transition()
            self.assertEqual(photo.call_args.args[0].size, (100, 80))
            self.assertIs(d.transitionImage, photo.return_value)
            self.assertEqual(d.transitionId, 12)
            self.assertEqual(d.idToDelete, 99)
            previous.width.assert_called_once_with()
            previous.height.assert_called_once_with()
            d.transitionImage.width.return_value = 100
            d.transitionImage.height.return_value = 80
            self.run_transition()
            self.assertEqual(photo.call_args.args[0].size, (106, 84))
            self.assertEqual(d.transitionId, 0)
            self.assertEqual(d.idToDelete, 12)
        self.log.assert_not_called()

    def test_resize_cleanup_on_photo_failure(self):
        source = self.display.currentResizedImage.return_value
        with patch.object(animation.ImageTk, 'PhotoImage', side_effect=ValueError('Tk')) as photo:
            with self.assertRaises(ValueError):
                animation._photo(source, (6, 4))
            with self.assertRaises(ValueError):
                photo.call_args.args[0].getpixel((0, 0))
        self.assertEqual(source.getpixel((0, 0)), (0, 0, 0))

    def test_native_size_photo_avoids_resize(self):
        source = self.display.currentResizedImage.return_value
        with patch.object(source, 'resize', wraps=source.resize) as resize, patch.object(animation.ImageTk, 'PhotoImage') as photo:
            self.assertIs(animation._photo(source, source.size), photo.return_value)
            resize.assert_not_called()
            photo.assert_called_once_with(source)
        self.assertEqual(source.getpixel((0, 0)), (0, 0, 0))

    @patch('pictureframe.image_transitions.ImageTk.PhotoImage')
    @patch('pictureframe.image_transitions.secrets.randbelow', return_value=8)
    def test_start_grow_subpixel_dimensions(self, random, photo):
        source = self.display.currentResizedImage.return_value
        animation.transition(self.display, steps=100, view_duration=20,
                             log_exception=self.log)
        photo.assert_called_once_with(source)
        self.log.assert_not_called()

    def test_canvas_access_failure_preserves_original_error(self):
        error = RuntimeError("canvas unavailable")
        self.display.transitionId = 12
        with patch.object(type(self.display), "canvas", new_callable=PropertyMock,
                          create=True, side_effect=error):
            self.run_transition()
        self.assertEqual(self.display.idToDelete, 12)
        self.assertEqual(self.display.transitionId, 0)
        self.log.assert_called_once_with(error)

    def test_idle_update_failure_resets_transition(self):
        d = self.display
        d.transitionId = 12
        d.transitionSC = 0
        d.transitionSX, d.transitionSY = 5, 0
        d.canvas.coords.return_value = (25, 40)
        error = RuntimeError("canvas destroyed")
        d.canvas.update_idletasks.side_effect = error
        self.run_transition()
        self.assertEqual(d.idToDelete, 12)
        self.assertEqual(d.transitionId, 0)
        self.log.assert_called_once_with(error)

    def test_photo_pixels_and_source_ownership(self):
        # Capture pixels at the Tk boundary while the temporary is still open.
        with Image.new('RGBA', (12, 8)) as source:
            source.putdata([(x * 20, y * 30, 100, (x + y) * 12)
                            for y in range(8) for x in range(12)])
            original = source.tobytes()
            for size in ((6, 4), (24, 16), source.size):
                with self.subTest(size=size):
                    with source.resize(size, Image.Resampling.BILINEAR) as expected:
                        def capture(image):
                            return image.mode, image.size, image.tobytes()
                        with patch.object(animation.ImageTk, 'PhotoImage', side_effect=capture) as photo:
                            self.assertEqual(animation._photo(source, size),
                                             (expected.mode, size, expected.tobytes()))
                            temporary = photo.call_args.args[0]
                        if size != source.size:
                            with self.assertRaises(ValueError):
                                temporary.getpixel((0, 0))
                        else:
                            self.assertIs(temporary, source)
                    self.assertEqual(source.tobytes(), original)

    def test_prepared_opaque_source_reused_and_closed_on_completion(self):
        d = self.display
        source = Image.new('RGBA', (60, 40), (70, 90, 10, 255))
        self.addCleanup(source.close)
        d.currentResizedImage.return_value = source
        with patch.object(animation.secrets, 'randbelow', return_value=8), \
             patch.object(animation.ImageTk, 'PhotoImage'), \
             patch.object(source, 'getchannel', wraps=source.getchannel) as channel:
            self.run_transition()
            prepared = d._transition_prepared[2]
            self.assertEqual(prepared.mode, 'RGB')
            d.transitionId = 12
            d.transitionImage.width.return_value = 20
            d.transitionImage.height.return_value = 20
            self.run_transition()
            self.assertIs(d._transition_prepared[2], prepared)
            channel.assert_called_once_with('A')
            d.transitionImage.width.return_value = 100
            self.run_transition()
            self.assertEqual(d.transitionId, 0)
            self.assertNotIn('_transition_prepared', vars(d))
            with self.assertRaises(ValueError):
                prepared.getpixel((0, 0))
        self.log.assert_not_called()
        self.assertEqual(source.getpixel((0, 0)), (70, 90, 10, 255))

    def test_prepared_rechecks_source_identity_and_canvas_size(self):
        d = self.display
        with Image.new('RGBA', (60, 40), (10, 20, 30, 255)) as source, \
             Image.new('RGBA', (60, 40), (10, 20, 30, 254)) as mixed:
            first = animation._prepared_source(d, source, (100, 80))
            second = animation._prepared_source(d, source, (101, 80))
            self.assertIsNot(first, second)
            with self.assertRaises(ValueError):
                first.getpixel((0, 0))
            with patch.object(mixed, 'getchannel', wraps=mixed.getchannel) as channel:
                self.assertIsNone(animation._prepared_source(d, mixed, (101, 80)))
                self.assertIsNone(animation._prepared_source(d, mixed, (101, 80)))
                channel.assert_called_once_with('A')
            with self.assertRaises(ValueError):
                second.getpixel((0, 0))
            animation.clear_prepared(d)
            animation.clear_prepared(d)
            self.assertEqual(source.getpixel((0, 0)), (10, 20, 30, 255))
            self.assertEqual(mixed.getpixel((0, 0)), (10, 20, 30, 254))

    def test_prepared_photo_pixels_and_temporary_ownership(self):
        with Image.new('RGBA', (60, 40), (10, 20, 30, 255)) as source:
            source.putpixel((10, 10), (200, 120, 60, 255))
            prepared = animation._prepared_source(self.display, source, (100, 80))
            try:
                for size in ((6, 4), (30, 20), (90, 60), source.size):
                    with self.subTest(size=size), source.resize(size, Image.Resampling.BILINEAR) as expected:
                        with patch.object(animation.ImageTk, 'PhotoImage', side_effect=lambda im: im.tobytes()) as photo:
                            self.assertEqual(animation._photo(source, size, prepared), expected.tobytes())
                            temporary = photo.call_args.args[0]
                        if size != source.size:
                            with self.assertRaises(ValueError):
                                temporary.getpixel((0, 0))
                        else:
                            self.assertIs(temporary, source)
                with patch.object(animation.ImageTk, 'PhotoImage', side_effect=ValueError('Tk')) as photo:
                    with self.assertRaisesRegex(ValueError, 'Tk'):
                        animation._photo(source, (30, 20), prepared)
                    with self.assertRaises(ValueError):
                        photo.call_args.args[0].getpixel((0, 0))
                self.assertEqual(prepared.getpixel((0, 0)), (10, 20, 30))
            finally:
                animation.clear_prepared(self.display)

    def test_prepared_cleanup_on_missing_source_and_transition_error(self):
        d = self.display
        with Image.new('RGBA', (60, 40), (10, 20, 30, 255)) as source:
            d.currentResizedImage.return_value = source
            first = animation._prepared_source(d, source, (100, 80))
            d.haveCurrentImage.return_value = False
            self.run_transition()
            self.assertNotIn('_transition_prepared', vars(d))
            with self.assertRaises(ValueError):
                first.getpixel((0, 0))
            d.haveCurrentImage.return_value = True
            d.transitionId = 12
            d.transitionSC = 1
            d.transitionSX = d.transitionSY = 10
            d.transitionImage.width.return_value = 20
            d.transitionImage.height.return_value = 20
            second = animation._prepared_source(d, source, (100, 80))
            error = RuntimeError('Tk unavailable')
            with patch.object(animation.ImageTk, 'PhotoImage', side_effect=error):
                self.run_transition()
            self.assertNotIn('_transition_prepared', vars(d))
            with self.assertRaises(ValueError):
                second.getpixel((0, 0))
            self.assertEqual(d.idToDelete, 12)
            self.assertEqual(d.transitionId, 0)
            self.log.assert_called_once_with(error)
            self.assertEqual(source.getpixel((0, 0)), (10, 20, 30, 255))

    def test_slide_does_not_prepare_opaque_source(self):
        with Image.new('RGBA', (60, 40), (1, 2, 3, 255)) as source:
            self.display.currentResizedImage.return_value = source
            with patch.object(source, 'getchannel', wraps=source.getchannel) as channel, \
                 patch.object(animation.secrets, 'randbelow', return_value=0), \
                 patch.object(animation.ImageTk, 'PhotoImage'):
                self.run_transition()
            channel.assert_not_called()
            self.assertNotIn('_transition_prepared', vars(self.display))
            self.log.assert_not_called()

    def test_display_lifecycle_invalidates_prepared_source(self):
        from test_support import make_display
        m, d = make_display()
        d.canvas = Mock()
        d.canvas.winfo_width.return_value = 100
        d.canvas.winfo_height.return_value = 80
        d.collage = m.NO_COLLAGE.copy()

        d.getBrightness = Mock()
        d.getCurrentImageText = Mock(return_value='photo')
        d.imageNameFrame = Mock()
        d.animationMenu = None
        d.animate = True
        with Image.new('RGBA', (60, 40), (1, 2, 3, 255)) as source, \
             Image.new('RGBA', (60, 40), (4, 5, 6, 255)) as replacement:
            for label, action in (
                ('resize', lambda: d.resizeCurrentImage(30, 20)),
                ('add', lambda: d.addCurrentImage(replacement)),
                ('replace', lambda: d.replaceCurrentImage(replacement)),
                ('collage cancel', d.cancelCollage),
                ('disable', lambda: d.setAnimation(False)),
            ):
                with self.subTest(action=label):
                    d.currentImages = [{'original': source, 'resized': source}]
                    prepared = animation._prepared_source(d, source, (100, 80))
                    action()
                    self.assertNotIn('_transition_prepared', vars(d))
                    with self.assertRaises(ValueError):
                        prepared.getpixel((0, 0))
                    self.assertEqual(source.getpixel((0, 0)), (1, 2, 3, 255))
            # A paint that fails before drawing must still drop the prepared copy.
            d.animate = False
            prepared = animation._prepared_source(d, source, (100, 80))
            d.canvas.winfo_width.side_effect = RuntimeError('canvas unavailable')
            with self.assertRaisesRegex(RuntimeError, 'canvas unavailable'):
                d.paint()
            self.assertNotIn('_transition_prepared', vars(d))
            with self.assertRaises(ValueError):
                prepared.getpixel((0, 0))
