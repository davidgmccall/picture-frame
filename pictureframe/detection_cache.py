"""Portable detection identity; no database or transport side effects."""
from dataclasses import dataclass
import hashlib
import json
import math
import os
import re
import stat


@dataclass(frozen=True)
class PhotoFingerprint:
    sha256: str
    local_stamp: str


def _identity(st):
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size


def fingerprint_photo(filename):
    """Hash stable photo bytes; reject replacement or mutation while reading.

    The local stamp matches the existing scanner's cache format. Never transfer
    that stamp to a peer: the same bytes can have different local timestamps.
    """
    fd = os.open(filename, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise OSError('Photo is not a regular file')
        before = _identity(opened)
        if _identity(os.stat(filename)) != before:
            raise OSError('Photo changed before hashing')
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if (_identity(os.fstat(stream.fileno())) != before
                or _identity(os.stat(filename)) != before):
            raise OSError('Photo changed while hashing')
    return PhotoFingerprint(digest, ':'.join(map(str, before[2:])))


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def recipe_id(kind, parameters):
    """Hash a caller-supplied versioned detector recipe (not local file paths)."""
    if kind not in ('text', 'face') or not isinstance(parameters, dict) or not parameters:
        raise ValueError('Invalid detection recipe')
    return hashlib.sha256(_canonical({'kind': kind, 'parameters': parameters})).hexdigest()


def validate_detection(record):
    """Validate the portable v1 record, including a completed negative result."""
    if not isinstance(record, dict) or set(record) != {
        'version', 'kind', 'sha256', 'rotation', 'mirror', 'recipe', 'value'
    }:
        raise ValueError('Invalid detection fields')
    if type(record['version']) is not int or record['version'] != 1:
        raise ValueError('Unsupported detection version')
    if not _digest(record['sha256']) or not _digest(record['recipe']):
        raise ValueError('Invalid content or recipe digest')
    rotation, mirror = record['rotation'], record['mirror']
    if type(rotation) is not int or rotation not in (-270, -180, -90, 0, 90, 180, 270):
        raise ValueError('Invalid rotation')
    # SQLite represents mirror flags as 0/1, normalize at construction.
    if mirror is not None and type(mirror) is not bool:
        raise ValueError('Invalid mirror')
    value = record['value']
    if record['kind'] == 'text':
        if type(value) is not bool:
            raise ValueError('Invalid text-only flag')
    elif record['kind'] == 'face':
        if value is not None:
            if (not isinstance(value, list) or len(value) != 4
                    or not all(type(n) in (int, float) and 0 <= n <= 1 and math.isfinite(n) for n in value)):
                raise ValueError('Invalid face bounds')
            left, top, right, bottom = value
            if not (left < right and top < bottom):
                raise ValueError('Empty face bounds')
    else:
        raise ValueError('Unknown detection kind')
    return record


def _mirror(value):
    if value is None:
        return None
    if type(value) not in (int, bool) or value not in (0, 1):
        raise ValueError('Invalid local mirror')
    return bool(value)


def make_detection(kind, fingerprint, rotation, mirror, recipe, value):
    """Construct a record without paths, local timestamps or OCR transcripts."""
    if kind == 'face' and isinstance(value, tuple):
        value = list(value)
    return validate_detection({'version': 1, 'kind': kind, 'sha256': fingerprint.sha256,
                               'rotation': rotation, 'mirror': _mirror(mirror),
                               'recipe': recipe, 'value': value})


def encode_detection(record):
    return _canonical(validate_detection(record)) + b'\n'


def decode_detection(data):
    """Accept bounded canonical records only; transport checksums are separate."""
    if not isinstance(data, bytes) or not 0 < len(data) <= 4096:
        raise ValueError('Invalid detection record size')
    try:
        record = validate_detection(json.loads(data))
    except (UnicodeError, RecursionError) as error:
        raise ValueError('Invalid detection encoding') from error
    if encode_detection(record) != data:
        raise ValueError('Noncanonical detection record')
    return record


def local_binding(record, fingerprint, rotation, mirror, recipe):
    """Return receiver-local stamp and result, or None for a stale result.

    The caller must supply a freshly verified fingerprint and recheck its stamp
    before committing. A returned (stamp, None) means completed no-face scan,
    whereas None means no applicable result. No SQL updates occur here.
    """
    validate_detection(record)
    if (record['sha256'], record['rotation'], record['mirror'], record['recipe']) != (
            fingerprint.sha256, rotation, _mirror(mirror), recipe):
        return None
    return fingerprint.local_stamp, record['value']
