"""Explicit, resumable OCR and YuNet backfill on a host's local catalog."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import time

from PIL import Image

from . import detection_bulk as bulk
from .detection_cache import decode_detection, fingerprint_photo, local_binding
from .detection_transfer import _photo, classify_entry, text_recipe
from .face_detection_transfer import classify_face_entry, face_recipe
from .face_scan import FaceDetectorError, YuNetDetector
from .image_processing import read_photo_dimensions
from .sync_delivery import _transaction
from .text_review import inspect_photo


def ocr_setup(executable, language):
    """Identify the actual engine and language files; refuse an ambiguous recipe."""
    executable = shutil.which(executable)
    if executable is None:
        raise OSError('Tesseract executable is unavailable')
    executable = Path(executable).resolve(strict=True)
    version = subprocess.check_output([str(executable), '--version'], timeout=15, text=True)
    lines = subprocess.check_output([str(executable), '--list-langs'], timeout=15, text=True).splitlines()
    match = re.fullmatch(r'List of available languages in "(.+)" \([0-9]+\):', lines[0]) if lines else None
    if match is None:
        raise OSError('Cannot identify Tesseract language directory')
    languages = language.split('+')
    if any(not re.fullmatch(r'[A-Za-z0-9_/-]+', name) or name not in lines[1:]
           or name.startswith('/') or '..' in name.split('/') for name in languages):
        raise OSError('Configured Tesseract languages are unavailable or invalid')
    directory = Path(match[1]).resolve(strict=True)
    files = [executable] + [directory / (name + '.traineddata') for name in languages]
    identities = [fingerprint_photo(path) for path in files]
    identity = json.dumps([version, *[value.sha256 for value in identities]], separators=(',', ':'))
    return str(executable), text_recipe(language, identity), files, identities


def _stamp_matches(path, identity):
    observed = path.stat()
    return identity.local_stamp == f'{observed.st_mtime_ns}:{observed.st_ctime_ns}:{observed.st_size}'


def classifiers(executable, language, model):
    executable, text_id, files, identities = ocr_setup(executable, language)
    model = Path(model).resolve(strict=True)
    model_identity = fingerprint_photo(model)
    detector = YuNetDetector(model)
    if fingerprint_photo(model) != model_identity:
        raise OSError('YuNet model changed during loading')
    model_hash = model_identity.sha256

    def text_classify(root, row):
        def inspect(root, row):
            return inspect_photo(root, row, executable, language)['decision']
        if not all(_stamp_matches(path, identity) for path, identity in zip(files, identities)):
            raise OSError('OCR engine or language data changed; restart analysis')
        try:
            entry = classify_entry(root, row, text_id, inspect)
        except OSError:
            entry = None
        if not all(_stamp_matches(path, identity) for path, identity in zip(files, identities)):
            raise OSError('OCR engine or language data changed during analysis')
        return entry

    def face_classify(root, row):
        try:
            return classify_face_entry(root, row, model_hash, detector)
        except FaceDetectorError:
            raise
        except (OSError, Image.DecompressionBombError, SyntaxError):
            return None

    return text_id, model_hash, text_classify, face_classify


def _catalog_row(catalog, path):
    row = catalog.execute('''SELECT id,rotation,rotation_mirror,width,height,dimensions_file_stamp,
        text_only,text_scan_stamp,face_scan_key,face_bounds FROM pictures WHERE path=? AND show=1''',
                          (path,)).fetchone()
    return None if row is None else tuple(row)


def apply_pair(catalog, root, path, text, face, text_id, model_hash):
    """Apply two freshly validated results and raw dimensions atomically.

    No manual metadata, sync tables, or photo bytes are changed. Unlike the
    peer importer, a deliberate fresh local reanalysis may supersede earlier
    automatic results. A photo that cannot be read remains eligible for retry.
    """
    if text['kind'] != 'text' or face['kind'] != 'face':
        raise ValueError('Wrong detection kinds')
    row = _catalog_row(catalog, path)
    if row is None:
        return 'missing'
    try:
        photo = _photo(root, path)
        identity = fingerprint_photo(photo)
        text_bound = local_binding(text, identity, row[1], row[2], text_id)
        face_bound = local_binding(face, identity, row[1], row[2], face_recipe(model_hash))
        if text_bound is None or face_bound is None:
            return 'stale'
        dimensions = read_photo_dimensions(photo)
        if dimensions is None or not _stamp_matches(photo, identity):
            return 'unavailable'
    except (OSError, ValueError):
        return 'unavailable'
    stamp, flag = text_bound
    _, bounds = face_bound
    key = catalog.execute('SELECT json_array(?,?,?,?)', (stamp, row[1], row[2], model_hash)).fetchone()[0]
    values = (*dimensions, stamp, int(flag), stamp, key, None if bounds is None else json.dumps(bounds))
    if row[3:] == values:
        return 'duplicate'
    with _transaction(catalog):
        if _catalog_row(catalog, path) != row:
            return 'changed'
        try:
            if not _stamp_matches(_photo(root, path), identity):
                return 'changed'
        except (OSError, ValueError):
            return 'unavailable'
        catalog.execute('''UPDATE pictures SET width=?,height=?,dimensions_file_stamp=?,
            text_only=?,text_scan_stamp=?,face_scan_key=?,face_bounds=? WHERE id=?''', (*values, row[0]))
    return 'applied'


def apply_ready(catalog, checkpoint, root, text_id, model_hash, limit, *, report=lambda _: None):
    """Resume applying completed pairs, without redoing detector work."""
    rows = list(checkpoint.execute('''SELECT t.path,t.record,f.record FROM bulk_detection t
        JOIN bulk_detection f ON t.path=f.path WHERE t.kind='text' AND f.kind='face'
        AND t.recipe=? AND f.recipe=? AND t.record IS NOT NULL AND f.record IS NOT NULL
        ORDER BY f.attempt,t.path''', (text_id, face_recipe(model_hash))))
    counts = Counter()
    start = time.monotonic()
    for index, (path, text, face) in enumerate(rows, 1):
        text, face = decode_detection(text), decode_detection(face)
        status = apply_pair(catalog, root, path, text, face, text_id, model_hash)
        counts[status] += 1
        if status in ('applied', 'duplicate'):
            counts['with_faces'] += int(face['value'] is not None)
            counts['text_only'] += int(text['value'])
        if index % 100 == 0:
            report(f'Local catalog: checked={index}/{len(rows)}; {dict(counts)}; elapsed={time.monotonic()-start:.2f}s')
        if counts['applied'] >= limit:
            break
    return dict(counts)


def run(catalog, checkpoint, root, model, executable, language, limit, apply=False, report=print):
    """Scan at most limit pending photos per detector, optionally apply pairs."""
    text_id, model_hash, text_classify, face_classify = classifiers(executable, language, model)
    report(f'OCR recipe: {text_id}; YuNet SHA256: {model_hash}')
    results = {}
    interval = 100 if limit > 1000 else 10
    for kind, recipe, classifier in [('text', text_id, text_classify),
                                      ('face', face_recipe(model_hash), face_classify)]:
        start = time.monotonic()
        def progress(kind, counts):
            if counts['attempted'] % interval == 0:
                report(f'{kind}: {counts}; elapsed={time.monotonic()-start:.2f}s')
        results[kind] = bulk.run_batch(catalog, checkpoint, root, kind, recipe, classifier, limit, progress=progress)
        report(f'{kind} complete: {results[kind]}; elapsed={time.monotonic()-start:.2f}s')
    if apply:
        start = time.monotonic()
        results['catalog'] = apply_ready(catalog, checkpoint, root, text_id, model_hash, limit, report=report)
        report(f'Local catalog complete: {results["catalog"]}; elapsed={time.monotonic()-start:.2f}s')
    return results


def _private_directory(path, filesystem_type, local_types):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or filesystem_type(path) not in local_types):
        raise ValueError('Detection state must be private and on a local filesystem')
    return path


def _checkpoint_path(directory):
    path = directory / 'checkpoint.db'
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ValueError('Unsafe detection checkpoint file')
    finally:
        os.close(fd)
    return path


def main(repository, argv=None):
    """Only explicit CLI invocation runs production analysis; no cron edits."""
    from .configuration import load_config
    from .sync_worker import filesystem_type, _LOCAL_FILESYSTEMS
    from picturesDB5 import scanner_process_lock
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=100, help='Pending attempts per detector (default 100)')
    parser.add_argument('--apply', action='store_true', help='Apply completed pairs to the local catalog')
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 50000:
        parser.error('--limit must be between 1 and 50000')
    host = socket.gethostname()
    settings = load_config(repository / 'picturesDB5.py', host, ('FRAME_DB', 'LOCAL_DIR'))[host]
    database = Path(settings['FRAME_DB']).expanduser().resolve(strict=True)
    root = Path(settings['LOCAL_DIR']).expanduser().resolve(strict=True)
    if not database.is_file() or filesystem_type(database) not in _LOCAL_FILESYSTEMS or not root.is_dir():
        raise ValueError('Existing local catalog and photo directory required')
    model = settings.get('FACE_SCAN_MODEL')
    if not model:
        raise ValueError('Configure FACE_SCAN_MODEL in picturesDB5.ini')
    model = repository / Path(model).expanduser()
    state = Path(os.environ.get('XDG_STATE_HOME') or Path.home()/'.local/state')
    catalog_key = hashlib.sha256(os.fsencode(database)).hexdigest()[:24]
    with scanner_process_lock(database) as acquired:
        if not acquired:
            raise RuntimeError('Scanner already running; no changes made')
        directory = _private_directory(state/'picture-frame'/'detection'/catalog_key, filesystem_type, _LOCAL_FILESYSTEMS)
        checkpoint = _checkpoint_path(directory)
        print(f'Host: {host}; checkpoint: {checkpoint}; limit per detector: {args.limit}; apply: {args.apply}', flush=True)
        mode = 'rw' if args.apply else 'ro'
        with closing(sqlite3.connect(database.as_uri()+f'?mode={mode}', uri=True, isolation_level=None, timeout=1)) as catalog, \
                closing(sqlite3.connect(checkpoint, isolation_level=None, timeout=1)) as cache:
            run(catalog, cache, root, model, settings.get('TEXT_OCR_EXECUTABLE', 'tesseract'),
                settings.get('TEXT_SCAN_LANGUAGE', 'eng'), args.limit, args.apply,
                report=lambda message: print(message, flush=True))
    return 0
