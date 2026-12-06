"""Exercise automatic and manual collage selection without a GUI."""
from pictureframe.collage_state import FOUR_COLLAGE, FIVE_COLLAGE, TWO_COLLAGE
import unittest
import threading
from unittest.mock import Mock, patch
from test_support import make_display


class CollageSelectionTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        d = self.d
        d.collage = self.m.NO_COLLAGE.copy()
        d.allowCollage = False
        d.animationMenu = None
        d.currentImages = []
        d.haveCurrentImage = Mock(return_value=True)
        d.isShowingThisDay = Mock(return_value=False)
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = False
        d.getNextImage = Mock()
        d.transition = Mock()
        d.setAnimation = Mock()
        d.viewStartTS = 0
        d.viewDuration = self.m.VIEW_DURATION = 10

    def test_worker_snapshot_and_unlocked_image_load(self):
        d = self.d
        d.isShowingThisDay.return_value = True
        d.collage = FOUR_COLLAGE.copy()
        observed = []

        def load():
            worker = threading.Thread(target=lambda: observed.append(d._anniversaryCollageActive()))
            worker.start()
            worker.join(1)
            self.assertFalse(worker.is_alive(), "Image loading holds the state lock")
            return False

        d.getNextImage.side_effect = load
        self.assertFalse(d._advanceCollage())
        self.assertEqual(observed, [True])
        self.assertEqual(d.collage, FOUR_COLLAGE)
        d.cancelCollage()
        self.assertFalse(d._anniversaryCollageActive())

    def test_automatic_selection(self):
        d, m = self.d, self.m
        for anniversary, draws, count in [(False, [3], -1), (False, [2, 4], 3), (True, [5], 4)]:
            with self.subTest(draws=draws), patch.object(d, 'allowCollage', True), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', side_effect=draws):
                d.collage = m.NO_COLLAGE.copy()
                d.isShowingThisDay.return_value = anniversary
                d.stepAnimation()
                self.assertEqual(d.collage['count'], count)

    def test_toggle_automatic_collages_during_playback(self):
        d, m = self.d, self.m
        with patch.object(m.secrets, 'randbelow', side_effect=[0, 0]) as rand:
            self.assertTrue(d._advanceCollage())
            self.assertEqual(d.collage, m.NO_COLLAGE)
            rand.assert_not_called()
            d.toggleCollage()
            self.assertTrue(d.allowCollage)
            self.assertTrue(d._advanceCollage())
            self.assertEqual(d.collage['count'], 3)
            d.toggleCollage()
            self.assertFalse(d.allowCollage)
            for count in (2, 1, 0, -1, -1):
                self.assertTrue(d._advanceCollage())
                self.assertEqual(d.collage['count'], count)
            self.assertEqual(rand.call_count, 2)
            d.setAnimation.assert_not_called()

    def test_manual_collage_when_disabled(self):
        d, m = self.d, self.m
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=0) as rand:
            d.forceCollage()
            d.setAnimation.assert_called_once_with(True)
            for count in (3, 2, 1, 0, -1):
                self.assertEqual(d.stepAnimation(), count >= 0)
                self.assertEqual(d.collage['count'], count)
                self.assertEqual(d.viewDuration, 1 if count > 0 else 10)
            self.assertFalse(d.stepAnimation())
            rand.assert_called_once_with(10)
            self.assertFalse(d._forceCollage)

    def test_collage_templates_are_not_mutated(self):
        d, m = self.d, self.m
        for template, draw in ((FOUR_COLLAGE, 0), (FIVE_COLLAGE, 5)):
            with self.subTest(draw=draw), patch.object(d, 'allowCollage', False), patch.object(m.secrets, 'randbelow', return_value=draw):
                original = template.copy()
                d.forceCollage()
                self.assertTrue(d._advanceCollage())
                self.assertIsNot(d.collage, template)
                self.assertTrue(d._advanceCollage())
                self.assertEqual(template, original)
                d.cancelCollage()
                self.assertIsNot(d.collage, m.NO_COLLAGE)
                self.assertEqual(d.collage, m.NO_COLLAGE)

    def test_force_two_photo_split_loads_exactly_two_slots_without_random_selection(self):
        d, m = self.d, self.m
        with patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow') as rand:
            d.forceCollage(two_photo_split=True)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage, TWO_COLLAGE)
            self.assertIsNot(d.collage, TWO_COLLAGE)
            self.assertEqual(d.viewDuration, 1)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 0)
            self.assertEqual(d.getNextImage.call_count, 2)
            self.assertEqual(d.viewDuration, 10)
            self.assertFalse(d.stepAnimation())
            self.assertEqual(d.collage['count'], -1)
            d.transition.assert_called_once_with()
            rand.assert_not_called()

    def test_cancel_pending(self):
        d = self.d
        d.forceCollage()
        d.cancelCollage()
        self.assertFalse(d._forceCollage)

    def test_cancel_empty_collage_resets_state(self):
        d, m = self.d, self.m
        d.collage = FIVE_COLLAGE.copy()
        d._forceCollage = True
        d.cancelCollage()
        self.assertEqual(d.collage, m.NO_COLLAGE)
        self.assertFalse(d._forceCollage)
        self.assertEqual(d.currentImages, [])

    def test_five_image_collage_completes(self):
        d, m = self.d, self.m
        d.forceCollage()
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=5):
            for count in (4, 3, 2, 1, 0, -1):
                self.assertEqual(d.stepAnimation(), count >= 0)
                self.assertEqual(d.collage['count'], count)
                self.assertEqual(d.viewDuration, 1 if count > 0 else 10)
            d.transition.assert_called_once()
            self.assertEqual(d.getNextImage.call_count, 6)

    def test_animation_waits_at_duration_boundary(self):
        d, m = self.d, self.m
        with patch.object(m.time, 'time', return_value=10):
            self.assertTrue(d.stepAnimation())
        d.imageThreadEvent.is_set.assert_not_called()
        d.getNextImage.assert_not_called()

    def test_expired_animation_checks_worker_once(self):
        d, m = self.d, self.m
        d.imageThreadEvent.is_set.return_value = True
        with patch.object(m.time, 'time', return_value=100):
            self.assertTrue(d.stepAnimation())
        d.imageThreadEvent.is_set.assert_called_once_with()
        d.getNextImage.assert_not_called()

    def test_pending_worker_does_not_skip_collage_slot(self):
        d, m = self.d, self.m
        d.forceCollage()
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=0):
            d.imageThreadEvent.is_set.return_value = True
            self.assertTrue(d.stepAnimation())
            self.assertTrue(d._forceCollage)
            self.assertEqual(d.collage['count'], -1)
            d.getNextImage.assert_not_called()
            d.imageThreadEvent.is_set.return_value = False
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            d.imageThreadEvent.is_set.return_value = True
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            d.getNextImage.assert_called_once()
            d.imageThreadEvent.is_set.return_value = False
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 2)

    def test_failed_load_preserves_first_and_subsequent_slots(self):
        d, m = self.d, self.m
        d.forceCollage()
        d.getNextImage.side_effect = [False, True, False, True]
        with patch.object(d, 'allowCollage', False), patch.object(m.time, 'time', return_value=100), patch.object(m.secrets, 'randbelow', return_value=0):
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], -1)
            self.assertTrue(d._forceCollage)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            self.assertFalse(d._forceCollage)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 3)
            self.assertTrue(d.stepAnimation())
            self.assertEqual(d.collage['count'], 2)

    def test_image_load_result_reaches_animation(self):
        d, m = self.d, self.m
        d.threadQuit = False
        d.animate = True
        d.copyNextToCurrentData = Mock()
        d.openImage = Mock(return_value=False)
        d.getNextImage = m.Display.getNextImage.__get__(d)
        self.assertFalse(d.getNextImage())
        d.openImage.return_value = True
        d.isCurrentImageShown = Mock(return_value=True)
        d.getCurrentImageIndex = Mock(return_value=1)
        d.get_num_displayed = Mock(return_value=2)
        with patch.object(m.Display, 'writeToWebServer'):
            self.assertTrue(d.getNextImage())
