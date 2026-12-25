"""Filesystem scan policy and lazy connection ownership (no database globals)."""

import fnmatch
import json
import os
import re
from contextlib import closing, contextmanager, nullcontext


def _raise_walk_error(error):
    raise error


def find_files(directory, pattern):
    if directory:
        for root, _dirs, files in os.walk(directory, followlinks=True, onerror=_raise_walk_error):
            for basename in files:
                if fnmatch.fnmatch(basename, pattern):
                    filename = os.path.join(root, basename)
                    yield filename


def load_legacy_settings(db_load_old_json, frame_file, exclude_file):
    old_json = {"doNotShow": {}, "rotate": {}}
    if db_load_old_json:
        with open(frame_file, encoding="utf-8") as frame_handle:
            old_json = json.load(frame_handle)

        with open(exclude_file, encoding="utf-8") as f:
            for line in f:
                old_json["doNotShow"][line.rstrip()] = True

    return old_json


def compile_scan_pattern(scan_exts):
    """Retain the legacy extension-regex interpretation."""
    scan_regexp_str = ""
    for ext in scan_exts:
        if scan_regexp_str:
            scan_regexp_str += "|"
        scan_regexp_str += re.sub(r"\.", r"\\.", ext)
    scan_regexp_str = ".*(" + scan_regexp_str + ")$"
    return re.compile(scan_regexp_str, re.IGNORECASE)


@contextmanager
def scan_connections(connect, imports_enabled):
    """Own a lazy shared connection; import-enabled opens remain caller-owned."""
    shared_db = None

    def scan_connection():
        nonlocal shared_db
        # Each import-enabled open checks for pending external updates.
        if imports_enabled():
            return connect()
        if shared_db is None:
            shared_db = connect()
        return nullcontext(shared_db)

    try:
        yield scan_connection
    finally:
        if shared_db is not None:
            shared_db.close()


_CAMERA_ALIASES = {'camerauploads', 'camera uploads'}


def camera_catalog(host, catalog):
    """Fence only Clevo's legacy Dropbox catalog, not the display catalogs."""
    return (host.split('.')[0] == 'clevo' and
            os.path.realpath(catalog) == os.path.realpath(
                os.path.expanduser('~/Pictures/.frame.dropbox.db')))


def camera_parts(path):
    """Return case-insensitive relative Camera Uploads path, or None."""
    parts = path.split('/')
    if parts[0].casefold() not in _CAMERA_ALIASES:
        return None
    if len(parts) < 2 or any(p in ('', '.', '..') or '\\' in p or '\x00' in p for p in parts):
        raise ValueError('Invalid Camera Uploads catalog path')
    return tuple(p.casefold() for p in parts[1:])


def camera_insert_allowed(conn, path):
    """Only for a new row, inside the scanner's BEGIN IMMEDIATE transaction.

    Never introduce a new top-level upload identity. Do not guess whether an
    organized file is a relocation of an existing root identity. An alias of
    an existing organized identity is also not a new photograph.
    """
    parts = camera_parts(path)
    if parts is None:
        return True
    if not conn.in_transaction:
        raise RuntimeError('Camera admission requires the scanner transaction')
    if len(parts) == 1:
        return False
    # The prefixes are ASCII; compare the remainder with Python casefold to
    # handle Unicode names consistently with the cloud planner. Only new
    # camera paths reach this query, not every scanned image.
    where = "path LIKE 'CameraUploads/%' OR path LIKE 'Camera Uploads/%'"
    with closing(conn.execute('SELECT path FROM pictures WHERE ' + where)) as cursor:
        for (existing,) in cursor:
            other = camera_parts(existing)
            if other == parts or other == (parts[-1],):
                return False
    # A path-only root override must not be bypassed by an inferred new row.
    with closing(conn.execute('SELECT path FROM text_keeps WHERE ' + where)) as cursor:
        for (existing,) in cursor:
            if camera_parts(existing) == (parts[-1],):
                return False
    return True
