"""Filesystem scan policy and lazy connection ownership (no database globals)."""

import fnmatch
import json
import os
import re
from contextlib import contextmanager, nullcontext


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
