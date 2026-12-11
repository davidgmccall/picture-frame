"""Photo date badges use their own displayed photo's brightness."""
import unittest
from unittest.mock import Mock
from tkinter import CENTER, NE
from PIL import Image
from pictureframe import display_presentation as presentation


class DateBadgeBrightnessTests(unittest.TestCase):
    def badge(self, factor, pixel, anchor=CENTER):
        canvas = Mock()
        canvas.winfo_width.return_value = 300
        canvas.winfo_height.return_value = 200
        canvas.coords.return_value = [150, 100] if anchor == CENTER else [300, 0]
        canvas.create_text.side_effect = (4, 5, 6, 7)
        canvas.bbox.side_effect = lambda item: (50, 30, 250, 170) if item == 3 else (100, 125, 200, 145)
        image = Image.new('RGB', (200, 140), (pixel,) * 3)
        self.addCleanup(image.close)
        info = dict(canvasID=3, canvasAnchor=anchor, resized=image, displayBrightness=factor)
        return canvas, info

    def test_day_evening_and_night_colors_on_dark_photos(self):
        for factor, expected in ((1, ('#fafafa', '#161616')),
                                 (0.5, ('#7d7d7d', '#0b0b0b')),
                                 (0.2, ('#323232', '#040404')),
                                 (0, ('#000000', '#000000'))):
            with self.subTest(factor=factor):
                canvas, info = self.badge(factor, 0)
                presentation.place_photo_date_badge(canvas, info, '2024/02/29')
                self.assertEqual(info['dateColors'], expected)
                canvas.itemconfigure.assert_any_call(5, fill=expected[0])
                canvas.itemconfigure.assert_any_call(4, fill=expected[1])

    def test_bright_photo_keeps_dark_text_at_night(self):
        canvas, info = self.badge(0.2, 51)
        presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        self.assertEqual(info['dateColors'], ('#040404', '#323232'))

    def test_collage_slots_have_independent_brightness(self):
        for factor, expected in ((0.5, '#7d7d7d'), (0.2, '#323232')):
            with self.subTest(factor=factor):
                canvas, info = self.badge(factor, 0, NE)
                presentation.place_photo_date_badge(canvas, info, '2024/02/29')
                self.assertEqual(info['dateColors'][0], expected)

    def test_recreated_badge_reapplies_dimmed_colors(self):
        canvas, info = self.badge(0.2, 0)
        presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        presentation.remove_photo_date_badge(canvas, info)
        self.assertNotIn('dateColors', info)
        presentation.place_photo_date_badge(canvas, info, '2024/02/29')
        canvas.itemconfigure.assert_any_call(7, fill='#323232')
        canvas.itemconfigure.assert_any_call(6, fill='#040404')

    def test_unspecified_or_above_day_brightness_keeps_standard_colors(self):
        for factor in (None, 1.5):
            with self.subTest(factor=factor):
                canvas, info = self.badge(factor, 0)
                presentation.place_photo_date_badge(canvas, info, '2024/02/29')
                self.assertEqual(info['dateColors'], ('#fafafa', '#161616'))
