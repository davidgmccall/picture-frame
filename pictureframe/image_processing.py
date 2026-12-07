"""Pillow image operations independent of Tkinter and application state."""
import math
import os
from collections import OrderedDict
from contextlib import closing
from functools import lru_cache
from PIL import Image, ImageEnhance, ImageOps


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


def read_photo_dimensions(filename):
    """Read raw pixel dimensions without decoding or rotating the image."""
    try:
        with Image.open(filename) as photo:
            return photo.size
    except (OSError, Image.DecompressionBombError):
        return None


def _exif_orientation(photo):
    """Return a usable orientation tag, or upright for missing or malformed EXIF."""
    try:
        value = photo.getexif().get(274, 1)
    except (OSError, ValueError, SyntaxError, TypeError):
        return 1
    return value if isinstance(value, int) and 1 <= value <= 8 else 1


# EXIF transforms represented as a horizontal mirror followed by a
# counterclockwise turn. This is also the catalog's manual override order.
EXIF_ROTATIONS = {
    1: (0, False), 2: (0, True), 3: (180, False), 4: (180, True),
    5: (90, True), 6: (-90, False), 7: (-90, True), 8: (90, False),
}


def apply_exif_orientation(photo):
    """Normalize the decoded pixels in memory and return the applied EXIF tag."""
    orientation = _exif_orientation(photo)
    if orientation != 1:
        ImageOps.exif_transpose(photo, in_place=True)
    return orientation


def orient_photo(photo, rotation, mirror):
    """Apply the same catalog orientation precedence as the display."""
    if rotation == 0 and mirror is None:
        apply_exif_orientation(photo)
    oriented = photo.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirror else photo
    if rotation == 0:
        return oriented
    try:
        return oriented.rotate(rotation, expand=True)
    finally:
        if oriented is not photo:
            oriented.close()


def read_exif_oriented_dimensions(filename):
    """Read the dimensions that EXIF correction would produce, without decoding."""
    try:
        with Image.open(filename) as photo:
            width, height = photo.size
            if _exif_orientation(photo) in (5, 6, 7, 8):
                return height, width
            return width, height
    except (OSError, Image.DecompressionBombError):
        return None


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
    if image.mode == "RGBA":
        # Only alpha determines whether the RGB resize is pixel-equivalent.
        with closing(image.getchannel("A")) as alpha:
            opaque = alpha.getextrema() == (255, 255)
        if opaque:
            with closing(image.convert("RGB")) as rgb:
                with closing(rgb.resize(size, Image.Resampling.BILINEAR)) as resized:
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


def _adjust_rgba(original, factor):
    """Apply Pillow's RGB brightness rounding while preserving every alpha value."""
    adjusted = original.point(_brightness_table(factor) + tuple(range(256)))
    # Pillow Brightness blends from a new black image, with empty metadata.
    adjusted.info.clear()
    return adjusted


def prepare_picture(original, brightness, on_error):
    """Borrow a decoded image and return a detached RGBA picture."""
    try:
        factor = brightness()
        if factor == 1 and original.mode in ("RGB", "RGBA", "L"):
            adjusted = original
        elif original.mode == "RGB" and "transparency" not in original.info:
            adjusted = _adjust_rgb(original, factor)
        elif original.mode == "RGBA" and 0 <= factor <= 2:
            # point() already returns a detached RGBA image; transfer ownership.
            return _adjust_rgba(original, factor)
        else:
            adjusted = ImageEnhance.Brightness(original).enhance(factor)
    except Exception as exc:
        on_error(exc)
        adjusted = original
    try:
        return adjusted.convert('RGBA')
    finally:
        close_temporary(adjusted, original)


def load_picture(filename, brightness, on_error):
    """Load a detached RGBA image, retaining the brightness fallback."""
    with closing(_open_decoded(filename)) as original:
        return prepare_picture(original, brightness, on_error)


def _resize_web_thumbnail(image, size):
    """Avoid premultiplied-alpha resizing when every pixel is opaque."""
    # A transparency key can be interpreted during RGB -> RGBA conversion,
    # even on an RGBA image. Keep Pillow's original path in that case.
    if image.mode == "RGBA" and "transparency" not in image.info:
        with closing(image.getchannel("A")) as alpha:
            opaque = alpha.getextrema() == (255, 255)
        if opaque:
            with closing(image.convert("RGB")) as rgb:
                # Pillow's RGBA resize does not forward reducing_gap through
                # its premultiplied-alpha path. Match that sampling here.
                with closing(rgb.resize(size, Image.Resampling.BICUBIC)) as resized:
                    return resized.convert("RGBA")
    return image.resize(size, Image.Resampling.BICUBIC, reducing_gap=2.0)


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
        output = _resize_web_thumbnail(image, size)
    else:
        output = image
    try:
        output.save(filename, 'PNG', compress_level=1, exif='')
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
