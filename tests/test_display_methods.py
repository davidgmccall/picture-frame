"""Test the real display class without starting hardware or Tk."""
import unittest
import threading
from datetime import datetime
from unittest.mock import Mock, patch
from PIL import Image
from test_support import load_display, make_display


class DisplayMethodTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        self.d.currentImages = []
        self.d.canvas = Mock()
        self.d.collage = self.m.NO_COLLAGE.copy()
        self.d.canvas.winfo_width.return_value = 100
        self.d.canvas.winfo_height.return_value = 100
        self.d.setAnimation = Mock()
        self.m.frameSendToWebServer = None

    def test_image_management(self):
        d = self.d
        self.assertFalse(d.haveCurrentImage())
        self.assertIsNone(d.currentImage())
        self.assertIsNone(d.currentResizedImage())
        self.assertEqual(d.getCurrentImageSize(), (0, 0))
        image = Image.new('RGB', (200, 100))
        d.replaceCurrentImage(image)
        self.assertTrue(d.haveCurrentImage())
        self.assertIs(d.currentImage(), image)
        self.assertEqual(d.currentResizedImage().size, (100, 50))
        d.replaceCurrentImage(Image.new('RGB', (100, 200)))
        self.assertEqual(d.currentResizedImage().size, (50, 100))
        d.currentImages[0]['canvasID'] = 1
        d.addCurrentImage(image)
        d.currentImages[-1]['canvasID'] = 2
        d.cancelCollage()
        d.canvas.delete.assert_called_with(1)
        self.assertEqual(len(d.currentImages), 1)
        d.cleanAddCurrentImage(image)
        self.assertFalse(d.showingThisDay)
        d.cleanAddCurrentImage(image)  # no canvas ID yet
        d.resizeCurrentImage = Mock(side_effect=ValueError('bad size'))
        self.assertFalse(d.setImage(100, 100))

    def test_canvas_cleanup_failures_are_logged(self):
        d = self.d
        image = Image.new('RGB', (100, 100))
        d.addCurrentImage(image)
        d.currentImages[-1]['canvasID'] = 1
        d.addCurrentImage(image)
        d.currentImages[-1]['canvasID'] = 2
        d.canvas.delete.side_effect = RuntimeError('canvas unavailable')
        d.cancelCollage()
        self.assertEqual(len(d.currentImages), 1)
        self.m.logger.debug.assert_any_call("Unable to remove collage canvas image")
        d.cleanAddCurrentImage(image)
        self.assertEqual(len(d.currentImages), 1)
        self.m.logger.debug.assert_any_call("Unable to remove previous canvas image")

    def test_resize_reuses_matching_image(self):
        d = self.d
        image = Image.new('RGBA', (200, 100), 'red')
        d.addCurrentImage(image)
        resized = d.currentResizedImage()
        with patch.object(self.m.image_processing, 'resize_for_display',
                          wraps=self.m.image_processing.resize_for_display) as resize:
            d.resizeCurrentImage(100.9, 50.9)
            resize.assert_not_called()
            self.assertIs(d.currentResizedImage(), resized)
            d.resizeCurrentImage(80, 40)
            resize.assert_called_once()
            self.assertEqual(d.currentResizedImage().size, (80, 40))
        d.replaceCurrentImage(Image.new('RGBA', (200, 100), 'blue'))
        self.assertEqual(d.currentResizedImage().getpixel((0, 0)), (0, 0, 255, 255))
        d.resizeCurrentImage(10, 5)
        self.assertIs(d.currentResizedImage(), d.currentImage())

    def test_small_resize_preserves_existing_canvas_source(self):
        d = self.d
        image = Image.new('RGB', (200, 100))
        d.addCurrentImage(image)
        d.resizeCurrentImage(10, 5)
        info = d.currentImages[-1]
        info['canvasSource'] = image
        d.resizeCurrentImage(8, 4)
        self.assertIs(info['resized'], image)
        self.assertIs(info['canvasSource'], image)

    def test_set_image_without_fitting_dimensions(self):
        d = self.d
        d.addCurrentImage(Image.new('RGB', (200, 100)))
        original = d.currentResizedImage()
        self.assertTrue(d.setImage(0, 0))
        self.assertIs(d.currentResizedImage(), original)

    def test_resize_releases_obsolete_canvas_source(self):
        import weakref
        d = self.d
        d.addCurrentImage(Image.new('RGBA', (200, 100), 'red'))
        info = d.currentImages[-1]
        info['canvasSource'] = info['resized']
        info['canvas'] = Mock()
        old = weakref.ref(info['resized'])
        d.resizeCurrentImage(100, 50)
        self.assertIs(info['canvasSource'], old())
        d.resizeCurrentImage(80, 40)
        self.assertIsNone(old())
        self.assertNotIn('canvasSource', info)
        self.assertIn('canvas', info)
        info['canvasSource'] = info['resized']
        old = weakref.ref(info['resized'])
        d.replaceCurrentImage(Image.new('RGBA', (200, 100), 'blue'))
        self.assertIsNone(old())
        self.assertNotIn('canvasSource', info)

    def test_metadata(self):
        d, m = self.d, self.m
        m.picturesDB5 = Mock()
        d.setCurrentImageData(None, False)
        self.assertEqual(d.getCurrentImageId(), '')
        self.assertEqual(d.getCurrentImagePath(), '')
        self.assertEqual(d.getCurrentImageIndex(), 0)
        self.assertTrue(d.isCurrentImageShown())
        self.assertEqual(d.getCurrentImageRotation(), 0)
        d.update_last_shown_ts(datetime.now())
        m.picturesDB5.update_last_shown_ts.assert_not_called()
        row = {'id': 3, 'path': 'photo.jpg', 'show': False, 'rotation': 90}
        m.picturesDB5.update_last_shown_ts.return_value = row
        m.picturesDB5.get_shown_index.return_value = 4
        m.picturesDB5.get_num_displayed.return_value = 12
        d.setNextImageData(row, True)
        d.copyNextToCurrentData()
        self.assertIs(d.getCurrentImageData(), row)
        self.assertTrue(d.isShowingThisDay())
        self.assertEqual(d.getCurrentImageId(), 3)
        self.assertEqual(d.getCurrentImagePath(), 'photo.jpg')
        self.assertEqual(d.getCurrentImageIndex(), 4)
        self.assertEqual(d.get_num_displayed(), 12)
        self.assertFalse(d.isCurrentImageShown())
        self.assertEqual(d.getCurrentImageRotation(), 90)

    def test_timestamp_update_does_not_hold_state_lock(self):
        d, m = self.d, self.m
        row = {'id': 3}
        replacement = {'id': 4}
        d.setNextImageData(row, True)
        def update(*args):
            worker = threading.Thread(target=lambda: d.setCurrentImageData(replacement, False))
            worker.start()
            worker.join(1)
            self.assertFalse(worker.is_alive())
            return {'id': 3, 'lastShownTS': args[-1]}
        with patch.object(m.picturesDB5, 'update_last_shown_ts', side_effect=update):
            d.copyNextToCurrentData()
        self.assertIs(d.getCurrentImageData(), replacement)

    def test_settings(self):
        d = self.d
        d.animationMenu = d.repeatsMenu = None
        for menu in (None, Mock()):
            d.animationMenu = d.repeatsMenu = menu
            d.setViewDuration(30)
            d.setBrightnessNight((22, 6))
            d.setRepeatsNight((22, 6))
            d.setRepeatsWeekday((8, 17))
            d.setHomeToday(True)
            d.toggleHomeToday()
            self.assertFalse(d.homeToday)
            self.assertEqual(d.viewDuration, 30)
        d.setAnimationDuration(500)
        self.assertEqual(d.configuredAnimationDuration, 500)
        d.animate = True
        d.toggleAnimation()
        d.setAnimation.assert_called_with(False)

    def test_home_schedule(self):
        d = self.d
        d.showingThisDay = False
        d.homeToday = False
        d.repeatsNight = (22, 6)
        d.repeatsWeekday = (8, 17)
        for day, hour, expected in [(4, 12, True), (4, 23, False), (6, 7, True), (6, 12, False), (6, 18, True), (6, 3, False)]:
            self.assertEqual(d.isHomeToday(datetime(2025, 1, day, hour)), expected)
        d.homeToday = True
        self.assertTrue(d.isHomeToday())
        d.showingThisDay = True
        self.assertFalse(d.isHomeToday())

    def test_menu(self):
        d, m = self.d, self.m
        d.root = Mock()
        d.rootMenu, d.rootEmptyMenu = Mock(), Mock()
        d.showMenu()
        d.root.config.assert_called_with(menu=d.rootMenu)
        d.toggleMenu()
        d.root.config.assert_called_with(menu=d.rootEmptyMenu)
        d.hideMenu()
        self.assertEqual(d.root.config.call_count, 2)
        d.setAnimation.assert_called_with(True)

    def test_menu_state_is_instance_local(self):
        first = self.d
        second = self.m.Display.__new__(self.m.Display)
        for display in (first, second):
            display.root = Mock()
            display.rootMenu = Mock()
            display.rootEmptyMenu = Mock()
            display.rootMenuShown = None
        first.setMenu(True)
        second.setMenu(False)
        first.root.config.assert_called_once_with(menu=first.rootMenu)
        second.root.config.assert_called_once_with(menu=second.rootEmptyMenu)
        self.assertTrue(first.rootMenuShown)
        self.assertFalse(second.rootMenuShown)

    def test_transition_delegates_with_configured_parameters(self):
        m, d = self.m, self.d
        with patch.object(m.image_transitions, 'transition') as transition:
            d.transition()
        transition.assert_called_once_with(d, steps=m.NEW_IMAGE_STEPS,
                                           view_duration=m.VIEW_DURATION,
                                           log_exception=m.logException)
