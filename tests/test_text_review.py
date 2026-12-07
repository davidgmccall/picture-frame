"""Tests for the scanner's read-only OCR review."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image
from pictureframe import text_review


def page_text():
    header = "block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext"
    words = [f"1\t1\t{line}\t{40 + word * 100}\t{40 + line * 110}\t85\t40\t92\tprivate"
             for line in range(3) for word in range(5)]
    return "\n".join([header, *words])


class TextReviewTests(TestCase):
    def test_candidate_requires_page_like_text_and_background(self):
        tsv = page_text()
        self.assertEqual(text_review.text_metrics(tsv, 600, 500, .85)["decision"], "candidate")
        self.assertEqual(text_review.text_metrics(tsv, 600, 500, .55)["decision"], "keep")
        self.assertEqual(text_review.text_metrics(tsv.replace("92", "20"), 600, 500, .85)["words"], 0)

    def test_small_text_block_requires_a_nearly_uniform_background(self):
        header = page_text().splitlines()[0]
        words = [f"1\t1\t{line}\t{20 + word * 30}\t{20 + line * 35}\t25\t12\t92\ttext"
                 for line in range(3) for word in range(4)]
        tsv = "\n".join([header, *words])
        self.assertEqual(text_review.text_metrics(tsv, 600, 400, .98)["decision"], "candidate")
        self.assertEqual(text_review.text_metrics(tsv, 600, 400, .83)["decision"], "keep")

    def test_review_uses_legacy_catalog_read_only_and_preserves_visibility(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "pictures.db"
            db = sqlite3.connect(catalog)
            with db:
                db.execute("CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT,rotation INTEGER,show INTEGER)")
                db.executemany("INSERT INTO pictures VALUES (?,?,0,?)",
                               [(1, "page.png", 1), (2, "missing.jpg", 1), (3, "hidden.png", 0)])
            db.close()
            original_catalog = catalog.read_bytes()
            with Image.new("RGB", (600, 500), "white") as photo:
                photo.save(root / "page.png")
            original_photo = (root / "page.png").read_bytes()
            with patch.object(text_review.shutil, "which", return_value="/usr/bin/tesseract"), patch.object(
                text_review.subprocess, "run",
            ) as run:
                run.return_value.stdout = page_text().encode()
                result = text_review.review_catalog(catalog, root, 2, "eng")
            self.assertEqual(result["counts"], {"candidate": 1, "unreadable": 1})
            self.assertEqual(result["images"][0]["path"], "page.png")
            self.assertNotIn("private", str(result))
            self.assertEqual(catalog.read_bytes(), original_catalog)
            self.assertEqual((root / "page.png").read_bytes(), original_photo)
            run.assert_called_once()

    def test_sample_includes_both_file_groups_and_is_reproducible(self):
        rows = [{"path": filename} for filename in ("a.png", "b.png", "c.jpg", "d.heic")]
        sample = text_review.select_sample(rows, 2)
        self.assertEqual(sample, text_review.select_sample(rows, 2))
        self.assertTrue(sample[0]["path"].endswith(".png"))
        self.assertFalse(sample[1]["path"].endswith(".png"))

    def test_catalog_flags_only_exclude_current_file_revisions(self):
        import picturesDB5 as scanner
        from pictureframe.photo_queries import eligible_offset_queries

        with TemporaryDirectory() as directory:
            root = Path(directory)
            photo_path = root / "page.png"
            with Image.new("RGB", (600, 500), "white") as photo:
                photo.save(photo_path)
            catalog = root / "pictures.db"
            stamp = scanner._dimension_file_stamp(photo_path)
            with sqlite3.connect(catalog) as db:
                db.execute(
                    "CREATE TABLE pictures(id INTEGER PRIMARY KEY, path TEXT, rotation INTEGER, "
                    "rotation_mirror INTEGER, show INTEGER, lastShownTS TEXT, timestamp TEXT, "
                    "dimensions_file_stamp TEXT, text_only INTEGER, text_scan_stamp TEXT)"
                )
                db.execute(
                    "INSERT INTO pictures VALUES (1,'page.png',0,NULL,1,NULL,NULL,?,NULL,NULL)", (stamp,)
                )
                db.execute("CREATE TABLE text_keeps(path TEXT PRIMARY KEY)")
                db.row_factory = sqlite3.Row

                class Catalog:
                    def fetchall(self, query, params):
                        return db.execute(query, params).fetchall()

                    def commit(self, query, rows, *, many):
                        assert many
                        db.executemany(query, rows)

                with patch.object(text_review.shutil, "which", return_value="/private/tesseract") as which, patch.object(
                    text_review.subprocess, "check_output", return_value="Languages\neng\n",
                ), patch.object(text_review.subprocess, "run") as run:
                    run.return_value.stdout = page_text().encode()
                    result = text_review.flag_catalog_rows(
                        Catalog(), root, 48, "eng", scanner._dimension_file_stamp,
                        paths=("page.png",), executable="/private/tesseract",
                    )
                self.assertEqual(result, {"candidate": 1})
                which.assert_called_once_with("/private/tesseract")
                self.assertEqual(tuple(db.execute("SELECT show,text_only FROM pictures").fetchone()), (1, 1))
                default_count, _, default_params = eligible_offset_queries("9999-12-31", ())
                filter_count, _, filter_params = eligible_offset_queries("9999-12-31", (), skip_text_only=True)
                self.assertEqual(db.execute(default_count, default_params).fetchone()[0], 1)
                self.assertEqual(db.execute(filter_count, filter_params).fetchone()[0], 0)
                db.execute("UPDATE pictures SET dimensions_file_stamp='changed'")
                self.assertEqual(db.execute(filter_count, filter_params).fetchone()[0], 1)

    def test_scan_rejects_unavailable_engine_and_languages(self):
        from subprocess import CalledProcessError

        with self.assertRaisesRegex(OSError, "positive"):
            text_review.flag_catalog_rows(None, ".", 0, "eng", None)
        with patch.object(text_review.shutil, "which", return_value=None):
            with self.assertRaisesRegex(OSError, "unavailable"):
                text_review.flag_catalog_rows(None, ".", 1, "eng", None)
            with self.assertRaisesRegex(OSError, "Install Tesseract"):
                text_review.review_catalog(None, ".", 1, "eng")
        with patch.object(text_review.shutil, "which", return_value="/private/tesseract"), patch.object(
            text_review.subprocess, "check_output", side_effect=[CalledProcessError(1, "tesseract"), "Languages\nosd"],
        ):
            with self.assertRaisesRegex(OSError, "Could not read"):
                text_review.flag_catalog_rows(None, ".", 1, "eng", None)
            with self.assertRaisesRegex(OSError, "language data"):
                text_review.flag_catalog_rows(None, ".", 1, "eng", None)

    def test_cli_config_overrides_and_errors(self):
        from io import StringIO
        from test_support import load_database

        scanner = load_database()
        config = {scanner.HOSTNAME: {"FRAME_DB": "local.db", "LOCAL_DIR": "photos"}}
        with patch.object(scanner, "load_config", return_value=config), patch.object(
            text_review, "review_catalog", side_effect=[{}, {}, OSError("missing")],
        ) as review, patch("sys.stdout", new_callable=StringIO), patch("sys.stderr", new_callable=StringIO):
            self.assertEqual(scanner.review_text_main(["--review-text"]), 0)
            review.assert_called_with("local.db", "photos", 72, "eng")
            self.assertEqual(scanner.review_text_main(
                ["--review-text", "--catalog", "other.db", "--photo-root", "other", "--limit", "3"],
            ), 0)
            review.assert_called_with("other.db", "other", 3, "eng")
            self.assertEqual(scanner.review_text_main(["--review-text"]), 1)
            for args in (["--limit", "0"], ["--catalog", "other.db"]):
                with self.assertRaises(SystemExit):
                    scanner.review_text_main(["--review-text", *args])

    def test_ocr_orientation_and_invalid_paths(self):
        with Image.new("RGB", (10, 20)) as image:
            with text_review.orient_photo(image, 90, False) as rotated:
                self.assertEqual(rotated.size, (20, 10))
            with text_review.orient_photo(image, 90, True) as rotated:
                self.assertEqual(rotated.size, (20, 10))
        result = text_review.inspect_photo(Path("."), {"path": "../private.png", "rotation": 0}, "", "eng")
        self.assertEqual(result["reason"], "invalid relative path")

    def test_scan_does_not_write_results_for_changed_or_missing_images(self):
        from unittest.mock import Mock

        connection = Mock()
        connection.fetchall.return_value = [
            {"id": 1, "path": "before.png", "dimensions_file_stamp": "v1"},
            {"id": 2, "path": "during.png", "dimensions_file_stamp": "v1"},
            {"id": 3, "path": "missing.png", "dimensions_file_stamp": "v1"},
            {"id": 4, "path": "unreadable.png", "dimensions_file_stamp": "v1"},
        ]
        def stamp(path):
            if path.name == "missing.png":
                raise FileNotFoundError
            return versions[path.name]

        def inspect(_root, row, _executable, _language):
            if row["path"] == "during.png":
                versions[row["path"]] = "v2"
            return {"decision": "unreadable"}

        versions = {"before.png": "v2", "during.png": "v1", "unreadable.png": "v1"}
        with patch.object(text_review.shutil, "which", return_value="/private/tesseract"), patch.object(
            text_review.subprocess, "check_output", return_value="Languages\neng",
        ), patch.object(text_review, "inspect_photo", side_effect=inspect):
            self.assertEqual(text_review.flag_catalog_rows(connection, ".", 4, "eng", stamp),
                             {"changed": 2, "unavailable": 1, "unreadable": 1})
            self.assertEqual(connection.commit.call_args.args[1], [(None, "v1", 4, "unreadable.png", "v1")])
            connection.reset_mock()
            connection.fetchall.return_value = []
            self.assertEqual(text_review.flag_catalog_rows(connection, ".", 4, "eng", stamp), {})
            connection.commit.assert_not_called()

    def test_scanner_flags_local_catalog_without_importing_or_copying(self):
        from test_support import load_database

        scanner = load_database()
        with patch.object(scanner, "Connection") as connect, patch.object(
            text_review, "flag_catalog_rows", return_value={"keep": 1},
        ) as flag:
            result = scanner.flag_text_only_batch("catalog.db", "photos")
        self.assertEqual(result, {"keep": 1})
        connect.assert_called_once_with("catalog.db", copy=False, import_db=False)
        flag.assert_called_once_with(connect.return_value.__enter__.return_value, "photos", 48, "eng",
                                     scanner._dimension_file_stamp, paths=(), executable="tesseract")

    def test_text_review_navigates_ties_and_syncs_a_durable_keep(self):
        from test_support import load_database
        from pictureframe import photo_queries

        db = load_database()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = str(root / ".frame.dropbox.db")
            with db.Connection(catalog, copy=False, import_db=False) as connection:
                connection.commit(
                    "INSERT INTO pictures(path,timestamp,rotation,show,text_only,text_scan_stamp,dimensions_file_stamp) "
                    "VALUES (?,?,?,?,?,?,?)",
                    [("a.jpg", None, 90, 1, 1, "v1", "v1"),
                     ("b.jpg", None, 0, 1, 1, "v1", "v1"),
                     ("stale.jpg", None, 0, 1, 1, "v1", "v2"),
                     ("hidden.jpg", None, 0, 0, 1, "v1", "v1")], many=True,
                )
            db.toggle_review(photo_queries.TEXT_REVIEW)
            self.assertTrue(db.is_in_review())
            self.assertTrue(db.is_in_text_review())
            first = db.home(catalog, None)
            last = db.end(catalog, None)
            self.assertEqual((first["path"], last["path"]), ("b.jpg", "a.jpg"))
            self.assertEqual(db.next(catalog, first)["path"], last["path"])
            self.assertEqual(db.prior(catalog, last)["path"], first["path"])
            self.assertEqual(db.get_shown_index(catalog, last), 2)
            self.assertEqual(db.get_num_displayed(catalog, ("a.jpg",)), 1)
            kept = db.keep_text_photo(catalog, first["id"])
            self.assertEqual(kept["path"], "b.jpg")
            self.assertIsNone(db.keep_text_photo(catalog, first["id"]))
            self.assertEqual(db.get_num_displayed(catalog), 1)

            peer = root / "peer.frame.dropbox.db"
            with db.Connection(str(peer), copy=False, import_db=False) as connection:
                connection.execute("INSERT INTO pictures(path,rotation,show) VALUES ('b.jpg',180,0)")
            worker = db.update_import_dbs(str(root), (".frame.dropbox", ".db"), kept, keep_only=True)
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            inbox = root / "peer.frame.import.db"
            with db.Connection(str(peer), copy=False, import_db=False) as connection:
                db.merge_db(connection, str(inbox))
                self.assertEqual(connection.fetchone("SELECT path FROM text_keeps")[0], "b.jpg")
                self.assertEqual(tuple(connection.fetchone("SELECT rotation,show FROM pictures")), (180, 0))

            with db.Connection(catalog, copy=False, import_db=False) as connection:
                connection.execute("UPDATE pictures SET dimensions_file_stamp='v2',text_scan_stamp='v2' WHERE path='b.jpg'")
                sql, _, params = photo_queries.eligible_offset_queries("9999-12-31", (), skip_text_only=True)
                self.assertEqual(connection.fetchone(sql, params)[0], 2)
            db.toggle_review(photo_queries.TEXT_REVIEW)
            self.assertFalse(db.is_in_review())

    def test_import_matches_camera_uploads_aliases_in_both_directions(self):
        from test_support import load_database

        db = load_database()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for number, (local_prefix, incoming_prefix) in enumerate(
                (("Camera Uploads/", "CameraUploads/"), ("CameraUploads/", "Camera Uploads/"))
            ):
                with self.subTest(local=local_prefix):
                    local = str(root / f"local-{number}.db")
                    incoming = str(root / f"incoming-{number}.db")
                    target = local_prefix + "photo.jpg"
                    source = incoming_prefix + "photo.jpg"
                    fresh = incoming_prefix + "new.jpg"
                    with db.Connection(incoming, copy=False, import_db=False) as queued:
                        queued.commit("INSERT INTO pictures(path,rotation,show) VALUES (?,90,0)",
                                      [(source,), (fresh,)], many=True)
                        queued.execute("INSERT INTO text_keeps(path) VALUES (?)", (source,))
                    with db.Connection(local, copy=False, import_db=False) as catalog:
                        catalog.execute("INSERT INTO pictures(path,rotation,show) VALUES (?,0,1)", (target,))
                        db.merge_db(catalog, incoming)
                        self.assertEqual(tuple(catalog.fetchone(
                            "SELECT rotation,show FROM pictures WHERE path=?", (target,)
                        )), (90, 0))
                        self.assertIsNone(catalog.fetchone("SELECT path FROM pictures WHERE path=?", (source,)))
                        self.assertEqual(catalog.fetchone("SELECT path FROM text_keeps")[0], target)
                        self.assertIsNotNone(catalog.fetchone("SELECT path FROM pictures WHERE path=?", (fresh,)))
