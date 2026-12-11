"""Canvas rendering and label presentation with caller-owned widget/image state."""
from contextlib import closing
from datetime import date
from math import prod
from tkinter import CENTER, NE, NW, SE, SW
from PIL import ImageStat
from .image_processing import fit_size


def _split_side_by_side(sizes, width, height):
    """Choose a split; mixed pairs use the larger total uncropped photo area."""
    if all(w <= h for w, h in sizes):
        return True
    if all(w >= h for w, h in sizes):
        return False
    side_area = sum(prod(fit_size(w, h, width / 2, height) or (0, 0)) for w, h in sizes)
    stack_area = sum(prod(fit_size(w, h, width, height / 2) or (0, 0)) for w, h in sizes)
    return side_area >= stack_area


def _cell(left, top, width, height):
    return left + width // 2, top + height // 2, width, height


def _split_cells(width, height, images):
    sizes = [info['original'].size for info in images[-2:]]
    if _split_side_by_side(sizes, width, height):
        half = width // 2
        return _cell(half, 0, half, height), _cell(0, 0, half, height)
    half = height // 2
    return _cell(0, half, width, half), _cell(0, 0, width, half)


def _three_photo_cells(width, height):
    left_width, top_height = width // 2, height // 2
    right_width = width - left_width
    return (
        _cell(left_width, top_height, right_width, height - top_height),
        _cell(left_width, 0, right_width, top_height),
        _cell(0, 0, left_width, height),
    )


def _grid_cells(width, height, count):
    """Return nonoverlapping cells in reverse loading order, covering the viewport."""
    if count == 9:
        columns, rows = 3, 3
    elif width >= height:
        columns, rows = 3, 2
    else:
        columns, rows = 2, 3
    xs = [width * col // columns for col in range(columns + 1)]
    ys = [height * row // rows for row in range(rows + 1)]
    return tuple(
        _cell(xs[col], ys[row], xs[col + 1] - xs[col], ys[row + 1] - ys[row])
        for row in reversed(range(rows)) for col in reversed(range(columns))
    )


def render_canvas_images(x, y, w, h, *, collage, images, resize, publish,
                         report_exception, log_error):
    """Render the current GUI-owned slots, stopping at the first failed slot."""
    # x,y is always the center of the screen
    xx=x
    yy=y
    lastIndex=-2
    if collage['count'] == 0:
        lastIndex=-collage['numImages']-1
    clipped = collage['count'] >= 0 and collage['numImages'] in (2, 3, 6, 9)
    if clipped:
        width, height = int(2 * x), int(2 * y)
        if collage['numImages'] == 2:
            cells = _split_cells(width, height, images)
        elif collage['numImages'] == 3:
            cells = _three_photo_cells(width, height)
        else:
            cells = _grid_cells(width, height, collage['numImages'])
        # Use the slideshow's paint progress, with room to grow inside each cell.
        growth = max(0, w - 2 * x) / max(1, 2 * min(x, y))
        zoom_scale = 0.9 + growth
    for i in range(-1,lastIndex,-1):
        if abs(i) > len(images):
            continue
        anchor=CENTER
        if collage['count'] < 0:
            if images[i].get("faceBounds"):
                noErrors = resize(w, h, i, face_viewport=(int(2 * x), int(2 * y)))
            else:
                noErrors = resize(w, h, i)
        elif clipped:
            slot = collage['count'] - i - 1
            xx, yy, cell_width, cell_height = cells[slot]
            noErrors = resize(cell_width * zoom_scale, cell_height * zoom_scale, i)
        else:  # Active slots belong to the four- or five-image layout.
            scale = collage['scale']
            noErrors=resize(w*scale,h*scale,i)
            slot = collage['count'] - i - 1
            if collage['numImages'] == 4:
                anchor = (NE, NW, SW, SE)[slot]
            else:
                xx, yy, anchor = (
                    (0, 0, NW), (2*x, 0, NE),
                    (2*x, 2*y, SE), (0, 2*y, SW),
                    (x, y, CENTER),
                )[slot]
        if noErrors:
            try:
                if clipped:
                    publish(i, xx, yy, anchor, clip=(cell_width, cell_height))
                else:
                    publish(i, xx, yy, anchor)
            except Exception as e:
                report_exception(e, f"createCanvasImages: currentImages[{i}] of #{len(images)}")
                break
        else:
            log_error("createCanvasImages: currentImages[{}] of #{}".format(i,len(images)))
            break


def publish_canvas_image(canvas, info, x, y, anchor, photo_factory, *, clip=None):
    """Reuse a Tk image while its resized source is unchanged."""
    source = info["resized"]
    item = info.get("canvasID")
    reuse = item is not None and info.get("canvasSource") is source and info.get("canvasClip") == clip
    if reuse:
        photo = info["canvas"]
    elif clip is not None and (source.width > clip[0] or source.height > clip[1]):
        width, height = min(source.width, clip[0]), min(source.height, clip[1])
        left, top = source.width // 2 - width // 2, source.height // 2 - height // 2
        with closing(source.crop((left, top, left + width, top + height))) as visible:
            photo = photo_factory(visible)
    else:
        photo = photo_factory(source)
    if item is None:
        info["canvasID"] = canvas.create_image(
            x, y, image=photo, anchor=anchor)
    else:
        canvas.coords(item, x, y)
        if not reuse or info.get("canvasAnchor") != anchor:
            canvas.itemconfig(item, image=photo, anchor=anchor)
        # Preserve the stacking order of the previous recreate path.
        canvas.tag_raise(item)
    info["canvas"] = photo
    info["canvasSource"] = source
    info["canvasAnchor"] = anchor
    info["canvasClip"] = clip


_EXIF_TRANSFORMS = {
    2: "mirrored horizontally",
    3: "180°",
    4: "mirrored vertically",
    5: "mirrored + 90° counterclockwise",
    6: "90° clockwise",
    7: "mirrored + 90° clockwise",
    8: "90° counterclockwise",
}


def photo_orientation_text(rotation, exif_orientation, mirrored=False):
    """Describe the transform applied to the displayed image."""
    if rotation == 0 and exif_orientation in _EXIF_TRANSFORMS:
        return f"EXIF {_EXIF_TRANSFORMS[exif_orientation]}"
    return f"∡{rotation} · mirrored" if mirrored else f"∡{rotation}"


def photo_date_text(row, anniversary, today):
    """Format the catalog date shared by single-photo and collage badges."""
    try:
        taken = date(row["year"], row["month"], row["day"])
    except (TypeError, ValueError):
        return ""
    text = taken.isoformat().replace("-", "/")
    if not anniversary:
        return text
    exact = (taken.month, taken.day) == (today.month, today.day)
    label = "On this day" if exact else "Around this day"
    return f"{label} · {text}"


def remove_photo_date_badge(canvas, info):
    info.pop("dateBadgeWrapped", None)
    info.pop("dateColors", None)
    items = info.pop("dateBadge", None)
    if items is not None:
        canvas.delete(*items)


def _date_badge_colors(image, image_bounds, text_bounds, *, brightness=1.0):
    """Sample the pixels under the label, accounting for the centered crop."""
    left, top, right, bottom = image_bounds
    x1, y1, x2, y2 = text_bounds
    crop_x = image.width // 2 - (right - left) // 2 - left
    crop_y = image.height // 2 - (bottom - top) // 2 - top
    with image.crop((x1 + crop_x, y1 + crop_y, x2 + crop_x, y2 + crop_y)) as patch:
        with patch.convert("L") as luminance:
            bright = ImageStat.Stat(luminance).median[0] >= 145 * brightness
    return ("#161616", "#fafafa") if bright else ("#fafafa", "#161616")


def _dim_date_color(color, factor):
    """Scale the badge RGB channels like the photo, without brightening them."""
    return "#" + "".join(f"{int(int(color[i:i+2], 16) * factor):02x}"
                         for i in (1, 3, 5))


def place_photo_date_badge(canvas, info, text):
    """Keep the badge within the visible photo as the canvas image grows."""
    image_bounds = canvas.bbox(info["canvasID"])
    left, top, right, bottom = image_bounds
    width, height = canvas.winfo_width(), canvas.winfo_height()
    # Use the layout anchor for direction. A centered image's rounded
    # bounding box can shift by a pixel as the image grows.
    x, y = canvas.coords(info["canvasID"])
    image_anchor = info["canvasAnchor"]
    centered = image_anchor == CENTER and (x, y) == (width / 2, height / 2)
    to_right = x > width / 2 or (x == width / 2 and image_anchor in (NW, SW))
    to_top = y < height / 2 or (y == height / 2 and image_anchor in (SW, SE))
    left, top = max(0, left), max(0, top)
    right, bottom = min(width, right), min(height, bottom)
    edge, offset = 8, 2
    if "dateBadge" not in info:
        font = ("TkDefaultFont", 15, "bold")
        shadow = canvas.create_text(0, 0, text=text, fill="#181818", font=font)
        label = canvas.create_text(0, 0, text=text, fill="#eeeeee", font=font)
        info["dateBadge"] = shadow, label
    shadow, label = info["dateBadge"]
    anchor = "s" if centered else ("n" if to_top else "s") + ("e" if to_right else "w")
    for item in (shadow, label):
        canvas.itemconfigure(item, anchor=anchor, state="normal")
    text_x = x if centered else right - edge if to_right else left + edge
    text_y = top + edge if to_top else bottom - edge
    canvas.coords(label, text_x, text_y)
    canvas.coords(shadow, text_x + offset, text_y + offset)
    x1, y1, x2, y2 = canvas.bbox(label)
    if " · " in text and not info.get("dateBadgeWrapped") and (x1 < left or x2 + offset > right):
        justify = "center" if centered else "right" if to_right else "left"
        for item in (shadow, label):
            canvas.itemconfigure(item, text=text.replace(" · ", "\n", 1), justify=justify)
        x1, y1, x2, y2 = canvas.bbox(label)
        info["dateBadgeWrapped"] = True
    if x1 < left or x2 + offset > right or y1 < top or y2 + offset > bottom:
        canvas.itemconfigure(label, state="hidden")
        canvas.itemconfigure(shadow, state="hidden")
        return
    if "dateColors" not in info:
        brightness = info.get("displayBrightness")
        factor = 1.0 if brightness is None else max(0.0, min(1.0, brightness))
        foreground, shade = _date_badge_colors(
            info["resized"], image_bounds, (x1, y1, x2, y2), brightness=factor)
        foreground = _dim_date_color(foreground, factor)
        shade = _dim_date_color(shade, factor)
        canvas.itemconfigure(label, fill=foreground)
        canvas.itemconfigure(shadow, fill=shade)
        info["dateColors"] = foreground, shade
    canvas.tag_raise(shadow)
    canvas.tag_raise(label)


def set_label_text(label, text):
    if str(label["text"]) != text:
        label["text"] = text


def shorten_label(text, width, measure):
    """Keep the existing bounded middle-elision policy."""
    length = measure(text)
    tries=len(text)/4
    while tries>0 and length > width:
        half=len(text)//2
        text=text[:half-2]+"⋯"+text[half+3:]
        length = measure(text)
        tries -= 1
    return text
