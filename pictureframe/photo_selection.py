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
