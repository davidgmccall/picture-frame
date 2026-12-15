"""Non-destructive photo and collage zoom diagnostics drawn as Tk canvas vectors."""

TAG = 'picture-frame-zoom-debug'


def draw(canvas, info, *, zoom, faces):
    """Project oriented source coordinates through the exact published crop."""
    if 'canvasID' not in info:
        return False
    bbox = canvas.bbox(info['canvasID'])
    if not bbox:
        return False
    left, top, right, bottom = bbox
    width, height = info['original'].size
    x0, y0, x1, y1 = info.get('faceCrop') or (0, 0, width, height)
    # Match the actual centered crop performed by publish_canvas_image, not
    # a stretch of the full source into the visible cell. Use integer offsets
    # to preserve the renderer's odd-pixel rounding.
    if info.get('canvasClip') is not None:
        source = info['canvasSource']
        sx, sy = source.width / (x1 - x0), source.height / (y1 - y0)
        origin_x = left - (source.width // 2 - (right - left) // 2)
        origin_y = top - (source.height // 2 - (bottom - top) // 2)
    else:
        sx, sy = (right - left) / (x1 - x0), (bottom - top) / (y1 - y0)
        origin_x, origin_y = left, top
    clip_left, clip_top = max(0, left), max(0, top)
    clip_right = min(canvas.winfo_width(), right) - 1
    clip_bottom = min(canvas.winfo_height(), bottom) - 1
    if clip_left > clip_right or clip_top > clip_bottom:
        return False

    def point(x, y):
        return origin_x + (x * width - x0) * sx, origin_y + (y * height - y0) * sy

    drawn = False

    def line(xa, ya, xb, yb, color):
        nonlocal drawn
        xa, xb = max(clip_left, xa), min(clip_right, xb)
        ya, yb = max(clip_top, ya), min(clip_bottom, yb)
        if xa <= xb and ya <= yb:
            item = canvas.create_line(xa, ya, xb, yb, fill=color, width=2, tags=(TAG,))
            # Keep vectors above their own image but below overlapping photos
            # and date badges already above that image.
            canvas.tag_raise(item, info['canvasID'])
            drawn = True

    bounds = info.get('debugFaceBounds')
    if faces and bounds:
        xa, ya = point(*bounds[:2])
        xb, yb = point(*bounds[2:])
        # Draw only genuine visible edges; don't invent an edge at a crop boundary.
        line(xa, ya, xb, ya, '#00ffff')
        line(xa, yb, xb, yb, '#00ffff')
        line(xa, ya, xa, yb, '#00ffff')
        line(xb, ya, xb, yb, '#00ffff')
    if zoom:
        active = info.get('faceBounds')
        cx, cy = ((active[0] + active[2]) / 2, (active[1] + active[3]) / 2) if active else (.5, .5)
        x, y = point(cx, cy)
        if clip_left <= x <= clip_right and clip_top <= y <= clip_bottom:
            line(x - 12, y, x + 12, y, '#ffff00')
            line(x, y - 12, x, y + 12, '#ffff00')
    return drawn
