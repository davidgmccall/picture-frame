"""Exercise diagnostic geometry, menu independence and display lifecycle."""
from unittest import TestCase
from unittest.mock import Mock, patch
from PIL import Image
from pictureframe import debug_overlay, gui_menus
from test_support import make_display


class DebugOverlayTests(TestCase):
    def setUp(self):
        self.canvas = Mock()
        self.canvas.bbox.return_value = (10, 20, 210, 120)
        self.canvas.winfo_width.return_value = 220
        self.canvas.winfo_height.return_value = 140
        self.image = Image.new('RGB', (400, 200), 'red')
        self.addCleanup(self.image.close)
        self.slot = {'original': self.image, 'resized': self.image, 'canvasID': 7,
                     'debugFaceBounds': (.6, .2, .8, .6)}

    def lines(self):
        return [(c.args, c.kwargs['fill']) for c in self.canvas.create_line.call_args_list]

    def test_uncropped_and_disabled_face_zoom(self):
        before = self.image.tobytes()
        self.assertTrue(debug_overlay.draw(self.canvas, self.slot, zoom=True, faces=True))
        self.assertEqual(self.lines(), [
            ((130, 40, 170, 40), '#00ffff'), ((130, 80, 170, 80), '#00ffff'),
            ((130, 40, 130, 80), '#00ffff'), ((170, 40, 170, 80), '#00ffff'),
            ((98, 70, 122, 70), '#ffff00'), ((110, 58, 110, 82), '#ffff00')])
        self.assertEqual(self.image.tobytes(), before)
        self.assertTrue(all(c.kwargs['tags'] == (debug_overlay.TAG,) for c in self.canvas.create_line.call_args_list))

    def test_cropped_face_target_and_visible_edges(self):
        self.slot.update(faceBounds=(.6, .2, .8, .6), faceCrop=(260, 0, 400, 200))
        self.assertTrue(debug_overlay.draw(self.canvas, self.slot, zoom=True, faces=True))
        lines = self.lines()
        self.assertEqual(len(lines), 5)  # left edge outside crop; no false edge
        self.assertAlmostEqual(lines[-2][0][0], 10 + 20 * 200 / 140 - 12)
        self.assertEqual(lines[-1][1], '#ffff00')
        self.assertEqual(lines[0][0][0], 10)

    def test_absent_bbox_and_outside_target(self):
        self.assertFalse(debug_overlay.draw(self.canvas, {}, zoom=True, faces=True))
        self.canvas.bbox.return_value = None
        self.assertFalse(debug_overlay.draw(self.canvas, self.slot, zoom=True, faces=True))
        self.canvas.bbox.return_value = (300, 300, 500, 400)
        self.assertFalse(debug_overlay.draw(self.canvas, self.slot, zoom=True, faces=True))
        self.canvas.bbox.return_value = (10, 20, 210, 120)
        self.slot.update(faceCrop=(300, 0, 400, 200), debugFaceBounds=None)
        self.assertFalse(debug_overlay.draw(self.canvas, self.slot, zoom=True, faces=True))
        self.canvas.create_line.assert_not_called()

    def test_independent_flags_and_lifecycle(self):
        m, d = make_display()
        d.canvas = self.canvas
        d.collage = {'count': -1}
        d.transitionId = 0
        d.currentImages = [self.slot]
        self.assertFalse(d.showZoomPoint)
        self.assertFalse(d.showFaceBox)
        d._refreshDebugOverlay()
        self.canvas.bbox.assert_not_called()
        d.setDebugOverlay(True, False)
        self.assertEqual(len(self.lines()), 2)
        self.canvas.reset_mock()
        d.setDebugOverlay(False, True)
        self.canvas.delete.assert_called_once_with(debug_overlay.TAG)
        self.assertEqual(len(self.lines()), 4)
        self.canvas.reset_mock()
        d.transitionId = 1
        d._refreshDebugOverlay()
        self.canvas.delete.assert_called_once_with(debug_overlay.TAG)
        self.canvas.create_line.assert_not_called()
        d.transitionId = 0
        d.collage['count'] = 0
        d._refreshDebugOverlay()
        self.assertEqual(len(self.lines()), 4)
        self.canvas.reset_mock()
        d.collage['count'] = -1
        d.currentImages = []
        d._refreshDebugOverlay()
        self.canvas.create_line.assert_not_called()
        d.currentImages = [self.slot]
        d._refreshDebugOverlay()
        self.assertEqual(len(self.lines()), 4)
        d.setDebugOverlay(False, False)
        self.assertFalse(d._debugOverlayVisible)

    @patch('pictureframe.gui_menus.BooleanVar')
    @patch('pictureframe.gui_menus.Menu')
    def test_checkbuttons(self, menu, variable):
        menu.side_effect = lambda *a, **kw: Mock()
        zoom, faces = Mock(), Mock()
        variable.side_effect = [zoom, faces]
        root, main, display = Mock(), Mock(), Mock()
        gui_menus.populate_and_bind(root, main, display, Mock(), Mock(), 'v2.10.0')
        debug = next(c.kwargs['menu'] for c in main.add_cascade.call_args_list if c.kwargs['label'] == 'Debug')
        buttons = debug.add_checkbutton.call_args_list
        self.assertEqual([c.kwargs['label'] for c in buttons], ['Show Zoom Point', 'Show Face Box'])
        self.assertEqual([c.kwargs['variable'] for c in buttons], [zoom, faces])
        self.assertTrue(all(c.kwargs == {'master': root, 'value': False} for c in variable.call_args_list))
        for z, f in ((True, False), (False, True), (True, True), (False, False)):
            zoom.get.return_value, faces.get.return_value = z, f
            buttons[0].kwargs['command']()
            display.setDebugOverlay.assert_called_with(z, f)

    def test_cached_bounds_available_when_face_zoom_is_off(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        module, display = make_display()
        module.START_WEBSERVER = False
        display.getBrightness = Mock(return_value=1)
        display._acceptPreparedPicture = lambda image: setattr(display, 'currentImages', [{'original': image}])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'photo.png'
            self.image.save(path)
            signature = module.image_processing.FailedImages().signature(path)
            row = dict(rotation=0, rotation_mirror=None,
                       face_scan_key=json.dumps([':'.join(map(str, signature[:3])), 0, None, 'model']),
                       face_bounds=json.dumps([.6, .2, .8, .6]))
            for enabled, count in ((False, -1), (True, -1), (False, 0), (True, 0)):
                module.FACE_ZOOM = enabled
                display.collage = {'count': count}
                self.assertTrue(display._loadPictureForDisplay(row, path, signature))
                info = display.currentImages[-1]
                self.assertEqual(info.get('debugFaceBounds'), (.6, .2, .8, .6))
                self.assertEqual(info.get('faceBounds'), (.6, .2, .8, .6) if enabled and count < 0 else None)
                info['original'].close()

    def test_replacing_source_removes_stale_diagnostics(self):
        _, display = make_display()
        display.canvas = self.canvas
        display.collage = {'count': -1}
        display.transitionId = 0
        display.currentImages = [dict(self.slot, faceBounds=(.6, .2, .8, .6))]
        display.setDebugOverlay(True, True)
        display.replaceCurrentImage(self.image)
        self.canvas.delete.assert_called_once_with(debug_overlay.TAG)
        self.assertNotIn('debugFaceBounds', display.currentImages[-1])
        self.assertNotIn('faceBounds', display.currentImages[-1])

    def test_centered_collage_crop_with_odd_pixel_rounding(self):
        self.canvas.bbox.return_value = (10, 20, 111, 81)
        with Image.new('RGB', (201, 101)) as source:
            self.slot.update(canvasClip=(101, 61), canvasSource=source,
                             debugFaceBounds=(.4, .3, .6, .7))
            self.assertTrue(debug_overlay.draw(self.canvas, self.slot, zoom=True, faces=True))
        # 201 // 2 - 101 // 2 = 50; 101 // 2 - 61 // 2 = 20.
        self.assertAlmostEqual(self.lines()[0][0][0], 10 + .4 * 201 - 50)
        self.assertAlmostEqual(self.lines()[0][0][1], 20 + .3 * 101 - 20)
        self.assertAlmostEqual(self.lines()[-1][0][0], 10 + .5 * 201 - 50)
        self.assertEqual(self.canvas.tag_raise.call_count, 6)
        self.assertTrue(all(c.args[1] == 7 for c in self.canvas.tag_raise.call_args_list))

    def test_multiple_slots_and_unpublished_slot(self):
        _, d = make_display()
        d.canvas = self.canvas
        d.collage = {'count': 0}
        d.transitionId = 0
        d.currentImages = [self.slot, dict(self.slot, canvasID=8), {'original': self.image}]
        d.setDebugOverlay(True, True)
        self.assertEqual(len(self.lines()), 12)
        self.assertTrue(d._debugOverlayVisible)
        d.setDebugOverlay(False, False)
        self.assertFalse(d._debugOverlayVisible)
        d.currentImages = [{'original': self.image}]
        d.setDebugOverlay(True, True)
        self.assertFalse(d._debugOverlayVisible)

    def test_collage_export_excludes_diagnostics_even_on_error(self):
        module, d = make_display()
        d.canvas = self.canvas
        d.collage = {'count': 0}
        d._debugOverlayVisible = True
        module.MMS_DIR = '/fake/mms/'
        with patch.object(module.Image, 'open') as opened:
            self.assertEqual(d.saveCanvasAsImage(), '/fake/mms/cur.jpg')
            opened.return_value.__enter__.return_value.save.assert_called_once_with('/fake/mms/cur.jpg')
        self.assertEqual([c.kwargs['state'] for c in self.canvas.itemconfigure.call_args_list], ['hidden', 'normal'])
        self.canvas.reset_mock()
        self.canvas.postscript.side_effect = OSError('export failed')
        with self.assertRaises(OSError):
            d.saveCanvasAsImage()
        self.assertEqual([c.kwargs['state'] for c in self.canvas.itemconfigure.call_args_list], ['hidden', 'normal'])
