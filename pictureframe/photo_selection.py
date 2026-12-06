"""Photograph selection policies independent of the GUI and worker state."""
import secrets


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
