"""Canvas rendering and label presentation with caller-owned widget/image state."""
from contextlib import closing
from math import prod
from tkinter import CENTER, NE, NW, SE, SW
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


def render_canvas_images(x, y, w, h, *, collage, images, resize, publish,
                         report_exception, log_error):
    """Render the current GUI-owned slots, stopping at the first failed slot."""
    # x,y is always the center of the screen
    xx=x
    yy=y
    lastIndex=-2
    if collage['count'] == 0:
        lastIndex=-collage['numImages']-1
    clipped = collage['count'] >= 0 and collage['numImages'] in (2, 3)
    if clipped:
        width, height = int(2 * x), int(2 * y)
        if collage['numImages'] == 2:
            cells = _split_cells(width, height, images)
        else:
            cells = _three_photo_cells(width, height)
        # Use the slideshow's paint progress, with room to grow inside each cell.
        growth = max(0, w - 2 * x) / max(1, 2 * min(x, y))
        zoom_scale = 0.9 + growth
    for i in range(-1,lastIndex,-1):
        if abs(i) > len(images):
            continue
        anchor=CENTER
        if collage['count'] < 0:
            noErrors=resize(w,h,i)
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
