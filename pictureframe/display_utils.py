"""Independent picture-frame formatting helpers."""

def sizeof_fmt(num, suffix='B'):
    for unit in ['','Ki','Mi','Gi','Ti','Pi','Ei','Zi']:
        if abs(num) < 1024.0:
            return "%3.1f%s%s" % (num, unit, suffix)
        num /= 1024.0
    return "%.1f%s%s" % (num, 'Yi', suffix)

def imageHash(row):
    if row:
        return f"({row['year']}, {row['month']}, {row['day']}, {row['id']}, {row['rotation']}, '{row['path']}')"
    return "(0, 0, 0, 0, 0, '')"

def toAmPm(val):
    if val <= 0 or val >= 24:
        return "12am"
    if val == 12:
        return "12pm"
    if val < 12:
        return "%dam" % val
    return "%dpm" % (val - 12)
