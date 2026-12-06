import unittest
from unittest.mock import Mock
from PIL import Image
from test_support import load_display
from pictureframe import image_processing


class CollageMemoryTests(unittest.TestCase):
    def test_original_retained_for_resize_and_cancel(self):
        m = load_display()
        d = m.Display.__new__(m.Display)
        d.webServerProcess = None
        import threading
        d.varLock = threading.RLock()
        d.currentImages = []
        d.collage = dict(count=2, numImages=4, scale=.5)
        d.canvas = Mock()
        d.canvas.winfo_width.return_value = 100
        d.canvas.winfo_height.return_value = 100
        first = Image.new('RGBA', (400, 200), (12, 34, 56, 78))
        d.addCurrentImage(first)
        d.addCurrentImage(Image.new('RGBA', (200, 400)))
        self.assertIs(d.currentImages[0]['original'], first)
        self.assertEqual(d.getCurrentImageSize(0), first.size)
        self.assertEqual(d.currentImage(0).tobytes(), first.tobytes())
        d.resizeCurrentImage(80, 40, 0)
        self.assertEqual(d.currentResizedImage(0).tobytes(), image_processing.resize_for_display(first, 80, 40).tobytes())
        latest = d.currentImage()
        d.cancelCollage()
        self.assertIs(d.currentImage(), latest)
