"""Exercise orientation-aware cached detection and single-photo crop geometry."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from pictureframe import display_presentation, face_scan, face_zoom
from test_support import load_database


class FaceZoomTests(TestCase):
    def test_off_center_face_stays_in_crop_and_group_limits_growth(self):
        viewport = (800, 600)
        base, image = (800, 600), (1200, 900)
        self.assertEqual(face_zoom.face_crop(image, base, viewport, (.7, .2, .9, .5)),
                         (base, (0, 0, 1200, 900)))
        size, box = face_zoom.face_crop(image, (1600, 1200), viewport, (.7, .2, .9, .5))
        self.assertEqual(size, viewport)
        self.assertGreater(box[0], 300)
        self.assertLessEqual(box[0], 1200 * .7)
        self.assertGreaterEqual(box[2], 1200 * .9)
        grouped, group_box = face_zoom.face_crop(image, (1800, 1350), viewport, (.05, .2, .95, .8))
        self.assertEqual(grouped, viewport)
        self.assertEqual(group_box, (0, 0, 1200, 900))

    def test_batch_caches_oriented_results_and_invalidates_a_manual_rotation(self):
        db = load_database()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.db"
            photo_path = root / "photo.jpg"
            model = root / "model"
            model.write_bytes(b"test-model")
            with Image.new("RGB", (80, 40)) as photo:
                photo.getexif()[274] = 6
                photo.save(photo_path, exif=photo.getexif())
            stamp = db._dimension_file_stamp(photo_path)
            with db.Connection(str(catalog), copy=False, import_db=False) as connection:
                connection.execute(
                    "INSERT INTO pictures(path,rotation,show,dimensions_file_stamp) VALUES ('photo.jpg',0,1,?)",
                    (stamp,),
                )

            sizes = []
            def detect(photo):
                sizes.append(photo.size)
                return [(.1, .15, .4, .5), (.55, .2, .8, .45)]

            with patch.object(face_scan, "YuNetDetector", return_value=detect) as factory:
                self.assertEqual(db.scan_photo_faces(str(catalog), root, model, 1), {"with_faces": 1})
                self.assertEqual(db.scan_photo_faces(str(catalog), root, model, 1), {})
                self.assertEqual(sizes, [(40, 80)])
                factory.assert_called_once_with(model)
                stat = photo_path.stat()
                signature = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
                with db.Connection(str(catalog), copy=False, import_db=False) as connection:
                    row = connection.fetchone("SELECT * FROM pictures")
                    self.assertEqual(face_zoom.cached_face_bounds(row, signature), (.1, .15, .8, .5))
                    self.assertIsNone(face_zoom.cached_face_bounds(row, (0, *signature[1:])))
                    connection.execute("UPDATE pictures SET rotation_mirror=0")
                    self.assertIsNone(face_zoom.cached_face_bounds(connection.fetchone("SELECT * FROM pictures"), signature))
                self.assertEqual(db.scan_photo_faces(str(catalog), root, model, 1), {"with_faces": 1})
                self.assertEqual(sizes[-1], (80, 40))

    def test_invalid_cache_and_missing_faces_fall_back(self):
        signature = (1, 2, 3, 4)
        row = dict(rotation=0, rotation_mirror=None, face_scan_key=json.dumps(["1:2:3", 0, None, "model"]))
        self.assertIsNone(face_zoom.cached_face_bounds({}, signature))
        for value in (None, "garbage", "[-0.1,0,1,1]", "[0,0,1,NaN]"):
            self.assertIsNone(face_zoom.cached_face_bounds(dict(row, face_bounds=value), signature))
        resize, publish = Mock(return_value=True), Mock()
        kwargs = dict(collage={"count": -1, "numImages": 1}, resize=resize, publish=publish,
                      report_exception=Mock(), log_error=Mock())
        display_presentation.render_canvas_images(100, 50, 230, 130, images=[{}], **kwargs)
        resize.assert_called_once_with(230, 130, -1)
        resize.reset_mock()
        display_presentation.render_canvas_images(
            100, 50, 230, 130, images=[{"faceBounds": (.1, .1, .3, .3)}], **kwargs
        )
        resize.assert_called_once_with(230, 130, -1, face_viewport=(200, 100))

    def test_detector_normalizes_clips_and_ignores_padding_hits(self):
        import sys

        cv2, numpy = Mock(), Mock()
        cv2.error = RuntimeError
        network = cv2.FaceDetectorYN.create.return_value
        faces = Mock()
        faces.tolist.return_value = [[-8, 10, 48, 30], [10, 55, 5, 10]]
        network.detect.side_effect = [(1, faces), (1, None), RuntimeError("failed")]
        with patch.dict(sys.modules, {"cv2": cv2, "numpy": numpy}), Image.new("RGB", (80, 40)) as photo:
            detector = face_scan.YuNetDetector("model.onnx", side=80)
            self.assertEqual(detector(photo), [(0, .25, .5, 1)])
            self.assertEqual(detector(photo), [])
            with self.assertRaises(face_scan.FaceDetectorError):
                detector(photo)
            cv2.FaceDetectorYN.create.side_effect = RuntimeError("bad model")
            with self.assertRaisesRegex(OSError, "Could not load"):
                face_scan.YuNetDetector("bad.onnx")
        with patch.dict(sys.modules, {"cv2": None}), self.assertRaisesRegex(OSError, "Install OpenCV"):
            face_scan.YuNetDetector("model.onnx")

    def test_scan_records_unreadable_result_but_drops_replaced_files(self):
        db = load_database()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.db"
            model = root / "model"
            model.write_bytes(b"model")
            (root / "bad.jpg").write_bytes(b"unreadable")
            with Image.new("RGB", (40, 40)) as photo:
                photo.save(root / "no-face.jpg")
                photo.save(root / "changed.jpg")
            marker = root / "changed-at-detection"

            def detect(photo):
                if not marker.exists():
                    marker.touch()
                    (root / "changed.jpg").touch()
                return []

            with db.Connection(str(catalog), copy=False, import_db=False) as connection:
                for name in ("bad.jpg", "changed.jpg", "no-face.jpg", "missing.jpg", "../escape.jpg", "stale.jpg"):
                    path = root / name
                    stamp = db._dimension_file_stamp(path) if path.is_file() else "stale"
                    connection.execute(
                        "INSERT INTO pictures(path,rotation,show,dimensions_file_stamp) VALUES (?,0,1,?)",
                        (name, stamp),
                    )
                (root / "stale.jpg").write_bytes(b"new")
                with patch.object(face_scan, "YuNetDetector", return_value=detect):
                    self.assertEqual(face_scan.scan_face_batch(
                        connection, root, model, 12, db._dimension_file_stamp,
                    ), {"unreadable": 1, "without_faces": 1})
                cached = connection.fetchall("SELECT path FROM pictures WHERE face_scan_key IS NOT NULL ORDER BY path")
                self.assertEqual([row["path"] for row in cached], ["bad.jpg", "no-face.jpg"])
                with patch.object(face_scan, "YuNetDetector") as detector:
                    (root / "changed.jpg").unlink()
                    self.assertEqual(face_scan.scan_face_batch(
                        connection, root, model, 12, db._dimension_file_stamp,
                    ), {})
                    detector.assert_called_once()
                with self.assertRaisesRegex(ValueError, "positive"):
                    face_scan.scan_face_batch(connection, root, model, 0, db._dimension_file_stamp)

    def test_display_can_return_from_cropped_to_original_resize(self):
        from test_support import make_display

        _, display = make_display()
        with Image.new("RGB", (800, 600)) as original:
            display.currentImages = [{"original": original, "resized": original, "faceBounds": (.7,.2,.9,.5)}]
            self.assertTrue(display.setImage(800, 600, face_viewport=(400,300)))
            slot = display.currentImages[-1]
            self.assertIsNotNone(slot["faceCrop"])
            self.assertEqual(slot["resized"].size, (400,300))
            self.assertTrue(display.setImage(400, 300))
            self.assertIsNone(slot["faceCrop"])

    def test_detector_failure_leaves_catalog_rows_eligible_for_retry(self):
        db = load_database()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = root / "photo.jpg"
            model = root / "model"
            model.write_bytes(b"model")
            with Image.new("RGB", (20, 20)) as image:
                image.save(photo)
            with db.Connection(str(root / "catalog.db"), copy=False, import_db=False) as connection:
                connection.execute(
                    "INSERT INTO pictures(path, rotation, show, dimensions_file_stamp) VALUES ('photo.jpg',0,1,?)",
                    (db._dimension_file_stamp(photo),),
                )
                detector = Mock(side_effect=face_scan.FaceDetectorError("detector unavailable"))
                with patch.object(face_scan, "YuNetDetector", return_value=detector):
                    with self.assertRaisesRegex(face_scan.FaceDetectorError, "detector unavailable"):
                        face_scan.scan_face_batch(connection, root, model, 1, db._dimension_file_stamp)
                self.assertIsNone(connection.fetchone("SELECT face_scan_key FROM pictures")[0])

    def test_display_reads_cached_bounds_for_single_photos(self):
        from test_support import make_display

        module, display = make_display()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "photo.jpg"
            with Image.new("RGB", (30, 20)) as original:
                original.save(path)
            sig = module.image_processing.FailedImages().signature(path)
            key = json.dumps([":".join(map(str, sig[:3])), 0, None, "model"])
            row = dict(rotation=0, rotation_mirror=None, face_scan_key=key,
                       face_bounds=json.dumps([0.1, 0.2, 0.3, 0.4], separators=(",", ":")))
            display.getBrightness = Mock(return_value=1)
            display._acceptPreparedPicture = lambda image: setattr(display, "currentImages", [{"original": image}])
            module.START_WEBSERVER = False
            module.FACE_ZOOM = True
            for count in (-1, 0):
                display.collage = {"count": count}
                self.assertTrue(display._loadPictureForDisplay(row, path, sig))
                self.assertEqual(display.currentImages[-1].get("faceBounds"),
                                 (.1, .2, .3, .4) if count < 0 else None)
                display.currentImages[-1]["original"].close()
