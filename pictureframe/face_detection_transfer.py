"""Portable face results, using receiver-local scanner cache keys."""
import json
import re

from .detection_cache import fingerprint_photo, local_binding, make_detection, recipe_id, validate_detection
from .detection_transfer import _entry, _photo
from .face_scan import inspect_faces
from .sync_delivery import _transaction


def face_recipe(model_sha256):
    """Identity of the existing 640px YuNet/group-box algorithm and model."""
    if not isinstance(model_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', model_sha256):
        raise ValueError('Invalid YuNet model digest')
    return recipe_id('face', {'algorithm': 'yunet-group-v1', 'model': model_sha256,
                              'side': 640, 'score': .85, 'nms': .3, 'top_k': 256})


def classify_face_entry(root, row, model_sha256, detector):
    """Run the existing oriented detector; failures propagate, not no-face results.

    Caller must use a verified model and the default 640px detector settings.
    """
    recipe = face_recipe(model_sha256)
    photo = _photo(root, row['path'])
    before = fingerprint_photo(photo)
    boxes = inspect_faces(photo, row['rotation'], row['rotation_mirror'], detector)
    if fingerprint_photo(_photo(root, row['path'])) != before:
        raise OSError('Photo changed during face detection')
    if not isinstance(boxes, (list, tuple)):
        raise ValueError("Detector did not return a sequence of face boxes")
    bounds = None
    if boxes:
        # Validate individual results before taking their union.
        for box in boxes:
            make_detection('face', before, row['rotation'], row['rotation_mirror'], recipe, box)
            if box is None:
                raise ValueError('Missing individual face box')
        left, top, right, bottom = zip(*boxes)
        bounds = [min(left), min(top), max(right), max(bottom)]
    return {'path': row['path'], 'detection': make_detection(
        'face', before, row['rotation'], row['rotation_mirror'], recipe, bounds)}


def _row(connection, path):
    result = connection.execute('''SELECT id,rotation,rotation_mirror,dimensions_file_stamp,
        face_scan_key,face_bounds FROM pictures WHERE path=?''', (path,)).fetchone()
    return None if result is None else tuple(result)


def apply_face_entry(connection, root, entry, model_sha256):
    """Apply to a caller-validated local catalog under the scanner lock.

    Preserve current conflicting local results. A completed negative result
    has a non-null scan key and a SQL NULL bounds field. The local scan key
    matches the existing scanner's json_array representation exactly.
    """
    _entry(entry, 'face')
    recipe = face_recipe(model_sha256)
    if connection.in_transaction:
        raise ValueError('Face import requires an idle connection')
    path, record = entry['path'], entry['detection']
    row = _row(connection, path)
    if row is None:
        return 'missing'
    try:
        fingerprint = fingerprint_photo(_photo(root, path))
    except (OSError, ValueError):
        return 'unavailable'
    bound = local_binding(record, fingerprint, row[1], row[2], recipe)
    if bound is None or bound[0] != row[3]:
        return 'stale'
    stamp, value = bound
    key = connection.execute('SELECT json_array(?,?,?,?)',
                             (stamp, row[1], row[2], model_sha256)).fetchone()[0]
    with _transaction(connection):
        current = _row(connection, path)
        try:
            observed = _photo(root, path).stat()
        except (OSError, ValueError):
            return 'unavailable'
        actual = f'{observed.st_mtime_ns}:{observed.st_ctime_ns}:{observed.st_size}'
        if current != row or actual != stamp:
            return 'changed'
        if row[4] == key:
            try:
                previous = None if row[5] is None else json.loads(row[5])
                validate_detection(dict(record, value=previous))
            except (ValueError, TypeError, RecursionError):
                return 'conflict'
            return 'duplicate' if previous == value else 'conflict'
        connection.execute('UPDATE pictures SET face_scan_key=?,face_bounds=? WHERE id=?',
                           (key, None if value is None else json.dumps(value), row[0]))
    return 'applied'
