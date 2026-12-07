"""Optional local YuNet detection for periodic catalog scans."""
from collections import Counter
from contextlib import closing, nullcontext
from hashlib import file_digest
import json
from pathlib import Path

from PIL import Image
from .image_processing import orient_photo


class FaceDetectorError(OSError):
    """The optional detector could not run."""


class YuNetDetector:
    """Return normalized, high-confidence face boxes in oriented photo space."""

    def __init__(self, model, side=640):
        try:
            import cv2
            import numpy
        except ImportError as error:
            raise OSError("Install OpenCV with FaceDetectorYN and NumPy to scan faces.") from error
        self.cv2, self.numpy, self.side = cv2, numpy, side
        cv2.setNumThreads(1)
        try:
            self.detector = cv2.FaceDetectorYN.create(str(model), "", (side, side), .85, .3, 256)
        except (AttributeError, cv2.error) as error:
            raise OSError(f"Could not load the YuNet face model at {model}.") from error

    def __call__(self, photo):
        photo.thumbnail((self.side, self.side))
        width, height = photo.size
        with Image.new("RGB", (self.side, self.side)) as canvas:
            canvas.paste(photo)
            bgr = self.cv2.cvtColor(self.numpy.asarray(canvas), self.cv2.COLOR_RGB2BGR)
        try:
            _, faces = self.detector.detect(bgr)
        except self.cv2.error as error:
            raise FaceDetectorError("YuNet inference failed.") from error
        boxes = []
        if faces is not None:
            for x, y, w, h, *_ in faces.tolist():
                left, top = max(0, x / width), max(0, y / height)
                right, bottom = min(1, (x + w) / width), min(1, (y + h) / height)
                if left < right and top < bottom:
                    boxes.append((left, top, right, bottom))
        return boxes


def inspect_faces(filename, rotation, mirror, detector):
    """Detect faces using the same EXIF and manual orientation as playback."""
    with Image.open(filename) as photo:
        oriented = orient_photo(photo, rotation, mirror)
        with (nullcontext() if oriented is photo else closing(oriented)):
            return detector(oriented)


def scan_face_batch(connection, local_dir, model, limit, file_stamp):
    """Store a bounded batch for the current file, orientation and model."""
    if limit < 1:
        raise ValueError("FACE_SCAN_LIMIT must be positive.")
    with open(model, "rb") as stream:
        version = file_digest(stream, "sha256").hexdigest()
    rows = connection.fetchall(
        """SELECT id,path,rotation,rotation_mirror,dimensions_file_stamp,
                  json_array(dimensions_file_stamp,rotation,rotation_mirror,?) AS scan_key
           FROM pictures WHERE show=1 AND dimensions_file_stamp IS NOT NULL
           AND face_scan_key IS NOT json_array(dimensions_file_stamp,rotation,rotation_mirror,?)
           ORDER BY id LIMIT ?""",
        (version, version, limit),
    )
    counts = Counter()
    if not rows:
        return counts
    detector = YuNetDetector(model)
    updates = []
    for row in rows:
        path = Path(row["path"])
        if path.is_absolute() or ".." in path.parts:
            continue
        filename = Path(local_dir) / path
        stamp = row["dimensions_file_stamp"]
        try:
            if file_stamp(filename) != stamp:
                continue
            try:
                # Record unusable images for this revision without retrying every night.
                boxes = inspect_faces(filename, row["rotation"], row["rotation_mirror"], detector)
            except FaceDetectorError:
                raise
            except (OSError, Image.DecompressionBombError, SyntaxError, ValueError):
                boxes, result = [], "unreadable"
            else:
                result = "with_faces" if boxes else "without_faces"
            if file_stamp(filename) != stamp:
                continue
        except (FileNotFoundError, PermissionError):
            continue
        counts[result] += 1
        bounds = None
        if boxes:
            left, top, right, bottom = zip(*boxes)
            bounds = json.dumps([min(left), min(top), max(right), max(bottom)])
        updates.append((row["scan_key"], bounds, row["id"], row["path"], stamp,
                        row["rotation"], row["rotation_mirror"]))
    if updates:
        connection.commit(
            """UPDATE pictures SET face_scan_key=?, face_bounds=?
               WHERE id=? AND path=? AND dimensions_file_stamp IS ? AND rotation IS ? AND rotation_mirror IS ?""",
            updates, many=True,
        )
    return counts
