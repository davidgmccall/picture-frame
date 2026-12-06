"""Legacy photo timestamp and subject interpretation, independent of database state."""
import datetime
import pathlib
import re

from .configuration import ConfigurationError


def _filename_time_info(filename):
    """Read a timestamp embedded in a filename, if present."""
    (year, month, day, ts) = (None, None, None, None)
    m = re.match(
        r"^.*(\d{4})\D(\d{2})\D(\d{2})\D(\d{2})\D(\d{2})\D(\d{2}).*$",
        filename,
    )
    if m:
        year = int(m.group(1))
        month = int(m.group(2))
        day = int(m.group(3))
        hour = int(m.group(4))
        mins = int(m.group(5))
        secs = int(m.group(6))
        ts = datetime.datetime.strptime(
            "{0:04d}-{1:02d}-{2:02d}T{3:02d}:{4:02d}:{5:02d}".format(
                year, month, day, hour, mins, secs
            ),
            "%Y-%m-%dT%H:%M:%S",
        )
    return (year, month, day, ts)


def _metadata_time_info(time_str, filename, report):
    """Normalize legacy XMP timestamps and preserve parse failure reporting."""
    time_str = re.sub(r"(\.\d+|-\d+:\d+)$", "", time_str)
    time_str = re.sub(r"--", "-0", time_str)
    time_str = re.sub(r"T[3-9]", "T0", time_str)
    if not re.match(r".*T[^:]+:[^:]+:[^:]+$", time_str):
        time_str += ":00"
    time_str = re.sub(
        r"^([0-9]{4})[^-]([0-9]{2})[^-]([0-9]{2})(T.*)$",
        r"\1-\2-\3\4",
        time_str,
    )
    time_str = re.sub(
        r"^.*([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}).*$",
        r"\1",
        time_str,
    )
    values = re.split(r"[-T:]+", time_str)
    (year, month, day) = [int(i) for i in values[0:3]]
    try:
        ts = datetime.datetime.strptime(time_str, "%Y-%m-%dT%H:%M:%S")
    # pylint: disable=broad-exception-caught
    except Exception as e:
        (year, month, day, ts) = (None, None, None, None)
        report(e, f"time_str='{time_str}':filename='{filename}'")
    return (year, month, day, ts)


def get_time_info(xmp, filename, report):
    """Interpret photo dates using legacy precedence and explicit error reporting."""
    try:
        for namespace, field in (
            ("http://www.video/", "video:DateTimeOriginal"),
            ("http://ns.adobe.com/exif/1.0/", "exif:DateTimeOriginal"),
            ("http://ns.adobe.com/photoshop/1.0/", "photoshop:DateCreated"),
            ("http://ns.adobe.com/xap/1.0/", "xmp:CreateDate"),
        ):
            time_str = [kv[1] for kv in xmp.get(namespace, ())
                        if kv[0] == field]
            if time_str:
                break

        (year, month, day, ts) = (None, None, None, None)

        if not time_str:
            (year, month, day, ts) = _filename_time_info(filename)
        elif len(time_str) == 1:
            (year, month, day, ts) = _metadata_time_info(time_str[0], filename, report)

        if (year, month, day, ts) == (None, None, None, None):
            # Fall back to the file modification time.
            fname = pathlib.Path(filename)
            ts = datetime.datetime.fromtimestamp(fname.stat().st_mtime)
            year = ts.year
            month = ts.month
            day = ts.day
    # pylint: disable=broad-exception-caught
    except Exception as e:
        (year, month, day, ts) = (None, None, None, None)
        report(e)

    return (year, month, day, ts)


def person_name_rules(settings):
    """Compile optional ordered regex substitutions before scanning."""
    try:
        rules = settings.get("PERSON_NAME_RULES", [[r"\s+&\s+", "&", False]])
        if not isinstance(rules, list):
            raise ValueError
        compiled = []
        for pattern, replacement, ignore_case in rules:
            if not isinstance(pattern, str) or not isinstance(replacement, str) or type(ignore_case) is not bool:
                raise ValueError
            regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            regex.sub(replacement, "")  # Validate replacement syntax before scanning.
            compiled.append((regex, replacement))
        return compiled
    except (ValueError, TypeError, re.error, IndexError, SyntaxError):
        raise ConfigurationError("Invalid PERSON_NAME_RULES") from None


def normalize_person_name(name, rules):
    for pattern, replacement in rules:
        name = pattern.sub(replacement, name)
    return name


def scan_person_names(xmp, name_rules):
    """Return sorted, unique normalized names from eligible XMP subjects."""
    return sorted(
        {
            normalize_person_name(x[1], name_rules)
            for x in xmp.get("http://purl.org/dc/elements/1.1/", [])
            if (
                re.match(r".*subject\[.*", x[0])
                and x[1] != "Photo Stream"
                and x[1] != "People"
                and not re.search("ignore", x[1], re.IGNORECASE)
            )
        }
    )
