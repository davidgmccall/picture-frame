import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
from pictureframe import image_processing as fi


class ImageTests(unittest.TestCase):
    def test_unavailable_cache_revalidates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "photo.jpg"
            cache = fi.FailedImages()
            cache.add(path, None)
            self.assertEqual(cache.unavailable(), [path])
            path.write_bytes(b"bad")
            self.assertEqual(cache.unavailable(), [])
            cache.add(path, cache.signature(path))
            self.assertEqual(cache.unavailable(), [path])
            path.write_bytes(b"replacement")
            self.assertEqual(cache.unavailable(), [])

    def test_failed_cache_is_bounded(self):
        cache = fi.FailedImages(2)
        cache.add('a', (1,))
        cache.add('b', (2,))
        self.assertTrue(cache.contains('a', (1,)))
        cache.add('c', (3,))
        self.assertFalse(cache.contains('b', (2,)))
        self.assertFalse(cache.contains('a', (4,)))
        self.assertTrue(cache.contains('c', (3,)))

    def test_close_temporary_preserves_borrowed_source(self):
        source = Image.new('RGBA', (20, 20))
        temporary = source.copy()
        fi.close_temporary(source, source)
        fi.close_temporary(temporary, source)
        self.assertEqual(source.getpixel((0, 0)), (0, 0, 0, 0))
        with self.assertRaises(ValueError):
            temporary.getpixel((0, 0))
        source.close()

    def test_fit(self):
        self.assertEqual(fi.fit_size(400, 200, 100, 100), (100, 50))
        self.assertEqual(fi.fit_size(200, 400, 100, 100), (50, 100))
        self.assertIsNone(fi.fit_size(0, 400, 100, 100))
        self.assertIsNone(fi.fit_size(400, 200, 0, 0))

    def test_resize(self):
        image = Image.new('RGB', (100, 100))
        self.assertIs(fi.resize_for_display(image, 10.9, 50), image)
        self.assertEqual(fi.resize_for_display(image, 20.9, 30.9).size, (20, 30))

    def test_native_size_resize_reuses_source(self):
        with Image.new("RGBA", (100, 80), (1, 2, 3, 4)) as image:
            self.assertIs(fi.resize_for_display(image, 100.9, 80.9), image)
            self.assertEqual(image.getpixel((0, 0)), (1, 2, 3, 4))

    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.png'
            Image.new('RGB', (20, 20), (100, 80, 60)).save(path)
            error = Mock()
            result = fi.load_picture(path, lambda: 0.5, error)
            self.assertEqual(result.getpixel((0, 0)), (50, 40, 30, 255))
            error.assert_not_called()
            result = fi.load_picture(path, Mock(side_effect=ValueError('bad')), error)
            self.assertEqual(result.getpixel((0, 0)), (100, 80, 60, 255))
            error.assert_called_once()

    def test_neutral_brightness(self):
        from unittest.mock import patch
        from PIL import ImageEnhance
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.png'
            for mode in ('RGB', 'RGBA', 'L'):
                with self.subTest(mode=mode):
                    Image.new(mode, (20, 20), 42).save(path)
                    with Image.open(path) as source:
                        expected = ImageEnhance.Brightness(source).enhance(1).convert('RGBA')
                    error = Mock()
                    with patch.object(fi.ImageEnhance, 'Brightness') as enhance:
                        result = fi.load_picture(path, lambda: 1.0, error)
                        enhance.assert_not_called()
                    error.assert_not_called()
                    self.assertEqual(result.tobytes(), expected.tobytes())

    def test_web(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'cur.tmp'
            image = Image.new('RGBA', (1200, 800))
            self.assertEqual(fi.save_web_picture(image, path, True), (600, 400))
            with Image.open(path) as saved:
                self.assertEqual(saved.format, 'PNG')
                self.assertEqual(saved.size, (600, 400))
            self.assertEqual(fi.save_web_picture(image, path, False), (1200, 800))
            self.assertEqual(image.size, (1200, 800))

    def test_web_thumbnail_matches_original(self):
        import random
        rng = random.Random(19)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'thumbnail.png'
            for mode in ('RGB', 'RGBA'):
                for size in ((1201, 801), (801, 1201), (601, 601),
                             (1, 1300), (1300, 1), (40, 30)):
                    with self.subTest(mode=mode, size=size):
                        pixels = rng.randbytes(size[0] * size[1] * len(mode))
                        image = Image.frombytes(mode, size, pixels)
                        expected = image.copy()
                        expected.thumbnail((600, 600))
                        self.assertEqual(fi.save_web_picture(image, path, True), expected.size)
                        with Image.open(path) as saved:
                            self.assertEqual(saved.tobytes(), expected.tobytes())
                        self.assertEqual(image.size, size)
                        self.assertEqual(image.tobytes(), pixels)

    def test_background(self):
        image = Image.new('RGBA', (30, 20), (12, 34, 56, 255))
        self.assertEqual(fi.background_color(image), '#0c2238')
        self.assertEqual(image.size, (30, 20))

    def test_background_edge_weighting(self):
        with Image.new('RGB', (32, 32), (0, 0, 255)) as image:
            image.paste((255, 0, 0), (1, 1, 31, 31))
            original = image.tobytes()
            self.assertEqual(fi.background_color(image), '#b4004b')
            self.assertEqual(image.tobytes(), original)

    def test_background_transparency_and_small_images(self):
        with Image.new('RGBA', (2, 1), (255, 0, 0, 0)) as image:
            self.assertEqual(fi.background_color(image), '#000000')
            image.putpixel((1, 0), (0, 128, 255, 255))
            self.assertEqual(fi.background_color(image), '#0080ff')
        with Image.new('RGB', (1, 1), (12, 34, 56)) as image:
            self.assertEqual(fi.background_color(image), '#0c2238')

    def test_background_matches_reference_grid(self):
        import random
        rng = random.Random(23)
        for mode in ('RGB', 'RGBA'):
            for width, height in ((1, 37), (37, 1), (43, 67), (7, 9)):
                with self.subTest(mode=mode, size=(width, height)), Image.new(mode, (width, height)) as image:
                    image.putdata([tuple(rng.randrange(256) for _ in mode) for _ in range(width * height)])
                    nx, ny = min(width, 32), min(height, 32)
                    sums = [0, 0, 0]
                    total = 0
                    for j in range(ny):
                        for i in range(nx):
                            r, g, b, *alpha = image.getpixel((i * (width - 1) // max(1, nx - 1), j * (height - 1) // max(1, ny - 1)))
                            weight = (alpha[0] if alpha else 255) * (3 if i in (0, nx - 1) or j in (0, ny - 1) else 1)
                            for k, channel in enumerate((r, g, b)):
                                sums[k] += channel * weight
                            total += weight
                    expected = '#%02x%02x%02x' % tuple(round(v / total) for v in sums)
                    self.assertEqual(fi.background_color(image), expected)

    def test_mms(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'cur.jpg'
            image = Image.new('RGBA', (1000, 600))
            fi.save_mms_picture(image, path)
            with Image.open(path) as saved:
                self.assertEqual(saved.size, (500, 300))
                self.assertEqual(saved.mode, 'RGB')
            self.assertEqual(image.size, (1000, 600))

    def test_temporary_images_closed_on_save_failure(self):
        from unittest.mock import patch
        with Image.new('RGBA', (1200, 800)) as source:
            for method, operation in (
                ('resize', lambda: fi.save_web_picture(source, 'unused', True)),
                ('convert', lambda: fi.save_mms_picture(source, 'unused')),
            ):
                with self.subTest(method=method):
                    temporary = Image.new('RGB', (600, 400))
                    with patch.object(source, method, return_value=temporary), \
                         patch.object(temporary, 'save', side_effect=OSError('failed')):
                        with self.assertRaises(OSError):
                            operation()
                    with self.assertRaises(ValueError):
                        temporary.getpixel((0, 0))
                    self.assertEqual(source.getpixel((0, 0)), (0, 0, 0, 0))

    def test_brightness_temporary_closed(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.png'
            Image.new('RGBA', (20, 20)).save(path)
            adjusted = Image.new('RGB', (20, 20), (12, 34, 56))
            with patch.object(fi.ImageEnhance, 'Brightness') as enhance:
                enhance.return_value.enhance.return_value = adjusted
                result = fi.load_picture(path, lambda: 0.5, Mock())
            with self.assertRaises(ValueError):
                adjusted.getpixel((0, 0))
            self.assertEqual(result.getpixel((0, 0)), (12, 34, 56, 255))

    def test_rgb_brightness_matches_pillow(self):
        from PIL import ImageEnhance
        import random
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.png'
            for mode in ('RGB', 'RGBA', 'L'):
                with Image.frombytes(mode, (256, 16), random.Random(27).randbytes(4096 * len(mode))) as source:
                    source.save(path)
                    for factor in (-0.5, 0, 0.1, 0.7, 1, 1.2, 2.5):
                        with self.subTest(mode=mode, factor=factor):
                            with ImageEnhance.Brightness(source).enhance(factor) as adjusted, adjusted.convert('RGBA') as expected:
                                error = Mock()
                                with fi.load_picture(path, lambda: factor, error) as actual:
                                    self.assertEqual(actual.tobytes(), expected.tobytes())
                                error.assert_not_called()

    def test_rgb_transparency_uses_original_path(self):
        from PIL import ImageEnhance
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.png'
            with Image.new('RGB', (20, 20), (100, 80, 60)) as source:
                source.save(path, transparency=(100, 80, 60))
            with Image.open(path) as source, ImageEnhance.Brightness(source).enhance(0.5) as adjusted, adjusted.convert('RGBA') as expected:
                with fi.load_picture(path, lambda: 0.5, Mock()) as actual:
                    self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_resize_rgba_matches_pillow(self):
        import random
        for alpha in (255, 128, 0):
            with self.subTest(alpha=alpha), Image.frombytes('RGB', (127, 93), random.Random(27).randbytes(127 * 93 * 3)) as rgb:
                with rgb.convert('RGBA') as source:
                    source.putalpha(alpha)
                    for size in ((63, 47), (190, 140)):
                        with source.resize(size, Image.Resampling.BILINEAR) as expected, fi.resize_for_display(source, *size) as actual:
                            self.assertEqual(actual.mode, expected.mode)
                            self.assertEqual(actual.tobytes(), expected.tobytes())
                    self.assertEqual(source.getextrema()[3], (alpha, alpha))

    def test_web_save_failure_preserves_unresized_source(self):
        from unittest.mock import patch
        for size, thumbnail in (((20, 20), True), ((800, 600), False)):
            with self.subTest(size=size, thumbnail=thumbnail), Image.new('RGBA', size) as source:
                with patch.object(source, 'save', side_effect=OSError('failed')) as save:
                    with self.assertRaises(OSError):
                        fi.save_web_picture(source, 'unused', thumbnail)
                    save.assert_called_once_with('unused', 'PNG', quality=55, exif='')
                self.assertEqual(source.getpixel((0, 0)), (0, 0, 0, 0))

    def test_brightness_table_cache_is_bounded(self):
        fi._brightness_table.cache_clear()
        self.addCleanup(fi._brightness_table.cache_clear)
        with Image.new('RGB', (20, 20), (100, 80, 60)) as source:
            with fi._adjust_rgb(source, 0.5) as first, fi._adjust_rgb(source, 0.5) as second:
                self.assertEqual(first.tobytes(), second.tobytes())
            info = fi._brightness_table.cache_info()
            self.assertEqual((info.hits, info.misses), (1, 1))
            for i in range(40):
                with fi._adjust_rgb(source, i / 40):
                    pass
            self.assertEqual(fi._brightness_table.cache_info().currsize, 32)
            self.assertEqual(source.getpixel((0, 0)), (100, 80, 60))
