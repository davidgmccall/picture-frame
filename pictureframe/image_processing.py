"""Pillow image operations independent of Tkinter and application state."""
import math
import os
from collections import OrderedDict
from functools import lru_cache
from PIL import Image, ImageEnhance


class ImageDecodeError(Exception):
    """Expected failure opening or decoding an image file."""


class FailedImages:
    def __init__(self, limit=256):
        self.limit = limit
        self.entries = OrderedDict()

    def signature(self, filename):
        stat = os.stat(filename)
        return stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino

    def contains(self, filename, signature):
        if self.entries.get(filename) == signature:
            self.entries.move_to_end(filename)
            return True
        self.entries.pop(filename, None)
        return False

    def unavailable(self):
        result = []
        for filename, old in list(self.entries.items()):
            try:
                current = self.signature(filename)
            except OSError:
                current = None
            if current == old or current is None:
                result.append(filename)
            else:
                self.entries.pop(filename, None)
        return result

    def add(self, filename, signature):
        self.entries[filename] = signature
        self.entries.move_to_end(filename)
        if len(self.entries) > self.limit:
            self.entries.popitem(last=False)


def _open_decoded(filename):
    try:
        original = Image.open(filename)
        try:
            original.load()
        except BaseException:
            original.close()
            raise
        return original
    except OSError as exc:
        raise ImageDecodeError(str(exc)) from exc


def fit_size(image_width, image_height, width, height):
    """Return the existing aspect-preserving display dimensions, or None."""
    if image_width <= 0 or image_height <= 0:
        return None
    nh = width * image_height / image_width
    if 1 <= nh <= height:
        return width, nh
    nw = height * image_width / image_height
    if 1 <= nw <= width:
        return nw, height
    return None


def resize_for_display(image, width, height):
    size = int(width), int(height)
    if min(size) <= 10 or image.size == size:
        return image
    if image.mode == "RGBA" and image.getextrema()[3] == (255, 255):
        with image.convert("RGB") as rgb:
            with rgb.resize(size, Image.Resampling.BILINEAR) as resized:
                return resized.convert("RGBA")
    return image.resize(size, Image.Resampling.BILINEAR)


def close_temporary(image, source):
    """Release a temporary image without closing its borrowed source."""
    if image is not source:
        image.close()


@lru_cache(maxsize=32)
def _brightness_table(factor):
    """Cache only immutable lookup tables, never full-sized images."""
    with Image.new('RGB', (256, 1)) as ramp:
        ramp.putdata([(value, value, value) for value in range(256)])
        with ImageEnhance.Brightness(ramp).enhance(factor) as adjusted:
            table = list(adjusted.tobytes()[::3])
    return tuple(table * 3)


def _adjust_rgb(original, factor):
    """Use Pillow's own brightness rounding on a small lookup table."""
    return original.point(_brightness_table(factor))


def load_picture(filename, brightness, on_error):
    """Load a detached RGBA image, retaining the brightness fallback."""
    with _open_decoded(filename) as original:
        try:
            factor = brightness()
            if factor == 1 and original.mode in ("RGB", "RGBA", "L"):
                adjusted = original
            elif original.mode == "RGB" and "transparency" not in original.info:
                adjusted = _adjust_rgb(original, factor)
            else:
                adjusted = ImageEnhance.Brightness(original).enhance(factor)
        except Exception as exc:
            on_error(exc)
            adjusted = original
        try:
            return adjusted.convert('RGBA')
        finally:
            close_temporary(adjusted, original)


def save_web_picture(image, filename, thumbnail):
    if thumbnail and max(image.size) > 600:
        width, height = image.size
        aspect = width / height
        if width <= height:
            n = 600 * aspect
            size = (max(1, min(math.floor(n), math.ceil(n),
                              key=lambda x: abs(aspect - x / 600))), 600)
        else:
            n = 600 / aspect
            size = (600, max(1, min(math.floor(n), math.ceil(n),
                                   key=lambda y: abs(aspect - 600 / y) if y else 0)))
        output = image.resize(size, Image.Resampling.BICUBIC, reducing_gap=2.0)
    else:
        output = image
    try:
        output.save(filename, 'PNG', quality=55, exif='')
        return output.size
    finally:
        close_temporary(output, image)


def background_color(image):
    """Estimate a matte color from the image, emphasizing its outer edges.

    Sample a bounded grid without resizing or copying the full image.
    Transparent pixels contribute only in proportion to their opacity.
    """
    width, height = image.size
    nx, ny = min(width, 32), min(height, 32)
    pixels = image.load()
    red = green = blue = total = 0
    xs = [i * (width - 1) // max(1, nx - 1) for i in range(nx)]
    ys = [j * (height - 1) // max(1, ny - 1) for j in range(ny)]
    rgba = len(image.getbands()) > 3
    for j, y in enumerate(ys):
        edge_row = j in (0, ny - 1)
        for i, x in enumerate(xs):
            pixel = pixels[x, y]
            r, g, b = pixel[:3]
            weight = (pixel[3] if rgba else 255) * (3 if edge_row or i in (0, nx - 1) else 1)
            red += r * weight
            green += g * weight
            blue += b * weight
            total += weight
    if not total:
        return '#000000'
    return '#%02x%02x%02x' % tuple(round(channel / total) for channel in (red, green, blue))


def save_mms_picture(image, filename):
    jpg = image.convert('RGB')
    try:
        jpg.thumbnail((500, 500))
        jpg.save(filename)
    finally:
        close_temporary(jpg, image)
