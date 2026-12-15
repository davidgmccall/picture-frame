"""Independent picture-frame formatting and display policy helpers."""

def sizeof_fmt(num, suffix='B'):
    for unit in ['','Ki','Mi','Gi','Ti','Pi','Ei','Zi']:
        if abs(num) < 1024.0:
            return "%3.1f%s%s" % (num, unit, suffix)
        num /= 1024.0
    return "%.1f%s%s" % (num, 'Yi', suffix)

def imageHash(row):
    if row:
        identity = f"({row['year']}, {row['month']}, {row['day']}, {row['id']}, {row['rotation']}, '{row['path']}')"
        # NULL means EXIF orientation; explicit 0 means a manual unmirrored
        # override. A rotation can change this state without changing its angle.
        mirror = row['rotation_mirror'] if 'rotation_mirror' in row.keys() else None
        if mirror is not None:
            return f"{identity};manual={int(bool(mirror))}"
        return identity
    return "(0, 0, 0, 0, 0, '')"

def toAmPm(val):
    if val <= 0 or val >= 24:
        return "12am"
    if val == 12:
        return "12pm"
    if val < 12:
        return "%dam" % val
    return "%dpm" % (val - 12)


def ambient_brightness(lux, night_limit, evening_limit, day, evening, night):
    """Select a complete palette from an already sampled ambient light value."""
    if lux <= night_limit:
        return night
    if lux <= evening_limit:
        return evening
    return day


def clock_brightness(now, sunset, night_hours, day, evening, night):
    """Select the palette for an active display with a known sunset."""
    if now.tm_hour >= night_hours[0] or now.tm_hour <= night_hours[1]:
        return night
    if (now.tm_hour > sunset.tm_hour or
            (now.tm_hour == sunset.tm_hour and now.tm_min >= sunset.tm_min)):
        return evening
    return day
