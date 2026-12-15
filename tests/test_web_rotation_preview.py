"""Regression: the preview refresh key must distinguish EXIF from manual rotation."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from PIL import Image
from pictureframe.display_utils import imageHash


class WebRotationPreviewTests(unittest.TestCase):
    def test_three_orientation_states_and_legacy_rows(self):
        row = dict(year=2026, month=1, day=1, id=7, rotation=0, path="a, b's.png")
        legacy = imageHash(row)
        auto = imageHash(dict(row, rotation_mirror=None))
        normal = imageHash(dict(row, rotation_mirror=0))
        mirrored = imageHash(dict(row, rotation_mirror=1))
        self.assertEqual(legacy, auto)
        self.assertEqual(normal, auto + ';manual=0')
        self.assertEqual(mirrored, auto + ';manual=1')
        self.assertEqual(imageHash(dict(row, rotation_mirror=False)), normal)
        self.assertEqual(imageHash(dict(row, rotation_mirror=True)), mirrored)
        self.assertNotEqual(imageHash(dict(row, rotation=90, rotation_mirror=0)), normal)
        self.assertEqual(imageHash(None), "(0, 0, 0, 0, 0, '')")

    def test_real_sqlite_rows(self):
        with sqlite3.connect(':memory:') as db:
            db.row_factory = sqlite3.Row
            def row(mirror):
                return db.execute('SELECT 2026 year, 1 month, 1 day, 7 id, 0 rotation, ? path, ? rotation_mirror', ('photo.png', mirror)).fetchone()
            self.assertEqual(len({imageHash(row(m)) for m in (None, 0, 1)}), 3)

    def test_exif_rotation_republishes_preview_and_changes_key(self):
        from test_support import make_display
        for tag, expected_mirror in ((6, 0), (7, 1)):
            for brightness in (1, 0.5):
                with self.subTest(tag=tag, brightness=brightness), tempfile.TemporaryDirectory() as directory:
                    m, d = make_display()
                    m.LOCAL_DIR = directory
                    m.WEB_DIR = directory + '/'
                    m.FRAME_DB = str(Path(directory) / 'pictures.db')
                    Path(m.FRAME_DB).touch()
                    m.IMPORT_DIR = None
                    m.START_WEBSERVER = True
                    m.THUMBNAIL = m.COLOR_BACKGROUND = False
                    d.setAnimation = Mock()
                    d.cancelCollage = Mock()
                    d.canvas = Mock()
                    d.canvas.winfo_width.return_value = d.canvas.winfo_height.return_value = 100
                    d.currentImages = []
                    d.showingThisDay = False
                    d.collage = m.NO_COLLAGE.copy()
                    d.currentImageData = dict(id=7, year=2026, month=1, day=1, path='photo.png', rotation=0, rotation_mirror=None, show=True)
                    d.getBrightness = Mock(return_value=brightness)
                    d.addShowingDayYear = Mock()
                    d.lastSaved = None
                    d.showCurrentImage = d.openImage
                    m.picturesDB5 = Mock()
                    m.picturesDB5.metadata_sync_settings.return_value = None
                    m.picturesDB5.update_manual_rotation.side_effect = lambda _db, _id, angle, mirror: dict(d.currentImageData, rotation=angle, rotation_mirror=int(mirror))
                    photo = Path(directory) / 'photo.png'
                    preview = Path(directory) / 'cur.png'
                    with Image.new('RGB', (40, 20), 'black') as source:
                        source.putpixel((0, 0), (255, 0, 0))
                        source.getexif()[274] = tag
                        source.save(photo, exif=source.getexif())
                    original = photo.read_bytes()
                    with patch.object(m.Display, 'writeToWebServer') as web:
                        self.assertTrue(d.openImage())
                        first = d.getLastSavedHash()
                        with Image.open(preview) as prior, prior.rotate(90, expand=True) as expected:
                            web.reset_mock()
                            d.rotate90()
                            self.assertEqual(d.currentImageData['rotation'], 0)
                            self.assertEqual(d.currentImageData['rotation_mirror'], expected_mirror)
                            second = d.getLastSavedHash()
                            self.assertNotEqual(first, second)
                            web.assert_any_call(f's:imageHash={second}\n')
                            with Image.open(preview) as actual:
                                self.assertEqual(actual.size, expected.size)
                                self.assertEqual(actual.tobytes(), expected.tobytes())
                        self.assertEqual(photo.read_bytes(), original)
                        self.assertTrue(d.openImage())
                        self.assertEqual(d.getLastSavedHash(), second)
