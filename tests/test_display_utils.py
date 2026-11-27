import unittest
from pictureframe.display_utils import sizeof_fmt, imageHash, toAmPm

class FormattingTests(unittest.TestCase):
    def test_sizes(self):
        for value, expected in [(0, '0.0B'), (1024, '1.0KiB'), (-1024, '-1.0KiB'), (1024**8, '1.0YiB')]:
            with self.subTest(value=value):
                self.assertEqual(sizeof_fmt(value), expected)
        self.assertEqual(sizeof_fmt(1024, 'X'), '1.0KiX')

    def test_hash(self):
        self.assertEqual(imageHash(None), "(0, 0, 0, 0, 0, '')")
        self.assertEqual(imageHash(dict(year=2026, month=11, day=25, id=7, rotation=90, path='a.jpg')), "(2026, 11, 25, 7, 90, 'a.jpg')")

    def test_hours(self):
        for hour, expected in [(-1,'12am'), (0,'12am'), (1,'1am'), (11,'11am'), (12,'12pm'), (13,'1pm'), (23,'11pm'), (24,'12am')]:
            with self.subTest(hour=hour):
                self.assertEqual(toAmPm(hour), expected)
