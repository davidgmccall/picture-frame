"""Cached face framing and crop geometry for single photos."""
import json
from math import isfinite


def cached_face_bounds(row, signature):
    """Use face coordinates only for the displayed file revision and orientation."""
    if "face_scan_key" not in row.keys() or not row["face_bounds"]:
        return None
    try:
        stamp, rotation, mirror, _model = json.loads(row["face_scan_key"])
        if (stamp, rotation, mirror) != (
            ":".join(map(str, signature[:3])), row["rotation"], row["rotation_mirror"]
        ):
            return None
        left, top, right, bottom = json.loads(row["face_bounds"])
        if all(isfinite(value) for value in (left, top, right, bottom)) and (
            0 <= left < right <= 1 and 0 <= top < bottom <= 1
        ):
            return left, top, right, bottom
    except (TypeError, ValueError, KeyError, IndexError):
        pass
    return None


def face_crop(original, requested, viewport, bounds):
    """Return the visible output size and corresponding box in original pixels."""
    width, height = original
    view_w, view_h = viewport
    left, top, right, bottom = bounds
    cx, cy = (left + right) / 2, (top + bottom) / 2
    # Reserve headroom and keep a group's whole box in the visible image.
    pad_x, pad_y = (right - left) * .15, (bottom - top) * .20
    group_w = min(1, right + pad_x) - max(0, left - pad_x)
    group_h = min(1, bottom + pad_y) - max(0, top - pad_y)
    scale = min(requested[0] / width, requested[1] / height,
                view_w / (width * group_w), view_h / (height * group_h))
    scaled_w, scaled_h = max(1, round(width * scale)), max(1, round(height * scale))
    visible_w, visible_h = min(view_w, scaled_w), min(view_h, scaled_h)
    x = min(max(0, round(cx * scaled_w - visible_w / 2)), scaled_w - visible_w)
    y = min(max(0, round(cy * scaled_h - visible_h / 2)), scaled_h - visible_h)
    return (visible_w, visible_h), (x * width / scaled_w, y * height / scaled_h,
                                     (x + visible_w) * width / scaled_w,
                                     (y + visible_h) * height / scaled_h)
