"""Review likely text-only images without writing photo or catalog metadata."""
import csv
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from io import BytesIO, StringIO
import os
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess  # nosec B404 - local OCR, fixed argument vector

from PIL import Image

from .image_processing import apply_exif_orientation


def select_sample(rows, limit):
    """Stratify PNGs and other images to include likely screenshots and controls."""
    generator = random.Random(261)  # nosec B311 - repeatable sample selection
    pngs, others = [], []
    for row in rows:
        group = pngs if Path(row["path"]).suffix.lower() == ".png" else others
        group.append(row)
    generator.shuffle(pngs)
    generator.shuffle(others)
    png_count = min(len(pngs), max(limit // 2, limit - len(others)))
    return pngs[:png_count] + others[:limit - png_count]


def orient_photo(photo, rotation, mirror):
    """Apply the same catalog orientation precedence as the display."""
    if rotation == 0 and mirror is None:
        apply_exif_orientation(photo)
    oriented = photo.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirror else photo
    if rotation == 0:
        return oriented
    try:
        return oriented.rotate(rotation, expand=True)
    finally:
        if oriented is not photo:
            oriented.close()


def text_metrics(tsv, width, height, flat_background):
    """Summarize page-like text geometry without retaining recognized words."""
    words = []
    lines = set()
    for row in csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if not row["text"].strip() or float(row["conf"]) < 60:
            continue
        left, top = int(row["left"]), int(row["top"])
        right, bottom = left + int(row["width"]), top + int(row["height"])
        words.append((left, top, right, bottom))
        lines.add((row["block_num"], row["par_num"], row["line_num"]))
    area = width * height
    coverage = sum((right-left) * (bottom-top) for left, top, right, bottom in words) / area
    span = 0
    if words:
        span = ((max(word[2] for word in words) - min(word[0] for word in words))
                * (max(word[3] for word in words) - min(word[1] for word in words))) / area
    # A nearly uniform background is stronger evidence than text area for
    # sparse text cards. Require more coverage when the background varies.
    dense_page = coverage >= .025 and span >= .12 and flat_background >= .70
    sparse_text_card = coverage >= .012 and span >= .035 and flat_background >= .95
    candidate = len(words) >= 8 and len(lines) >= 2 and (dense_page or sparse_text_card)
    return {
        "decision": "candidate" if candidate else "keep",
        "words": len(words),
        "lines": len(lines),
        "word_coverage": round(coverage, 3),
        "text_span": round(span, 3),
        "flat_background": round(flat_background, 3),
    }


def _flat_background(image):
    with image.resize((64, 64)) as thumbnail:
        histogram = thumbnail.histogram()
    bins = [sum(histogram[index:index + 16]) for index in range(0, 256, 16)]
    return sum(sorted(bins, reverse=True)[:2]) / sum(histogram)


def inspect_photo(local_dir, row, executable, language):
    path = Path(row["path"])
    result = {"path": str(path), "rotation": row["rotation"],
              "rotation_mirror": row.get("rotation_mirror")}
    if path.is_absolute() or ".." in path.parts:
        return dict(result, decision="unreadable", reason="invalid relative path")
    try:
        with Image.open(local_dir / path) as photo:
            oriented = orient_photo(photo, result["rotation"], result["rotation_mirror"])
            with (nullcontext() if oriented is photo else closing(oriented)):
                oriented.thumbnail((1100, 1100))
                with oriented.convert("L") as gray:
                    width, height = gray.size
                    flat_background = _flat_background(gray)
                    with BytesIO() as encoded:
                        gray.save(encoded, format="PNG")
                        image = encoded.getvalue()
        ocr = subprocess.run(  # nosec B603 - resolved local Tesseract; no shell
            [executable, "stdin", "stdout", "-l", language, "--psm", "11", "tsv"],
            input=image, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"}, timeout=15, check=True,
        )
        return dict(result, **text_metrics(ocr.stdout.decode("utf-8", errors="replace"),
                                           width, height, flat_background))
    except (OSError, ValueError, KeyError, Image.DecompressionBombError, subprocess.SubprocessError) as error:
        return dict(result, decision="unreadable", reason=type(error).__name__)


def review_catalog(database, local_dir, limit, language):
    executable = shutil.which("tesseract")
    if executable is None:
        raise OSError("Install Tesseract on the scanner host to review text-only photos.")
    local_dir = Path(local_dir).resolve(strict=True)
    uri = Path(database).resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        columns = {column["name"] for column in connection.execute("PRAGMA table_info(pictures)")}
        fields = "path, rotation, rotation_mirror" if "rotation_mirror" in columns else "path, rotation"
        rows = [dict(row) for row in connection.execute(
            f"SELECT {fields} FROM pictures WHERE show = 1 ORDER BY id"  # nosec B608 - fixed columns
        )]
    sample = select_sample(rows, limit)
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(lambda row: inspect_photo(local_dir, row, executable, language), sample))
    return {
        "catalog_rows": len(rows),
        "photo_root": str(local_dir),
        "sample_size": len(sample),
        "counts": dict(Counter(row["decision"] for row in results)),
        "images": results,
    }


def flag_catalog_rows(connection, local_dir, limit, language, file_stamp, *, paths=(), executable="tesseract"):
    """Classify a bounded batch and persist decisions for this file revision."""
    if limit < 1:
        raise OSError("TEXT_SCAN_LIMIT must be positive.")
    executable = shutil.which(executable)
    if executable is None:
        raise OSError("Tesseract is unavailable on this scanner host.")
    try:
        languages = subprocess.check_output([executable, "--list-langs"], text=True, timeout=15)  # nosec B603
    except subprocess.SubprocessError as error:
        raise OSError("Could not read installed Tesseract languages.") from error
    if any(code not in languages.splitlines()[1:] for code in language.split("+")):
        raise OSError(f"Tesseract language data is unavailable for {language}.")
    local_dir = Path(local_dir)
    query = (
        "SELECT id,path,rotation,rotation_mirror,dimensions_file_stamp FROM pictures "
        "WHERE show=1 AND dimensions_file_stamp IS NOT NULL "
        "AND text_scan_stamp IS NOT dimensions_file_stamp "
    )
    if paths:
        query += "AND path IN (" + ",".join("?" for _ in paths) + ") "
    query += "ORDER BY lower(path) LIKE '%.png' DESC, id LIMIT ?"
    rows = [dict(row) for row in connection.fetchall(query, (*paths, limit))]

    def classify(row):
        filename = local_dir / row["path"]
        stamp = row["dimensions_file_stamp"]
        try:
            if file_stamp(filename) != stamp:
                return "changed", None
            result = inspect_photo(local_dir, row, executable, language)
            if file_stamp(filename) != stamp:
                return "changed", None
        except OSError:
            return "unavailable", None
        decision = result["decision"]
        flag = None if decision == "unreadable" else int(decision == "candidate")
        return decision, (flag, stamp, row["id"], row["path"], stamp)

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(classify, rows))
    updates = [update for _, update in results if update is not None]
    if updates:
        connection.commit(
            "UPDATE pictures SET text_only=?, text_scan_stamp=? "
            "WHERE id=? AND path=? AND dimensions_file_stamp IS ?",
            updates, many=True,
        )
    return dict(Counter(decision for decision, _ in results))
