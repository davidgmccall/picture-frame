"""Immutable, versioned photo metadata transfer messages (not yet activated)."""
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
import uuid

VERSION = 1
MAX_BYTES = 64 * 1024
NAME_PATTERN = re.compile(r'pf-update-v[12]-([0-9a-f]{32})-([0-9a-f]{64})\.json\Z')
_HOST_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,252}\Z')
_FIELDS = {'version', 'id', 'sender', 'recipient', 'catalog', 'created_ns', 'path', 'changes'}


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True,
                      separators=(',', ':')).encode('ascii')


def _validate(body):
    if not isinstance(body, dict) or type(body.get('version')) is not int or body['version'] not in (1, 2):
        raise ValueError('Unsupported message version')
    expected = _FIELDS if body['version'] == 1 else _FIELDS | {'logical_clock', 'event_id'}
    if set(body) != expected:
        raise ValueError('Unexpected message fields')
    if body['version'] == 2:
        clock, event = body['logical_clock'], body['event_id']
        if type(clock) is not int or not 0 < clock < 2**63 - 1:
            raise ValueError('Invalid logical clock')
        if not isinstance(event, str) or not re.fullmatch(r'[0-9a-f]{32}', event) or uuid.UUID(hex=event).version != 4:
            raise ValueError('Invalid event ID')
    identifier = body['id']
    if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f]{32}', identifier):
        raise ValueError('Invalid message ID')
    if uuid.UUID(hex=identifier).version != 4:
        raise ValueError('Message ID is not UUID4')
    for key in ('sender', 'recipient'):
        if not isinstance(body[key], str) or not _HOST_PATTERN.fullmatch(body[key]):
            raise ValueError(f'Invalid {key}')
    if body['sender'] == body['recipient']:
        raise ValueError('Sender and recipient must differ')
    catalog = body['catalog']
    if (not isinstance(catalog, str) or not catalog.endswith('.db') or
            catalog in ('.db', '..db') or '/' in catalog or '\\' in catalog or
            '\x00' in catalog or len(catalog) > 255):
        raise ValueError('Invalid catalog basename')
    stamp = body['created_ns']
    if type(stamp) is not int or not 0 < stamp < 2**63:
        raise ValueError('Invalid creation timestamp')
    path = body['path']
    if (not isinstance(path, str) or not path or '\x00' in path or
            PurePosixPath(path).is_absolute() or
            any(part in ('', '.', '..') for part in path.split('/'))):
        raise ValueError('Invalid relative photo path')
    changes = body['changes']
    if not isinstance(changes, dict) or not changes or not set(changes) <= {'rotation', 'rotation_mirror', 'show', 'keep_text'}:
        raise ValueError('Unsupported metadata changes')
    if ('rotation' in changes) != ('rotation_mirror' in changes):
        raise ValueError('Rotation and mirror must be specified together')
    if 'rotation' in changes:
        if type(changes['rotation']) is not int or changes['rotation'] not in (-90, 0, 90, 180, 270, -180, -270):
            raise ValueError('Invalid rotation')
        if changes['rotation_mirror'] is not None and type(changes['rotation_mirror']) is not bool:
            raise ValueError('Invalid mirror value')
    if 'show' in changes and type(changes['show']) is not bool:
        raise ValueError('Invalid visibility')
    if 'keep_text' in changes and changes['keep_text'] is not True:
        raise ValueError('Text keep must be true')


def _encode(body):
    _validate(body)
    digest = hashlib.sha256(_canonical(body)).hexdigest()
    data = _canonical({'body': body, 'sha256': digest}) + b'\n'
    if len(data) > MAX_BYTES:
        raise ValueError('Message exceeds size limit')
    return data


def new_message(*, sender, recipient, catalog, path, changes, logical_clock=None, event_id=None):
    """Return immutable bytes; retain these exact bytes for a retry."""
    body = dict(version=VERSION, id=uuid.uuid4().hex, sender=sender,
                recipient=recipient, catalog=catalog, created_ns=time.time_ns(),
                path=path, changes=changes)
    if logical_clock is not None or event_id is not None:
        body.update(version=2, logical_clock=logical_clock,
                    event_id=uuid.uuid4().hex if event_id is None else event_id)
    return _encode(body)


def decode_message(data):
    """Validate schema, size, checksum and canonical encoding before use."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ValueError('Invalid message size or type')
    try:
        envelope = json.loads(data)
        if not isinstance(envelope, dict) or set(envelope) != {'body', 'sha256'}:
            raise ValueError('Unexpected message envelope')
        body = envelope['body']
        digest = envelope['sha256']
        _validate(body)
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('Invalid checksum')
        if not hmac.compare_digest(digest, hashlib.sha256(_canonical(body)).hexdigest()):
            raise ValueError('Message checksum mismatch')
        if data != _encode(body):
            raise ValueError('Noncanonical message encoding')
        return body
    except (UnicodeError, RecursionError, TypeError) as exc:
        raise ValueError('Invalid message encoding') from exc


def message_name(data):
    body = decode_message(data)
    return f"pf-update-v{body['version']}-{body['id']}-{hashlib.sha256(data).hexdigest()}.json"


def _read_bounded(path):
    with Path(path).open('rb') as stream:
        return stream.read(MAX_BYTES + 1)


def read_message(path):
    """Read only final, correctly named messages; never read a .part file."""
    path = Path(path)
    if not NAME_PATTERN.fullmatch(path.name):
        raise ValueError('Not a published message filename')
    data = _read_bounded(path)
    if message_name(data) != path.name:
        raise ValueError('Message filename does not match content')
    return decode_message(data)


def publish_message(directory, data):
    """Publish complete bytes to an existing transfer directory.

    Content-addressed filenames ensure different payloads never share a target
    (assuming SHA-256 collision resistance). A retry uses the identical name.
    Success here means local filesystem publication, not Dropbox delivery.
    """
    name = message_name(data)
    directory = Path(directory)
    destination = directory / name
    if destination.exists():
        if _read_bounded(destination) != data:
            raise ValueError('Existing message has unexpected content')
        return destination
    fd, temporary = tempfile.mkstemp(prefix='.pf-update-', suffix='.part', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        # Recheck a racing retry. Across mounts this is not a distributed CAS;
        # all correct writers of this content-addressed name have identical bytes.
        if destination.exists():
            if _read_bounded(destination) != data:
                raise ValueError('Existing message has unexpected content')
        else:
            os.replace(temporary, destination)
        return destination
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
