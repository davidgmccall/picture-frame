import unittest
from unittest.mock import Mock, PropertyMock, patch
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
