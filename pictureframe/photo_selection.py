"""Photograph selection policies independent of the GUI and worker state."""
import secrets
from math import cos, isclose, radians, sin

from .image_processing import read_exif_oriented_dimensions, read_photo_dimensions


def select_anniversary(now, older, get_this_day, database):
    for offset in range(29):
        rows = get_this_day(database, older, now.month,
                                        now.day - offset)
        if offset:
            rows += get_this_day(database, older, now.month,
                                             now.day + offset)
        if rows:
            return rows[secrets.randbelow(len(rows))]
    return None

def regular_offset(count):
    section = secrets.randbelow(100)
    if section < 33:
        start, end, name = 0, min(25, count), "1st 25"
    elif section < 55:
        start, end, name = 0, max(1, count // 4), "1st quarter"
    elif section < 77:
        start, end, name = count // 4, max(1, 3 * count // 4), "2nd/3rd quarter"
    else:
        start, end, name = count // 2, count, "3rd/4rd quarter"
    return start + secrets.randbelow(end - start), name


def home_repeat_window(now, night, weekday):
    """Evaluate the legacy repeat window without display state or clock access.

    Preserve the existing inclusive morning and exclusive night boundaries,
    including overlapping or reversed configured ranges.
    """
    if now.weekday() > 4:
        return now.hour < night[0] and now.hour >= night[1]
    return ((now.hour >= night[1] and now.hour <= weekday[0]) or
            (now.hour >= weekday[1] and now.hour < night[0]))


def displayed_orientation(filename, rotation, dimensions=None, *, manual_mirror=None):
    """Classify the same orientation the display will use for this photo."""
    if rotation == 0 and manual_mirror is None:
        dimensions = read_exif_oriented_dimensions(filename)
    elif not dimensions or not all(isinstance(value, int) and value > 0 for value in dimensions):
        dimensions = read_photo_dimensions(filename)
    if dimensions is None:
        return None
    width, height = dimensions
    angle = radians(rotation % 180)
    difference = (width - height) * (abs(cos(angle)) - abs(sin(angle)))
    if isclose(difference, 0, abs_tol=1e-9):
        return 'square'
    return 'landscape' if difference > 0 else 'portrait'


def choose_three_photo_rows(rows, orientation_for, count, heartbeat):
    """Reserve preferred orientations first, then fill gaps from eligible rows."""
    preferences = ('portrait', 'landscape', 'landscape')[-count:]
    chosen = [None] * count
    available = []
    for row in rows:
        heartbeat()
        orientation = orientation_for(row)
        if orientation is None:
            continue
        if len(available) < count:
            available.append(row)
        for index, preference in enumerate(preferences):
            if chosen[index] is None and orientation == preference:
                chosen[index] = row
                break
        if all(chosen):
            return chosen
    if not available:
        return []
    unused = [row for row in available if row not in chosen]
    for index, row in enumerate(chosen):
        if row is None:
            chosen[index] = unused.pop(0) if unused else available[index % len(available)]
    return chosen
