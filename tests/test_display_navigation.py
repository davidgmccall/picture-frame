"""Image loading and navigation through the real display methods."""
from pictureframe.collage_state import FOUR_COLLAGE
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from PIL import Image
from test_support import make_display, temporary_root


class DisplayNavigationTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        m, d = self.m, self.d

        d.setAnimation = Mock()
        d.cancelCollage = Mock()
        d.canvas = Mock()
        d.canvas.winfo_width.return_value = 100
        d.canvas.winfo_height.return_value = 100
        d.currentImages = []
        d.showingThisDay = False
        d.collage = m.NO_COLLAGE.copy()
        d.currentImageData = dict(id=1, path='photo.png', rotation=90, show=True)
        d.getBrightness = Mock(return_value=1)
        d.addShowingDayYear = Mock()
        d.lastSaved = None
        m.picturesDB5 = Mock()
        m.picturesDB5.metadata_sync_settings.return_value = None
        m.FRAME_DB = str(temporary_root(self) / "pictures.db")
        Path(m.FRAME_DB).touch()

    def test_text_review_skips_unavailable_first_photo(self):
        m, d = self.m, self.d
        missing = {"id": 2, "path": "missing.png"}
        remaining = {"id": 3, "path": "remaining.png"}
        m.picturesDB5.is_in_text_review.return_value = True
        m.picturesDB5.home.return_value = missing
        m.picturesDB5.next.return_value = remaining
        d.showCurrentImage = Mock(side_effect=[False, True])
        d.home()
        m.picturesDB5.next.assert_called_once_with(m.FRAME_DB, missing)
        self.assertEqual(d.currentImageData, remaining)

    def test_open_image_and_web_export(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = False
            m.COLOR_BACKGROUND = True
            Image.new('RGB', (40, 20), 'red').save(Path(directory)/'photo.png')
            (Path(directory)/'cur.png').touch()
            with patch.object(m.Display, 'writeToWebServer') as web:
                self.assertTrue(d.openImage())
                self.assertEqual(d.currentImage().size, (20, 40))
                self.assertTrue((Path(directory)/'cur.png').exists())
                d.canvas.configure.assert_called_with(bg='#ff0000')
                web.reset_mock()
                self.assertTrue(d.openImage())
                self.assertFalse(any('imageWidth' in c.args[0] for c in web.call_args_list))
            d.currentImageData['path'] = 'missing.png'
            self.assertFalse(d.openImage())
            m.logger.warning.assert_called_with("Image unavailable: %s", str(Path(directory)/"missing.png"))
            d.currentImageData = None
            self.assertFalse(d.openImage())

    def test_exif_zero_rotation_and_manual_override_match_display_and_web(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory, Image.new('RGBA', (40, 20), 'black') as source:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            source.putpixel((0, 0), (255, 0, 0, 255))
            filename = Path(directory) / 'photo.png'
            for tag, rotation, transform in (
                (6, 0, Image.Transpose.ROTATE_270),
                (7, 0, Image.Transpose.TRANSVERSE),
                (6, 90, Image.Transpose.ROTATE_90),
            ):
                with self.subTest(tag=tag, rotation=rotation):
                    source.getexif()[274] = tag
                    source.save(filename, exif=source.getexif())
                    original_bytes = filename.read_bytes()
                    d.lastSaved = None
                    d.currentImageData['rotation'] = rotation
                    d.getBrightness.return_value = 0.5
                    self.assertTrue(d.openImage())
                    self.assertEqual(d.currentImages[-1]["exifOrientation"], 1 if rotation else tag)
                    self.assertEqual(d.currentImages[-1]["displayBrightness"], 0.5)
                    with source.transpose(transform) as expected, Image.open(Path(directory) / 'cur.png') as web:
                        self.assertEqual(web.size, expected.size)
                        self.assertEqual(web.convert('RGBA').tobytes(), expected.tobytes())
                        self.assertEqual(d.currentImage().size, expected.size)
                        marked = next((x, y) for y in range(expected.height) for x in range(expected.width)
                                      if expected.getpixel((x, y))[0])
                        self.assertEqual(d.currentImage().getpixel(marked), (127, 0, 0, 255))
                    self.assertEqual(filename.read_bytes(), original_bytes)

    def test_web_brightness_independent_of_display(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.COLOR_BACKGROUND = False
            path = Path(directory) / 'photo.png'
            published = Path(directory) / 'cur.png'
            with Image.new('RGBA', (800, 400), (200, 120, 60, 255)) as source:
                source.paste((10, 80, 160, 90), (0, 0, 100, 100))
                source.save(path)
                for thumbnail in (False, True):
                    m.THUMBNAIL = thumbnail
                    for factor in (1, 0.5, 0, 1.5):
                        with self.subTest(thumbnail=thumbnail, factor=factor):
                            d.lastSaved = None
                            d.getBrightness.reset_mock()
                            d.getBrightness.return_value = factor
                            with source.rotate(90, expand=True) as neutral:
                                expected = Path(directory) / 'expected.png'
                                m.image_processing.save_web_picture(neutral, expected, thumbnail)
                            with patch.object(m.image_processing, '_open_decoded', wraps=m.image_processing._open_decoded) as load:
                                self.assertTrue(d.openImage())
                                self.assertEqual(load.call_count, 1)
                            d.getBrightness.assert_called_once_with()
                            with Image.open(published) as actual, Image.open(expected) as reference:
                                self.assertEqual(actual.size, reference.size)
                                self.assertEqual(actual.tobytes(), reference.tobytes())
                            self.assertEqual(d.currentImage().getpixel((200, 400)),
                                             (int(200 * factor), int(120 * factor), int(60 * factor), 255) if factor <= 1 else (255, 180, 90, 255))
            # A change in display brightness must not regenerate an unchanged web image.
            with patch.object(m.image_processing, 'save_web_picture') as save:
                d.getBrightness.return_value = 0.25
                self.assertTrue(d.openImage())
                save.assert_not_called()

    def test_single_decode_ownership_and_publication_order(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            d.getBrightness.return_value = 0.3
            d.currentImageData.update(year=2026, month=1, day=1)
            with Image.new('RGBA', (40, 20), (200, 120, 60, 90)) as source:
                source.save(Path(directory) / 'photo.png')
            decode = m.image_processing._open_decoded
            prepare = m.image_processing.prepare_picture
            save = m.image_processing.save_web_picture
            for enabled, unchanged in ((False, False), (True, True), (True, False)):
                with self.subTest(enabled=enabled, unchanged=unchanged):
                    m.START_WEBSERVER = enabled
                    d.lastSaved = d.currentImageData if unchanged else None
                    expected = 2 if enabled and not unchanged else 1
                    raw = []
                    def capture(filename, raw=raw):
                        raw.append(decode(filename))
                        return raw[-1]
                    def publish(image, filename, thumbnail, raw=raw):
                        self.assertEqual(len(d.currentImages), 1)
                        self.assertEqual(d.currentImage().getpixel((0, 0)), (60, 36, 18, 90))
                        with self.assertRaises(ValueError) as caught:
                            raw[0].getpixel((0, 0))
                        caught.exception.__traceback__ = None
                        self.assertEqual(image.getpixel((0, 0)), (200, 120, 60, 90))
                        return save(image, filename, thumbnail)
                    with patch.object(m.image_processing, '_open_decoded', side_effect=capture) as load, \
                         patch.object(m.image_processing, 'prepare_picture', wraps=prepare) as derive, \
                         patch.object(m.image_processing, 'save_web_picture', side_effect=publish) as export:
                        self.assertTrue(d.openImage())
                        load.assert_called_once()
                        self.assertEqual(derive.call_count, expected)
                        self.assertEqual(export.call_count, expected - 1)
                        m.logException.assert_not_called()
                    with self.assertRaises(ValueError) as caught:
                        raw[0].getpixel((0, 0))
                    caught.exception.__traceback__ = None

    def test_neutral_web_export_borrows_display_image(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            d.currentImageData.update(rotation=0, year=2026, month=1, day=1)
            with Image.new('RGB', (40, 20), 'red') as source:
                source.save(Path(directory) / 'photo.png')
            raw = []
            decode = m.image_processing._open_decoded
            resize = d.setImage
            save = m.image_processing.save_web_picture

            def capture(filename):
                raw.append(decode(filename))
                return raw[-1]

            def resize_after_release(*args, **kwargs):
                with self.assertRaises(ValueError) as caught:
                    raw[0].getpixel((0, 0))
                caught.exception.__traceback__ = None
                return resize(*args, **kwargs)

            def publish(image, filename, thumbnail):
                self.assertIs(image, d.currentImages[-1]['original'])
                self.assertIsNone(d.lastSaved)
                return save(image, filename, thumbnail)

            with patch.object(m.image_processing, '_open_decoded', side_effect=capture) as load, \
                 patch.object(d, 'setImage', side_effect=resize_after_release) as fit, \
                 patch.object(m.image_processing, 'save_web_picture', side_effect=publish) as export:
                self.assertTrue(d.openImage())
                load.assert_called_once()
                fit.assert_called_once()
                export.assert_called_once()
            m.logException.assert_not_called()
            d.getBrightness.assert_called_once_with()
            self.assertIs(d.lastSaved, d.currentImageData)
            self.assertEqual(d.currentImages[-1]['original'].getpixel((0, 0)), (255, 0, 0, 255))
            with Image.open(Path(directory) / 'cur.png') as actual:
                self.assertEqual(actual.getpixel((0, 0)), (255, 0, 0, 255))

    def test_dimmed_web_image_released_before_publication(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            d.currentImageData.update(rotation=0, year=2026, month=1, day=1)
            d.getBrightness.return_value = 0.5
            with Image.new('RGB', (40, 20), 'red') as source:
                source.save(Path(directory) / 'photo.png')
            web_images = []
            save = m.image_processing.save_web_picture
            replace = m.os.replace

            def encode(image, filename, thumbnail):
                self.assertIsNot(image, d.currentImages[-1]['original'])
                web_images.append(image)
                return save(image, filename, thumbnail)

            def publish(source, destination):
                self.assertIsNone(d.lastSaved)
                with self.assertRaises(ValueError) as caught:
                    web_images[0].getpixel((0, 0))
                caught.exception.__traceback__ = None
                return replace(source, destination)

            with patch.object(m.image_processing, 'save_web_picture', side_effect=encode) as export, \
                 patch.object(m.os, 'replace', side_effect=publish) as publish_file:
                self.assertTrue(d.openImage())
                export.assert_called_once()
                publish_file.assert_called_once()
            m.logException.assert_not_called()
            d.getBrightness.assert_called_once_with()
            self.assertIs(d.lastSaved, d.currentImageData)
            self.assertEqual(d.currentImages[-1]['original'].getpixel((0, 0)), (127, 0, 0, 255))
            with Image.open(Path(directory) / 'cur.png') as actual:
                self.assertEqual(actual.getpixel((0, 0)), (255, 0, 0, 255))

    def test_failed_display_preparation_does_not_prepare_web(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.COLOR_BACKGROUND = False
            d.getBrightness.return_value = 0.3
            with Image.new('RGB', (40, 20), 'red') as source:
                source.save(Path(directory) / 'photo.png')
            with patch.object(m.image_processing, 'prepare_picture', wraps=m.image_processing.prepare_picture) as prepare, \
                 patch.object(m.image_processing, 'save_web_picture') as save, \
                 patch.object(d, 'setImage', return_value=False):
                self.assertFalse(d.openImage())
                prepare.assert_called_once()
                save.assert_not_called()
            self.assertEqual(d.currentImages, [])
            self.assertIsNone(d.lastSaved)

    def test_dimmed_web_export_failure_preserves_display_and_retries(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            d.getBrightness.return_value = 0.5
            d.currentImageData['rotation'] = 0
            with Image.new('RGB', (40, 20), (200, 120, 60)) as source:
                source.save(Path(directory) / 'photo.png')
            published = Path(directory) / 'cur.png'
            published.write_bytes(b'previous image')
            with patch.object(m.image_processing, 'save_web_picture', side_effect=OSError('save failed')) as save:
                self.assertTrue(d.openImage())
                temporary = save.call_args.args[0]
                with self.assertRaises(ValueError) as caught:
                    temporary.getpixel((0, 0))
                caught.exception.__traceback__ = None
                self.assertIsNone(d.lastSaved)
                self.assertEqual(published.read_bytes(), b'previous image')
                self.assertEqual(d.currentImage().getpixel((0, 0)), (100, 60, 30, 255))
            self.assertTrue(d.openImage())
            with Image.open(published) as actual:
                self.assertEqual(actual.getpixel((0, 0)), (200, 120, 60, 255))

    def test_neutral_web_preparation_failure_does_not_publish_dimmed_image(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            d.getBrightness.return_value = 0.5
            d.currentImageData['rotation'] = 0
            with Image.new('RGB', (40, 20), (200, 120, 60)) as source:
                source.save(Path(directory) / 'photo.png')
            published = Path(directory) / 'cur.png'
            published.write_bytes(b'previous image')
            prepare = m.image_processing.prepare_picture
            def fail_neutral(original, brightness, on_error):
                factor = brightness()
                if factor == 1:
                    raise OSError('neutral preparation failed')
                return prepare(original, lambda: factor, on_error)
            with patch.object(m.image_processing, 'prepare_picture', side_effect=fail_neutral):
                self.assertTrue(d.openImage())
            self.assertIsNone(d.lastSaved)
            self.assertEqual(published.read_bytes(), b'previous image')
            self.assertEqual(d.currentImage().getpixel((0, 0)), (100, 60, 30, 255))
            self.assertTrue(d.openImage())
            with Image.open(published) as actual:
                self.assertEqual(actual.getpixel((0, 0)), (200, 120, 60, 255))

    def test_web_brightness_fallback_prepares_neutral_source(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            d.getBrightness.side_effect = ValueError('sensor')
            with Image.new('RGB', (40, 20), 'red') as source:
                source.save(Path(directory) / 'photo.png')
            self.assertTrue(d.openImage())
            d.getBrightness.assert_called_once_with()
            with Image.open(Path(directory) / 'cur.png') as actual:
                self.assertEqual(actual.getpixel((0, 0)), (255, 0, 0, 255))

    def test_missing_image_removal_guards(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            d.currentImageData['path'] = 'missing.png'
            self.assertFalse(d.openImage())
            m.picturesDB5.remove_missing_picture.assert_called_once_with(m.FRAME_DB, 'missing.png')
            m.picturesDB5.remove_missing_picture.reset_mock()
            d.currentImageData['path'] = 'unmounted/missing.png'
            self.assertFalse(d.openImage())
            m.picturesDB5.remove_missing_picture.assert_not_called()
            with patch.object(m.image_processing.FailedImages, 'signature', side_effect=PermissionError('denied')):
                self.assertFalse(d.openImage())
            m.picturesDB5.remove_missing_picture.assert_not_called()

    def test_failed_web_replace_preserves_published_image(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            with Image.new('RGB', (40, 20), 'red') as source:
                source.save(Path(directory) / 'photo.png')
            published = Path(directory) / 'cur.png'
            published.write_bytes(b'previous thumbnail')
            with patch.object(m.os, 'replace', side_effect=OSError('publication failed')), patch.object(m.Display, 'writeToWebServer') as web:
                self.assertTrue(d.openImage())
                self.assertEqual(published.read_bytes(), b'previous thumbnail')
                self.assertIsNone(d.lastSaved)
                self.assertFalse(any('imageWidth=' in c.args[0] or 'imageHeight=' in c.args[0] or 'imageFileSize=' in c.args[0] or 'imageHash=' in c.args[0] for c in web.call_args_list))
            with patch.object(m.Display, 'writeToWebServer'):
                self.assertTrue(d.openImage())
            with Image.open(published) as result:
                self.assertEqual(result.size, (20, 40))
            self.assertFalse((Path(directory) / 'cur.tmp').exists())

    def test_rotated_image_resized_only_once(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.START_WEBSERVER = m.COLOR_BACKGROUND = False
            with Image.new('RGB', (400, 200), 'red') as source:
                source.putpixel((0, 0), (0, 255, 0))
                source.save(Path(directory) / 'photo.png')
                with source.convert('RGBA').rotate(90, expand=True) as expected:
                    with patch.object(d, 'setImage', wraps=d.setImage) as resize:
                        self.assertTrue(d.openImage())
                        resize.assert_called_once()
                    self.assertEqual(d.currentImage().tobytes(), expected.tobytes())

    def test_open_corrupt_image_returns_false(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.START_WEBSERVER = m.COLOR_BACKGROUND = False
            (Path(directory) / 'photo.png').write_bytes(b'not an image')
            self.assertIs(d.openImage(), False)
            m.logException.assert_not_called()
            m.logger.warning.assert_called_once()
            self.assertEqual(d.currentImages, [])
            with patch.object(m.image_processing, '_open_decoded', wraps=m.image_processing._open_decoded) as load:
                self.assertFalse(d.openImage())
                load.assert_not_called()
                with Image.new('RGB', (40, 20)) as source:
                    source.save(Path(directory) / 'photo.png')
                self.assertTrue(d.openImage())
                load.assert_called_once()

    def test_truncated_jpeg_preserves_collage(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.START_WEBSERVER = m.COLOR_BACKGROUND = False
            path = Path(directory) / 'photo.png'
            with Image.new('RGB', (100, 100)) as source:
                source.save(path, format='JPEG')
            path.write_bytes(path.read_bytes()[:-50])
            d.collage = FOUR_COLLAGE.copy()
            before = d.collage.copy()
            self.assertFalse(d.openImage())
            self.assertEqual(d.collage, before)
            self.assertEqual(d.currentImages, [])
            m.logException.assert_not_called()

    def test_collage_append_and_first_web_export(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.WEB_DIR = directory + '/'
            m.START_WEBSERVER = True
            m.THUMBNAIL = m.COLOR_BACKGROUND = False
            Image.new('RGB', (40, 20), 'red').save(Path(directory)/'photo.png')
            d.currentImageData['rotation'] = 0
            d.collage = FOUR_COLLAGE.copy()
            d.collage['count'] = d.collage['numImages'] - 1
            d.getBrightness.return_value = 0.5
            with patch.object(m.Display, 'writeToWebServer'):
                self.assertTrue(d.openImage())
                first = d.currentImages[0]
                with Image.open(Path(directory)/'cur.png') as actual:
                    self.assertEqual(actual.getpixel((0, 0)), (255, 0, 0, 255))
                d.collage['count'] -= 1
                with Image.new('RGB', (40, 20), 'blue') as source:
                    source.save(Path(directory)/'second.png')
                d.currentImageData = dict(d.currentImageData, id=2, path='second.png')
                self.assertTrue(d.openImage())
                self.assertEqual(len(d.currentImages), 2)
                self.assertIs(d.currentImages[0], first)
                self.assertEqual(d.currentImage().size, (40, 20))
                self.assertEqual(d.currentImage().getpixel((0, 0)), (0, 0, 127, 255))
                with Image.open(Path(directory)/'cur.png') as actual:
                    self.assertEqual(actual.getpixel((0, 0)), (0, 0, 255, 255))

    def test_failed_preparation_preserves_previous_image(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.START_WEBSERVER = m.COLOR_BACKGROUND = False
            with Image.new('RGB', (40, 20)) as source:
                source.save(Path(directory) / 'photo.png')
            d.currentImageData['rotation'] = 0
            with Image.new('RGBA', (40, 20)) as old:
                previous = [{'original': old, 'resized': old, 'canvasID': 1}]
                d.currentImages = previous
                new = Image.new('RGBA', (40, 20))
                with patch.object(m.image_processing, 'prepare_picture', return_value=new), patch.object(d, 'setImage', return_value=False):
                    self.assertFalse(d.openImage())
                self.assertIs(d.currentImages, previous)
                d.canvas.delete.assert_not_called()
                with self.assertRaises(ValueError):
                    new.getpixel((0, 0))
                old.getpixel((0, 0))

    def test_failed_collage_append_preserves_slots(self):
        d = self.d
        with Image.new('RGBA', (40, 20)) as old, Image.new('RGBA', (40, 20)) as new:
            d.currentImages = [{'original': old, 'resized': old}]
            with patch.object(d, 'setImage', side_effect=RuntimeError('resize')):
                with self.assertRaises(RuntimeError):
                    d.addCurrentImage(new)
            self.assertEqual(len(d.currentImages), 1)
            self.assertIs(d.currentImages[0]['original'], old)

    def test_nonessential_display_updates_do_not_reject_image(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.START_WEBSERVER = False
            m.COLOR_BACKGROUND = True
            with Image.new('RGB', (40, 20)) as source:
                source.save(Path(directory) / 'photo.png')
            d.canvas.configure.side_effect = RuntimeError('background')
            d.addShowingDayYear.side_effect = RuntimeError('label')
            self.assertTrue(d.openImage())
            self.assertEqual(len(d.currentImages), 1)
            self.assertEqual(m.logException.call_count, 2)

    def test_brightness_fallback(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory:
            m.LOCAL_DIR = directory
            m.START_WEBSERVER = m.COLOR_BACKGROUND = False
            Image.new('RGB', (40, 20)).save(Path(directory)/'photo.png')
            d.getBrightness.side_effect = ValueError('sensor')
            self.assertTrue(d.openImage())
            self.assertEqual(m.logException.call_args.kwargs, {'pushOver': False})

    def test_rotation_and_visibility(self):
        m, d = self.m, self.d
        d.showCurrentImage = Mock()
        m.FRAME_DB = 'frame.db'
        m.IMPORT_DIR = '/imports'
        def rotate(_db, _ident, angle, mirrored):
            return dict(d.currentImageData, rotation=angle, rotation_mirror=int(mirrored))
        m.picturesDB5.update_manual_rotation.side_effect = rotate
        for method, expected_angles in (
            ('rotate90', (0, 90, 180, -90)),
            ('rotateM90', (180, -90, 0, 90)),
            ('rotate180', (90, 180, -90, 0)),
        ):
            for start, expected in zip((-90, 0, 90, 180), expected_angles, strict=True):
                with self.subTest(method=method, start=start):
                    d.currentImageData['rotation'] = start
                    getattr(d, method)()
                    self.assertEqual(d.currentImageData['rotation'], expected)
                    m.picturesDB5.update_manual_rotation.assert_called_with('frame.db',1,expected,False)
        m.picturesDB5.update_show.return_value = dict(d.currentImageData, show=False)
        d.toggleShow()
        self.assertFalse(d.currentImageData['show'])
        m.picturesDB5.update_show.assert_called_once_with('frame.db',1,False)

    def test_menu_rotates_from_displayed_exif_and_preserves_manual_zero(self):
        m, d = self.m, self.d
        with tempfile.TemporaryDirectory() as directory, Image.new('RGB', (40, 20), 'black') as source:
            m.LOCAL_DIR = directory
            m.FRAME_DB = str(Path(directory) / 'pictures.db')
            m.COLOR_BACKGROUND = m.START_WEBSERVER = False
            m.IMPORT_DIR = '/imports'
            d.showCurrentImage = d.openImage
            source.putpixel((0, 0), (255, 0, 0))
            def update(_db, _ident, angle, mirrored):
                return dict(d.currentImageData, rotation=angle, rotation_mirror=int(mirrored))
            m.picturesDB5.update_manual_rotation.side_effect = update
            for tag, mirrored in ((6, False), (7, True)):
                with self.subTest(tag=tag):
                    source.getexif()[274] = tag
                    source.save(Path(directory) / 'photo.png', exif=source.getexif())
                    d.currentImageData.update(rotation=0, rotation_mirror=None)
                    self.assertTrue(d.openImage())
                    with d.currentImage().rotate(90, expand=True) as expected:
                        d.rotate90()
                        self.assertEqual(d.currentImageData['rotation'], 0)
                        self.assertEqual(d.currentImageData['rotation_mirror'], int(mirrored))
                        self.assertEqual(d.currentImages[-1]['exifOrientation'], 1)
                        self.assertEqual(d.currentImage().tobytes(), expected.tobytes())
                    self.assertTrue(d.openImage())
                    self.assertEqual(d.currentImage().size, source.size)
                    d.rotate90()
                    self.assertEqual(d.currentImageData['rotation'], 90)
                    self.assertEqual(d.currentImageData['rotation_mirror'], int(mirrored))

    def test_loading_a_photo_preserves_its_anniversary_flag_for_the_badge(self):
        m, d = self.m, self.d
        m.LOCAL_DIR = "/photos"
        d.showingThisDay = True
        d._availableImageSignature = Mock(return_value=object())

        def accept(*_args):
            d.showingThisDay = False
            return True

        d._loadPictureForDisplay = Mock(side_effect=accept)
        self.assertTrue(d.openImage())
        d.addShowingDayYear.assert_called_once_with(d.currentImageData, True)

    def test_navigation(self):
        m, d = self.m, self.d
        d.showCurrentImage = Mock()
        for direction in ('prior','next','home','end'):
            row = dict(d.currentImageData, id=2)
            query = getattr(m.picturesDB5, direction)
            query.return_value = row
            getattr(d, direction)()
            self.assertIs(d.currentImageData, row)
            query.return_value = None
            d.showCurrentImage.reset_mock()
            getattr(d, direction)()
            d.showCurrentImage.assert_not_called()
        d.currentImageData = None
        m.picturesDB5.next.reset_mock()
        d.next()
        m.picturesDB5.next.assert_not_called()

    def test_failed_navigation_preserves_displayed_metadata(self):
        m, d = self.m, self.d
        previous = d.currentImageData
        d.showingThisDay = True
        m.picturesDB5.next.return_value = dict(previous, id=2, path='missing.png')
        d.showCurrentImage = Mock(return_value=False)
        d.next()
        self.assertIs(d.currentImageData, previous)
        self.assertTrue(d.showingThisDay)
        d.showCurrentImage.return_value = True
        d.next()
        self.assertEqual(d.currentImageData['id'], 2)
        self.assertFalse(d.showingThisDay)

    def test_navigation_skips_failed_images(self):
        m, d = self.m, self.d
        for direction, step in (('next', 'next'), ('prior', 'prior'),
                                ('home', 'prior'), ('end', 'next')):
            with self.subTest(direction=direction):
                previous = d.currentImageData
                bad = dict(previous, id=20)
                good = dict(previous, id=21)
                query = getattr(m.picturesDB5, direction)
                follow = getattr(m.picturesDB5, step)
                if direction == step:
                    query.side_effect = [bad, good]
                else:
                    query.return_value = bad
                    follow.side_effect = [good]
                d.showCurrentImage = Mock(side_effect=[False, True])
                getattr(d, direction)()
                self.assertIs(d.currentImageData, good)
                follow.assert_called_with(m.FRAME_DB, bad)
                follow.side_effect = None

    def test_navigation_exhausts_candidates(self):
        m, d = self.m, self.d
        previous = d.currentImageData
        d.showingThisDay = True
        m.picturesDB5.next.side_effect = [dict(previous, id=20), None]
        d.showCurrentImage = Mock(return_value=False)
        d.next()
        self.assertIs(d.currentImageData, previous)
        self.assertTrue(d.showingThisDay)
